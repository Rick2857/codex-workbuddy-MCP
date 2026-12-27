"""Local file outbox for finished bridge runs. Metadata only; no prompt or output text."""
import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

OUTBOX_INITIAL_LOOKBACK_MS = 24 * 3600 * 1000
ENV_OUTBOX_KEEP = "WORKBUDDY_MCP_OUTBOX_KEEP"
DEFAULT_OUTBOX_KEEP = 500
PROCESSED_KEEP = 2000
OUTBOX_LOCK_TIMEOUT_SECONDS = 10.0
OUTBOX_LOCK_STALE_SECONDS = 30.0


def outbox_dir(state) -> Path:
    return Path(state) / "outbox"


def marker_path(state) -> Path:
    return Path(state) / "outbox-state.json"


def lock_path(state) -> Path:
    return Path(state) / "outbox-state.lock"


@contextmanager
def state_lock(state):
    """Serialize outbox-state.json read-modify-write across processes with a lock file."""
    path = lock_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + OUTBOX_LOCK_TIMEOUT_SECONDS
    fd = None
    while fd is None:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                age = 0.0
            if age > OUTBOX_LOCK_STALE_SECONDS:
                try:
                    path.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise OSError("outbox state lock timeout")
            time.sleep(0.02)
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        yield
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            path.unlink()
        except OSError:
            pass


def outbox_keep_setting() -> tuple[int, str | None]:
    """Effective retention count and optional INVALID_CONFIGURATION reason (bad values use default)."""
    raw = os.environ.get(ENV_OUTBOX_KEEP)
    if raw is None or not raw.strip():
        return DEFAULT_OUTBOX_KEEP, None
    try:
        value = int(raw.strip())
    except ValueError:
        return DEFAULT_OUTBOX_KEEP, "INVALID_CONFIGURATION"
    if value <= 0:
        return DEFAULT_OUTBOX_KEEP, "INVALID_CONFIGURATION"
    return value, None


def outbox_keep() -> int:
    return outbox_keep_setting()[0]


def outbox_keep_reason() -> str | None:
    return outbox_keep_setting()[1]


def _ident(task_id, run_id) -> str:
    return hashlib.sha256(f"{task_id}/{run_id}".encode()).hexdigest()[:32]


def _empty_state() -> dict:
    return {"watermark_ms": None, "processed": {}}


def read_state(state) -> dict:
    """Load watermark plus processed run fingerprints; corrupt or missing state is empty."""
    try:
        data = json.loads(marker_path(state).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_state()
    if not isinstance(data, dict):
        return _empty_state()
    watermark = data.get("watermark_ms")
    if not (isinstance(watermark, (int, float)) and not isinstance(watermark, bool)):
        watermark = None
    processed: dict[str, int] = {}
    raw_processed = data.get("processed")
    if isinstance(raw_processed, dict):
        for key, value in raw_processed.items():
            if isinstance(key, str) and isinstance(value, (int, float)) and not isinstance(value, bool):
                processed[key] = int(value)
    return {"watermark_ms": int(watermark) if watermark is not None else None, "processed": processed}


def _write_state(state, data: dict) -> None:
    path = marker_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".outbox-state.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def mark_processed(state, ident: str, updated_at) -> None:
    with state_lock(state):
        data = read_state(state)
        data["processed"][ident] = int(updated_at or 0)
        if len(data["processed"]) > PROCESSED_KEEP:
            ordered = sorted(data["processed"].items(), key=lambda item: (item[1], item[0]), reverse=True)
            data["processed"] = dict(ordered[:PROCESSED_KEEP])
        _write_state(state, data)


def record_entries(state, entries: list[dict]) -> int:
    """Write a batch of notifications atomically per file and persist fingerprints once.

    Returns the number of newly created notification files. An OSError mid-batch propagates;
    files already written stay in place and are recognised on the next scan because existing
    files are marked processed without being recreated.
    """
    directory = outbox_dir(state)
    directory.mkdir(parents=True, exist_ok=True)
    with state_lock(state):
        data = read_state(state)
        created = 0
        changed = False
        for entry in entries:
            ident = _ident(entry["task_id"], entry["run_id"])
            if ident in data["processed"]:
                continue
            path = directory / f"{ident}.json"
            if not path.exists():
                record = {"id": ident, **entry}
                tmp = directory / f".{ident}.{uuid.uuid4().hex[:8]}.tmp"
                try:
                    tmp.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                    tmp.replace(path)
                finally:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                created += 1
            data["processed"][ident] = int(entry.get("updated_at") or 0)
            changed = True
        if changed:
            if len(data["processed"]) > PROCESSED_KEEP:
                ordered = sorted(data["processed"].items(), key=lambda item: (item[1], item[0]), reverse=True)
                data["processed"] = dict(ordered[:PROCESSED_KEEP])
            _write_state(state, data)
        try:
            prune_entries(state)
        except OSError:
            pass
        return created


def write_entry(state, entry: dict) -> bool:
    """Atomically add one notification unless that run was already notified/acknowledged.

    Processed fingerprints are persisted in outbox-state.json, so acknowledging (deleting)
    a notification does not let a later update of the same run recreate it.
    """
    return record_entries(state, [entry]) > 0


def list_entries(state) -> list[dict]:
    directory = outbox_dir(state)
    if not directory.is_dir():
        return []
    entries = []
    for path in sorted(directory.glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(entry, dict) and "task_id" in entry and "run_id" in entry:
            entries.append(entry)
    entries.sort(key=lambda item: (int(item.get("detected_at_ms") or 0), str(item.get("id", ""))))
    return entries


def ack_entries(state, entries: list[dict]) -> int:
    directory = outbox_dir(state)
    removed = 0
    for entry in entries:
        ident = str(entry.get("id") or _ident(entry["task_id"], entry["run_id"]))
        if "/" in ident or "\\" in ident or ".." in ident:
            continue
        path = directory / f"{ident}.json"
        try:
            path.unlink()
        except OSError:
            continue
        removed += 1
    return removed


def prune_entries(state) -> int:
    """Keep only the newest outbox_keep() notifications; returns how many were removed."""
    keep = outbox_keep()
    entries = list_entries(state)
    if len(entries) <= keep:
        return 0
    return ack_entries(state, entries[:len(entries) - keep])


def read_marker(state) -> int | None:
    return read_state(state)["watermark_ms"]


def write_marker(state, watermark_ms: int) -> None:
    """Advance the watermark monotonically under the cross-process state lock."""
    with state_lock(state):
        data = read_state(state)
        current = data["watermark_ms"]
        data["watermark_ms"] = int(watermark_ms) if current is None else max(current, int(watermark_ms))
        _write_state(state, data)
