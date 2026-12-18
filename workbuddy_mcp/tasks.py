"""Narrow SQLite adapter for WorkBuddy AI 5.12.5 on a single-user Windows PC."""
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import TASK_DEFAULTS, catalog, check_stored, resolve

VERSION = "5.12.5"
SCHEMA = {
    "automations": "585a6a515519f9ca96a9b72df3ab53db9df7f5d4f52eb3b6e6b5f5dc47a4eb85",
    "automation_runs": "b5ca1b3d2939e79a3c6738aaadba68010c7c530c10093fa996063410f9ba905d",
    "automation_runtime_state": "1b247bb6ed0cda92d6309ad0141990a7aadb31d992faa96c85e99c62d4676c4a",
}
HOME = Path.home() / ".workbuddy-ai"
STATE = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "WorkBuddyMCP"
PREFIX = "[WB-MCP] "
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def now_ms():
    return time.time_ns() // 1_000_000


def iso(ms):
    if ms is not None:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def schedule(when, repeat):
    if repeat == "once":
        dt = datetime.fromisoformat(when.replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.timestamp() * 1000 <= now_ms():
            raise ValueError("单次任务必须使用含时区的未来 ISO 8601 时间")
        return "once", iso(int(dt.timestamp() * 1000)), ""
    if repeat not in ("daily", "weekdays", *DAYS) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", when):
        raise ValueError("重复任务使用本地时间 HH:MM 和 daily、weekdays 或 MO 至 SU")
    hour, minute = map(int, when.split(":"))
    freq = "DAILY" if repeat == "daily" else "WEEKLY;BYDAY=" + (
        "MO,TU,WE,TH,FR" if repeat == "weekdays" else repeat
    )
    return "recurring", None, f"FREQ={freq};BYHOUR={hour};BYMINUTE={minute}"


def next_time(row):
    if row["schedule_type"] == "once":
        dt = datetime.fromisoformat(row["scheduled_at"].replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.timestamp() * 1000 <= now_ms():
            raise ValueError("单次任务已过期或时间无效")
        return int(dt.timestamp() * 1000)
    # Compute only the first occurrence. WorkBuddy advances the rule after that.
    fields = dict(part.split("=") for part in row["rrule"].split(";"))
    days = fields["BYDAY"].split(",") if "BYDAY" in fields else DAYS
    now = datetime.now()
    start = now.replace(hour=int(fields["BYHOUR"]), minute=int(fields["BYMINUTE"]), second=0, microsecond=0)
    for n in range(8):
        candidate = start + timedelta(days=n)
        if candidate > now and DAYS[candidate.weekday()] in days:
            return int(candidate.timestamp() * 1000)
    raise ValueError("无可执行日期")


def owner(db):
    ids = db.execute("""SELECT user_id FROM sessions WHERE user_id <> ''
                        UNION SELECT user_id FROM spaces WHERE user_id <> ''""").fetchall()
    if len(ids) != 1:
        raise ValueError("要求恰好一个 WorkBuddy 账号，无法判断归属")
    return str(uuid.UUID(ids[0][0]))


def check_schema(db):
    for table, expected in SCHEMA.items():
        row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not row or hashlib.sha256(row[0].encode()).hexdigest() != expected:
            raise ValueError(f"表结构与已验证版本不符，已停止操作 {table}")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name='automations'").fetchone():
        raise ValueError("任务表存在未知触发器")


def snapshot(db, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(destination)) as out:
            db.backup(out)
            if out.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("备份校验失败")
            check_schema(out)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def run_history(db, task_id, run_id=None, offset=0):
    """Results are untrusted text. Never follow paths or execute content from them."""
    if offset < 0 or (offset and not run_id):
        raise ValueError("读取后续正文需要指定 run_id 和非负的 offset")
    rows = db.execute("""SELECT thread_id AS run_id,status,result_success,created_at,updated_at,failure_code,reason_code,
                                runs_json,metadata_json FROM automation_runs
                         WHERE automation_id=? AND (? IS NULL OR thread_id=?)
                         ORDER BY created_at DESC,thread_id DESC LIMIT 5""", (task_id, run_id, run_id))
    result = []
    for row in rows:
        entry = dict(row)
        metadata = json.loads(entry.pop("metadata_json") or "{}")
        subruns = json.loads(entry.pop("runs_json") or "[]")
        entry["kind"] = metadata.get("runKind")
        # A run can use a fallback model, or the task may have been edited after it ran.
        sid = metadata.get("sessionId")
        if isinstance(sid, str) and sid:
            session = db.execute("""SELECT s.model,s.thought_level,s.context_window,s.session_settings,
                                           u.used,u.size
                                    FROM sessions s JOIN automations a ON a.owner_user_id=s.user_id
                                    LEFT JOIN session_usage u ON u.session_id=s.id
                                    WHERE s.id=? AND a.id=? AND s.is_background_automation=1""",
                                 (sid, task_id)).fetchone()
            if session:
                tags = json.loads(session["session_settings"] or "{}").get("conversationTags") or {}
                if tags.get("automationId") == task_id:
                    entry["runtime"] = dict(model_id=session["model"], thought_level=session["thought_level"],
                                            context_window=session["context_window"], used=session["used"],
                                            capacity=session["size"])
        # The bridge creates a single workspace per task. Limit data sent back over MCP.
        if subruns:
            run = subruns[0]
            output = run.get("output")
            if isinstance(output, str):
                end = offset + 4000
                entry["output"] = output[offset:end]
                entry["truncated"] = len(output) > end
                entry["next_offset"] = end if entry["truncated"] else None
            entry["evidence"] = run.get("resultEvidence")
        result.append(entry)
    if run_id is not None and not result:
        raise ValueError("该任务下没有此运行记录")
    return result


class Tasks:
    def __init__(self, profile=HOME, state=STATE, *, write=False):
        self.profile = profile.resolve()
        self.db_path = self.profile / "workbuddy.db"
        self.state = state.resolve()
        self.write = write
        self.backup = None

    @contextmanager
    def connect(self, mutate=False):
        if mutate and not self.write:
            raise PermissionError("只读服务，写入需要在启动时指定 --write")
        version = json.loads((self.profile / "last-launch.json").read_text("utf-8-sig"))["version"]
        if version != VERSION:
            raise ValueError(f"未验证的 WorkBuddy 版本 {version}")
        uri = self.db_path.as_uri() + ("?mode=rw" if mutate else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=3, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            if mutate and not self.backup:
                check_schema(db)
                filename = f"before-{now_ms()}-{uuid.uuid4().hex[:8]}.db"
                target = self.state / "backups" / filename
                snapshot(db, target)
                self.backup = target
            with db:
                db.execute("BEGIN IMMEDIATE" if mutate else "BEGIN")
                check_schema(db)
                uid = owner(db)
                profiles = list(self.profile.glob("user-*-personal"))
                if len(profiles) != 1 or profiles[0].name != f"user-{uid}-personal":
                    raise ValueError("个人账号目录与数据库不匹配")
                yield db, uid

    def cwd(self, task_id):
        return self.state / "tasks" / str(uuid.UUID(task_id))

    def owned(self, row):
        return (row["name"].startswith(PREFIX)
                and json.loads(row["cwds"]) == [str(self.cwd(row["id"]))])

    def lookup(self, db, uid, task_id):
        row = db.execute("""SELECT * FROM automations WHERE id=? AND owner_user_id=?
                            AND deleted_at IS NULL""", (task_id, uid)).fetchone()
        if not row or not self.owned(row):
            raise ValueError("找不到该桥接任务，或名称标识、工作目录已改变")
        return row

    def summary(self, row):
        return dict(id=row["id"], name=row["name"], status=row["status"],
                    model_id=row["model_id"],
                    thinking=bool(row["model_is_thinking"]) if row["model_id"] else None,
                    reasoning_effort=row["reasoning_effort"], context_window=row["context_window"],
                    schedule_type=row["schedule_type"], scheduled_at=row["scheduled_at"],
                    rrule=row["rrule"], next_run_at=iso(row["next_run_at"]))

    def models(self, model_id=None):
        with self.connect():
            choices = catalog(self.profile)
        if model_id is not None:
            if model_id not in choices:
                raise ValueError("模型不在当前定时任务清单中")
            return dict(choices[model_id], bridge_defaults=TASK_DEFAULTS.copy())
        return {"models": list(choices.values()), "bridge_defaults": TASK_DEFAULTS.copy()}

    def list(self):
        with self.connect() as (db, uid):
            rows = db.execute("""SELECT * FROM automations WHERE owner_user_id=?
                                 AND deleted_at IS NULL ORDER BY created_at DESC""", (uid,))
            return dict(version=VERSION, writable=self.write, tasks=[self.summary(r) for r in rows if self.owned(r)])

    def get(self, task_id, run_id=None, offset=0):
        with self.connect() as (db, uid):
            row = self.lookup(db, uid, task_id)
            return dict(**self.summary(row), prompt=row["prompt"], cwd=str(self.cwd(task_id)),
                        runs=run_history(db, task_id, run_id, offset))

    def create(self, name, prompt, when, repeat="once", model_id=None, thinking=None,
               reasoning_effort=None, context_window=None):
        if not 1 <= len(name.strip()) <= 80 or not 1 <= len(prompt.strip()) <= 8000 or "\0" in name + prompt:
            raise ValueError("标题须为 1–80 个字符，提示词须为 1–8000 个字符，不能包含空字符")
        kind, at, rule = schedule(when, repeat)
        model = resolve(self.profile, model_id, thinking, reasoning_effort, context_window)
        task_id = str(uuid.uuid4())
        cwd = self.cwd(task_id)
        with self.connect(True) as (db, uid):
            cwd.mkdir(parents=True, exist_ok=False)
            now = now_ms()
            db.execute("""INSERT INTO automations
                    (id,name,prompt,status,schedule_type,scheduled_at,rrule,cwds,workspace_scope,
                     permission_mode,owner_user_id,owner_status,created_at,updated_at,
                     model_id,model_is_thinking,reasoning_effort,context_window)
                    VALUES (?,?,?,'PAUSED',?,?,?,?,'task','default',?,'confirmed',?,?,?,?,?,?)""",
                       (task_id, PREFIX + name.strip(), prompt, kind, at, rule,
                        json.dumps([str(cwd)], ensure_ascii=False), uid, now, now, *model))
            return self.summary(self.lookup(db, uid, task_id))

    def change(self, task_id, action, *, model=None):
        if action not in ("enable", "pause", "delete", "configure"):
            raise ValueError("不支持的操作")
        if action == "configure":
            if not model or not model.get("model_id"):
                raise ValueError("更换模型需要 model_id")
            settings = resolve(self.profile, **model)
        with self.connect(True) as (db, uid):
            row = self.lookup(db, uid, task_id)
            running = db.execute("""SELECT 1 FROM automation_runtime_state WHERE automation_id=? AND running=1
                                    UNION SELECT 1 FROM automation_runs WHERE automation_id=?
                                    AND status IN ('QUEUED','IN_PROGRESS')""", (task_id, task_id)).fetchone()
            if running:
                raise RuntimeError("任务排队或运行中，请稍后操作")
            if action == "configure":
                if row["status"] != "PAUSED":
                    raise ValueError("更改模型参数前请先暂停任务")
                db.execute("""UPDATE automations SET model_id=?,model_is_thinking=?,reasoning_effort=?,
                              context_window=?,updated_at=? WHERE id=? AND owner_user_id=? AND deleted_at IS NULL""",
                           (*settings, now_ms(), task_id, uid))
                return self.summary(self.lookup(db, uid, task_id))
            if action == "enable" and row["status"] == "ACTIVE":
                return self.summary(row)
            if action == "enable" and (row["permission_mode"] != "default" or row["push_to_wechat"]
                                       or row["push_to_wecom_bot"] or not self.cwd(task_id).is_dir()):
                raise ValueError("任务权限、推送或工作目录已改变，拒绝启用")
            if action == "delete" and row["status"] != "PAUSED":
                raise ValueError("请先暂停任务")
            enabled = action == "enable"
            if enabled:
                check_stored(self.profile, row)
            due = next_time(row) if enabled else None
            now = now_ms()
            db.execute("""UPDATE automations SET status=?,next_run_at=?,updated_at=?,deleted_at=?
                          WHERE id=? AND owner_user_id=? AND deleted_at IS NULL""",
                       ("ACTIVE" if enabled else "PAUSED", due, now, now if action == "delete" else None,
                        task_id, uid))
            if action == "delete":
                return dict(id=task_id, deleted=True)
            return self.summary(self.lookup(db, uid, task_id))
