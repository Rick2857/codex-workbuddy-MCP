"""Verified WorkBuddy task-table layouts and the bridge's schema capability contract."""
import hashlib

from .errors import BridgeError

VERSION = "5.13.4"
VERIFIED_VERSIONS = ("5.12.5", "5.13.4")
SCHEMA = {
    "automations": "585a6a515519f9ca96a9b72df3ab53db9df7f5d4f52eb3b6e6b5f5dc47a4eb85",
    "automation_runs": "b5ca1b3d2939e79a3c6738aaadba68010c7c530c10093fa996063410f9ba905d",
    "automation_runtime_state": "1b247bb6ed0cda92d6309ad0141990a7aadb31d992faa96c85e99c62d4676c4a",
}
DEPENDENCY_TABLES = ("sessions", "spaces", "session_usage")
# Columns the bridge reads, writes or validates, with the SQLite affinity each needs.
REQUIRED_COLUMNS = {
    "automations": {
        "id": "TEXT", "name": "TEXT", "prompt": "TEXT", "status": "TEXT",
        "schedule_type": "TEXT", "scheduled_at": "TEXT", "rrule": "TEXT", "cwds": "TEXT",
        "workspace_scope": "TEXT", "permission_mode": "TEXT", "owner_user_id": "TEXT",
        "owner_status": "TEXT", "created_at": "INTEGER", "updated_at": "INTEGER",
        "model_id": "TEXT", "model_is_thinking": "INTEGER", "reasoning_effort": "TEXT",
        "context_window": "INTEGER", "next_run_at": "INTEGER", "deleted_at": "INTEGER",
        "push_to_wechat": "INTEGER", "push_to_wecom_bot": "INTEGER",
    },
    "automation_runs": {
        "thread_id": "TEXT", "automation_id": "TEXT", "status": "TEXT",
        "result_success": "INTEGER", "created_at": "INTEGER", "updated_at": "INTEGER",
        "failure_code": "TEXT", "reason_code": "TEXT", "runs_json": "TEXT", "metadata_json": "TEXT",
    },
    "automation_runtime_state": {"automation_id": "TEXT", "running": "INTEGER"},
    "sessions": {
        "id": "TEXT", "user_id": "TEXT", "model": "TEXT", "thought_level": "TEXT",
        "context_window": "INTEGER", "session_settings": "TEXT", "is_background_automation": "INTEGER",
    },
    "spaces": {"user_id": "TEXT"},
    "session_usage": {"session_id": "TEXT", "used": "INTEGER", "size": "INTEGER"},
}
# The bridge's INSERT lists these columns. Any other NOT NULL column without a default
# would make that INSERT fail, so a new version introducing one is incompatible.
AUTOMATION_INSERT_COLUMNS = frozenset({
    "id", "name", "prompt", "status", "schedule_type", "scheduled_at", "rrule", "cwds",
    "workspace_scope", "permission_mode", "owner_user_id", "owner_status", "created_at",
    "updated_at", "model_id", "model_is_thinking", "reasoning_effort", "context_window",
})


def column_affinity(declared):
    """SQLite's declared-type affinity rules (datatype documentation, section 3.1)."""
    name = (declared or "").upper()
    if "INT" in name:
        return "INTEGER"
    if "CHAR" in name or "CLOB" in name or "TEXT" in name:
        return "TEXT"
    if "BLOB" in name or not name:
        return "BLOB"
    if "REAL" in name or "FLOA" in name or "DOUB" in name:
        return "REAL"
    return "NUMERIC"


def check_table_columns(db, table):
    """Accept additive drift, refuse a table that cannot satisfy the bridge's SQL."""
    rows = db.execute(f"PRAGMA table_info({table})").fetchall()
    if not rows:
        raise BridgeError("SCHEMA_UNVERIFIED", f"表结构与已验证版本不符，已停止操作 {table}: 表不存在或被改名",
                          {"table": table, "problem": "missing_table"})
    # PRAGMA rows: cid, name, type, notnull, dflt_value, pk. Positional access works
    # regardless of the connection's row_factory (snapshot checks a plain connection).
    columns = {row[1]: row for row in rows}
    required = REQUIRED_COLUMNS[table]
    missing = [name for name in required if name not in columns]
    if missing:
        raise BridgeError("SCHEMA_UNVERIFIED",
                          f"表结构与已验证版本不符，已停止操作 {table}: 缺少列 {', '.join(missing)}",
                          {"table": table, "problem": "missing_columns", "columns": missing})
    wrong_types = {name: {"actual": columns[name][2] or "", "expected": wanted}
                   for name, wanted in required.items()
                   if column_affinity(columns[name][2]) != wanted}
    if wrong_types:
        wrong = [f"{name} 声明为 {info['actual'] or '空类型'}，需要 {info['expected']}"
                 for name, info in wrong_types.items()]
        raise BridgeError("SCHEMA_UNVERIFIED",
                          f"表结构与已验证版本不符，已停止操作 {table}: {'; '.join(wrong)}",
                          {"table": table, "problem": "type_mismatch", "columns": wrong_types})
    if table == "automations":
        pk_columns = [name for name, info in columns.items() if info[5]]
        unsupplied = sorted(name for name, info in columns.items()
                            if info[3] and info[4] is None and name not in AUTOMATION_INSERT_COLUMNS
                            and not (len(pk_columns) == 1 and info[5] == 1
                                     and column_affinity(info[2]) == "INTEGER"))
        if unsupplied:
            raise BridgeError("SCHEMA_UNVERIFIED",
                              f"表结构与已验证版本不符，已停止操作 {table}: "
                              f"新增无默认值的必填列 {', '.join(unsupplied)}",
                              {"table": table, "problem": "required_without_default", "columns": unsupplied})


def check_schema(db):
    """Verified DDL hashes pass; other layouts must satisfy the column contract above."""
    for table, expected in SCHEMA.items():
        row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        sql = row[0] if row else None
        if not sql or hashlib.sha256(sql.encode()).hexdigest() != expected:
            check_table_columns(db, table)
    for table in DEPENDENCY_TABLES:
        check_table_columns(db, table)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name='automations'").fetchone():
        raise BridgeError("SCHEMA_UNVERIFIED", "任务表存在未知触发器",
                          {"table": "automations", "problem": "unexpected_trigger"})

