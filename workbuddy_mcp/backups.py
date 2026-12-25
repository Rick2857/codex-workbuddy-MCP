"""Checked, pruned SQLite backups for bridge writes."""
import sqlite3
from contextlib import closing

from .errors import BridgeError
from .schema import check_schema

KEEP_BACKUPS = 20


def snapshot(db, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("xb"):
            pass
    except FileExistsError:
        raise BridgeError("BACKUP_FAILED", "备份文件名冲突，已停止写入") from None
    try:
        with closing(sqlite3.connect(destination)) as out:
            db.backup(out)
            if out.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise BridgeError("BACKUP_FAILED", "备份校验失败")
            check_schema(out)
    except BaseException:
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def prune_backups(directory, keep=KEEP_BACKUPS):
    """Drop older bridge snapshots. Names are ours, so unrelated files and the newest stay."""
    if keep <= 0:
        return []
    removed = []
    for old in sorted(directory.glob("before-*.db"), key=lambda path: path.name)[:-keep]:
        try:
            old.unlink()
            removed.append(old.name)
        except OSError:
            # Another writer may still hold the file; the next write retries.
            continue
    return removed
