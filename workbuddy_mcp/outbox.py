"""Local file outbox for finished bridge runs. Metadata only; no prompt or output text."""
import hashlib
import json
import uuid
from pathlib import Path

OUTBOX_INITIAL_LOOKBACK_MS = 24 * 3600 * 1000


def outbox_dir(state) -> Path:
    return Path(state) / "outbox"


def marker_path(state) -> Path:
    return Path(state) / "outbox-state.json"


def _ident(task_id, run_id) -> str:
    return hashlib.sha256(f"{task_id}/{run_id}".encode()).hexdigest()[:32]


def write_entry(state, entry: dict) -> bool:
    """Atomically add one notification; returns False when it already exists."""
    directory = outbox_dir(state)
    directory.mkdir(parents=True, exist_ok=True)
    ident = _ident(entry["task_id"], entry["run_id"])
    path = directory / f"{ident}.json"
    if path.exists():
        return False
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
    return True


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


def read_marker(state) -> int | None:
    try:
        data = json.loads(marker_path(state).read_text(encoding="utf-8"))
        value = data.get("watermark_ms") if isinstance(data, dict) else None
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    except (OSError, ValueError):
        return None


def write_marker(state, watermark_ms: int) -> None:
    path = marker_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".outbox-state.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(json.dumps({"watermark_ms": int(watermark_ms)}), encoding="utf-8")
        tmp.replace(path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
