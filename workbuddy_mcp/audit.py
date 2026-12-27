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


def append_audit(state: Path, record: dict) -> None:
    """Best effort: an audit failure must never break the operation it records."""
    if not audit_enabled():
        return
    try:
        path = audit_path(state)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
