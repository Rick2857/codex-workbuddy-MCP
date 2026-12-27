"""Restore a verified bridge snapshot after stopping WorkBuddy; snapshots the current DB first."""
import argparse
import json
import os
import sqlite3
import subprocess
import uuid
from contextlib import closing
from pathlib import Path

import _path  # noqa: F401  (adds the repository root to sys.path)
from workbuddy_mcp.backups import prune_backups, snapshot
from workbuddy_mcp.errors import BridgeError
from workbuddy_mcp.schema import check_schema
from workbuddy_mcp.tasks import HOME, STATE, now_ms, owner

WORKBUDDY_PROCESS_NAMES = {"workbuddy.exe", "workbuddyai.exe"}


class RestoreError(RuntimeError):
    """Restore failure with phase and rollback details for machine-readable output."""

    def __init__(self, message, *, phase, safety_backup=None, rolled_back=None, rollback_error=None):
        super().__init__(message)
        self.phase = phase
        self.safety_backup = safety_backup
        self.rolled_back = rolled_back
        self.rollback_error = rollback_error


def workbuddy_processes() -> list[str]:
    """Names of running WorkBuddy desktop processes, best effort (Windows tasklist)."""
    if os.name != "nt":
        return []
    try:
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                encoding="mbcs", errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    names = []
    for line in result.stdout.splitlines():
        name = line.split(",", 1)[0].strip().strip('"')
        if name.lower() in WORKBUDDY_PROCESS_NAMES:
            names.append(name)
    return sorted(set(names))


def _check_backup(backup: Path, profile: Path) -> str:
    try:
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True, timeout=3,
                                     isolation_level=None)) as db:
            rows = db.execute("PRAGMA quick_check").fetchall()
            if rows != [("ok",)]:
                raise RuntimeError(f"备份未通过 quick_check，拒绝恢复：{backup.name}")
            check_schema(db)
            uid = owner(db)
    except sqlite3.Error as error:
        raise RuntimeError(f"无法读取备份 {backup.name}：{error}") from error
    except BridgeError as error:
        raise RuntimeError(f"备份与当前桥接不兼容：{error}") from error
    if not (profile / f"user-{uid}-personal").is_dir():
        raise RuntimeError("备份的账号与当前 profile 不匹配（缺少对应的 personal 目录），拒绝恢复")
    return uid


def _probe_not_locked(db_path: Path) -> None:
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True, timeout=1,
                                     isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("ROLLBACK")
    except sqlite3.Error as error:
        raise RuntimeError("当前数据库正被占用或无法写入，请完全退出 WorkBuddy 后再恢复") from error


def _apply_snapshot(source: Path, db_path: Path, *, validate_schema: bool = True) -> None:
    """Write one validated snapshot into the live database and verify the result."""
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=3,
                                 isolation_level=None)) as src:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True, timeout=1,
                                     isolation_level=None)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("写入后的数据库未通过 quick_check")
            if validate_schema:
                check_schema(dst)


def restore(backup, profile=HOME, state=STATE, *, yes=False, force=False):
    """Overwrite the live database with a validated snapshot; returns a JSON-ready summary."""
    if not yes:
        raise RestoreError("恢复会覆盖当前数据库，请加 --yes 确认", phase="validate")
    profile = Path(profile).resolve()
    state = Path(state).resolve()
    db_path = profile / "workbuddy.db"
    source = Path(backup)
    if not source.is_file():
        candidate = state / "backups" / source.name
        if candidate.is_file():
            source = candidate
    if not source.is_file():
        raise RestoreError(f"找不到备份文件：{backup}", phase="validate")
    if source.resolve() == db_path.resolve():
        raise RestoreError("不能把当前数据库当作备份恢复", phase="validate")
    if not db_path.is_file():
        raise RestoreError(f"找不到当前数据库：{db_path}", phase="validate")
    running = workbuddy_processes()
    if running and not force:
        raise RestoreError("WorkBuddy 正在运行（" + ", ".join(running) + "）；请先完全退出 WorkBuddy，"
                           "或确认已关闭后加 --force", phase="validate")
    try:
        _check_backup(source, profile)
        _probe_not_locked(db_path)
    except RuntimeError as error:
        raise RestoreError(str(error), phase="validate") from error
    target = state / "backups" / f"before-restore-{now_ms()}-{uuid.uuid4().hex[:8]}.db"
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=3,
                                     isolation_level=None)) as live:
            snapshot(live, target, validate_schema=False)
    except (sqlite3.Error, BridgeError, OSError) as error:
        raise RestoreError(f"无法创建恢复前安全快照，已停止恢复（当前数据库未改动）：{error}",
                           phase="safety_snapshot") from error
    try:
        _apply_snapshot(source, db_path)
    except (sqlite3.Error, BridgeError, RuntimeError) as error:
        rolled_back = False
        rollback_error = None
        try:
            _apply_snapshot(target, db_path, validate_schema=False)
            rolled_back = True
        except (sqlite3.Error, BridgeError, RuntimeError) as rollback:
            rollback_error = str(rollback)
        if rolled_back:
            message = f"恢复失败，已自动回滚到恢复前安全快照 {target.name}：{error}"
        else:
            message = (f"恢复失败且自动回滚失败；请人工用安全快照 {target.name} 恢复：{error}；"
                       f"回滚错误：{rollback_error}")
        raise RestoreError(message, phase="restore", safety_backup=target.name,
                           rolled_back=rolled_back, rollback_error=rollback_error) from error
    try:
        prune_backups(target.parent)
    except BridgeError:
        pass
    return {"ok": True, "restored_from": source.name, "safety_backup": target.name,
            "profile": str(profile), "live_quick_check": "ok", "schema_ok": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", help="snapshot name under state/backups, or a path to a .db file")
    parser.add_argument("--profile", type=Path, default=HOME)
    parser.add_argument("--state", type=Path, default=STATE)
    parser.add_argument("--yes", action="store_true", help="confirm overwriting the live database")
    parser.add_argument("--force", action="store_true", help="proceed even if WorkBuddy appears to be running")
    args = parser.parse_args(argv)
    try:
        result = restore(args.backup, args.profile, args.state, yes=args.yes, force=args.force)
    except RestoreError as error:
        print(json.dumps({"ok": False, "error": str(error), "phase": error.phase,
                          "safety_backup": error.safety_backup, "rolled_back": error.rolled_back,
                          "rollback_error": error.rollback_error}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
