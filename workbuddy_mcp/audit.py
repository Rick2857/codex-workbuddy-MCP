"""Append-only JSONL audit of write tool calls. No prompt, name or output text is recorded."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

AUDIT_TOOLS = frozenset({
    "wb_create", "wb_configure", "wb_update", "wb_enable", "wb_pause", "wb_pause_all",
    "wb_delete", "wb_run_once",
})
ENV_AUDIT = "WORKBUDDY_MCP_AUDIT"
ENV_MAX_BYTES = "WORKBUDDY_MCP_AUDIT_MAX_BYTES"
DEFAULT_MAX_BYTES = 2_000_000
KEEP_AUDIT_BACKUPS = 3


def audit_enabled() -> bool:
    """Auditing is on by default; WORKBUDDY_MCP_AUDIT=false/0/no/off disables it."""
    raw = os.environ.get(ENV_AUDIT)
    if raw is None:
        return True
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def audit_path(state: Path) -> Path:
    return Path(state) / "audit.jsonl"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def audit_max_bytes_setting() -> tuple[int | None, str | None]:
    """Effective rotation size and optional INVALID_CONFIGURATION reason (bad values use default)."""
    raw = os.environ.get(ENV_MAX_BYTES)
    if raw is None or not raw.strip():
        return DEFAULT_MAX_BYTES, None
    value = raw.strip().lower()
    if value in ("0", "off", "none", "unlimited"):
        return None, None
    try:
        size = int(value)
    except ValueError:
        return DEFAULT_MAX_BYTES, "INVALID_CONFIGURATION"
    if size <= 0:
        return DEFAULT_MAX_BYTES, "INVALID_CONFIGURATION"
    return size, None


def audit_max_bytes() -> int | None:
    """Rotate audit.jsonl above this size; "0"/off/none disables rotation; bad values use default."""
    return audit_max_bytes_setting()[0]


def audit_max_bytes_reason() -> str | None:
    return audit_max_bytes_setting()[1]


def rotate_audit(path: Path) -> None:
    """Shift audit.jsonl to .1 keeping at most KEEP_AUDIT_BACKUPS rotated files."""
    oldest = path.with_name(f"{path.name}.{KEEP_AUDIT_BACKUPS}")
    oldest.unlink(missing_ok=True)
    for index in range(KEEP_AUDIT_BACKUPS - 1, 0, -1):
        source = path.with_name(f"{path.name}.{index}")
        if source.exists():
            source.replace(path.with_name(f"{path.name}.{index + 1}"))
    if path.exists():
        path.replace(path.with_name(f"{path.name}.1"))


def append_audit(state: Path, record: dict) -> None:
    """Best effort: an audit failure must never break the operation it records."""
    if not audit_enabled():
        return
    try:
        path = audit_path(state)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        limit = audit_max_bytes()
        if limit is not None:
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            if size and size + len(data.encode("utf-8")) > limit:
                try:
                    rotate_audit(path)
                except OSError:
                    pass
        with path.open("a", encoding="utf-8") as handle:
            handle.write(data)
    except OSError:
        pass
