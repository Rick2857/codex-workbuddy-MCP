"""Structured output models. FastMCP derives each tool's outputSchema from these."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(protected_namespaces=(), extra="ignore", populate_by_name=True)


class ConfirmRequest(BaseModel):
    confirm: bool = Field(description="Set true only to confirm this action for the user")


class RuntimeInfo(_Model):
    model_id: str | None = None
    thought_level: str | None = None
    context_window: int | None = None
    used: int | None = None
    capacity: int | None = None
    used_credits: float | None = None


class RunInfo(_Model):
    run_id: str
    status: str | None = None
    result_success: int | None = None
    created_at: int | None = None
    updated_at: int | None = None
    failure_code: str | None = None
    reason_code: str | None = None
    kind: str | None = None
    subrun_count: int = 0
    output_chars: int = 0
    output: str | None = None
    truncated: bool = False
    next_offset: int | None = None
    evidence: str | None = None
    evidence_chars: int | None = None
    evidence_truncated: bool = False
    next_evidence_offset: int | None = None
    runtime: RuntimeInfo | None = None
    parse_errors: list[str] | None = None
    stale: bool = False
    stale_seconds: int | None = None


class TaskSummary(_Model):
    id: str
    name: str
    status: str | None = None
    model_id: str | None = None
    thinking: bool | None = None
    reasoning_effort: str | None = None
    context_window: int | None = None
    schedule_type: str | None = None
    scheduled_at: str | None = None
    rrule: str | None = None
    next_run_at: str | None = None
    deleted: bool = False
    deleted_at: str | None = None
    drifted: bool = False
    drift_reason: str | None = None


class TaskDetail(TaskSummary):
    prompt: str = ""
    cwd: str = ""
    runs: list[RunInfo] = Field(default_factory=list)
    next_runs_cursor: str | None = None


class CreateResult(TaskSummary):
    idempotent: bool = False


class CreateTimesResult(_Model):
    group_id: str
    tasks: list[CreateResult] = Field(default_factory=list)
    count: int = 0
    idempotent: bool = False


class RunOnceResult(TaskSummary):
    baseline_run_id: str | None = None
    previous_next_run_at: str | None = None
    triggered_at_ms: int | None = None


class WaitResult(_Model):
    task_id: str
    baseline_run_id: str | None = None
    after_created_at_ms: int | None = None
    found: bool = False
    finished: bool = False
    timed_out: bool = False
    elapsed_seconds: float = 0.0
    run: RunInfo | None = None


class DeleteResult(_Model):
    id: str
    deleted: bool


class SkippedTask(_Model):
    id: str
    name: str = ""
    status: str | None = None
    reason: str = ""


class PauseAllResult(_Model):
    paused: list[TaskSummary] = Field(default_factory=list)
    skipped_running: list[SkippedTask] = Field(default_factory=list)
    paused_count: int = 0
    skipped_count: int = 0


class ListResult(_Model):
    version: str
    writable: bool
    tasks: list[TaskSummary] = Field(default_factory=list)
    count: int = 0
    next_cursor: str | None = None


class VersionCheck(_Model):
    expected: str = ""
    actual: str | None = None
    ok: bool = False
    verified: bool = False
    reason: str | None = None


class TableCheck(_Model):
    ok: bool = False
    actual: str | None = None
    expected: str = ""
    mode: str | None = None
    reason: str | None = None


class SchemaCheck(_Model):
    ok: bool = False
    tables: dict[str, TableCheck] = Field(default_factory=dict)
    reason: str | None = None


class TriggerCheck(_Model):
    ok: bool = False
    names: list[str] = Field(default_factory=list)


class AccountCheck(_Model):
    ok: bool = False
    user_id: str | None = None
    profile_dirs: int = 0
    reason: str | None = None


class ProfileCheck(_Model):
    path: str = ""
    exists: bool = False


class ModelCheck(_Model):
    ok: bool = False
    count: int = 0
    reason: str | None = None
    defaults_error: dict[str, Any] | None = None


class DriftedTask(_Model):
    id: str
    name: str = ""
    status: str | None = None
    reason: str = ""


class StaleRun(_Model):
    task_id: str
    run_id: str | None = None
    status: str | None = None
    age_seconds: int = 0
    reason: str = ""


class TaskCounts(_Model):
    owned: int = 0
    active: int = 0
    paused: int = 0
    running: int = 0
    stale_running: int = 0
    stale_running_runs: list[StaleRun] = Field(default_factory=list)
    stale_reason: str | None = None
    stale_error: dict[str, Any] | None = None
    drifted: int = 0
    drifted_active: int = 0
    drifted_tasks: list[DriftedTask] = Field(default_factory=list)


class BackupCheck(_Model):
    count: int = 0
    latest: str | None = None
    latest_age_seconds: int | None = None


class BackupInfo(_Model):
    name: str
    size_bytes: int = 0
    mtime_ms: int = 0
    age_seconds: int = 0
    quick_check: str | None = None
    schema_ok: bool | None = None
    schema_reason: str | None = None
    ok: bool | None = None
    reason: str | None = None


class BackupListResult(_Model):
    count: int = 0
    latest: str | None = None
    backups: list[BackupInfo] = Field(default_factory=list)


class StorageCheck(_Model):
    audit_enabled: bool = True
    audit_bytes: int = 0
    audit_rotated_files: int = 0
    audit_max_bytes: int | None = None
    audit_max_bytes_reason: str | None = None
    outbox_count: int = 0
    outbox_bytes: int = 0
    outbox_keep: int = 0
    outbox_keep_reason: str | None = None


class OutboxEntry(_Model):
    id: str | None = None
    task_id: str
    task_name: str = ""
    run_id: str
    status: str | None = None
    result_success: int | None = None
    failure_code: str | None = None
    reason_code: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    detected_at_ms: int | None = None


class OutboxResult(_Model):
    count: int = 0
    entries: list[OutboxEntry] = Field(default_factory=list)
    acked: int = 0


class BudgetCheck(_Model):
    ok: bool = False
    currency: str = "credits"
    period: str = "local_day"
    limit: float | None = None
    spent_today: float | None = None
    remaining: float | None = None
    exceeded: bool = False
    credited_runs: int = 0
    source: str = "bridge_tasks"
    reason: str | None = None


class DatabaseCheck(_Model):
    ok: bool = False
    quick_check: str | None = None
    reason: str | None = None


class DoctorResult(_Model):
    ok: bool = False
    redacted: bool = False
    profile: ProfileCheck = Field(default_factory=ProfileCheck)
    version: VersionCheck = Field(default_factory=VersionCheck)
    schema_: SchemaCheck = Field(default_factory=SchemaCheck, alias="schema")
    triggers: TriggerCheck = Field(default_factory=TriggerCheck)
    account: AccountCheck = Field(default_factory=AccountCheck)
    models: ModelCheck = Field(default_factory=ModelCheck)
    tasks: TaskCounts = Field(default_factory=TaskCounts)
    backups: BackupCheck = Field(default_factory=BackupCheck)
    storage: StorageCheck = Field(default_factory=StorageCheck)
    budget: BudgetCheck = Field(default_factory=BudgetCheck)
    write: bool = False
    database: DatabaseCheck = Field(default_factory=DatabaseCheck)


__all__ = [
    "AccountCheck", "BackupCheck", "BackupInfo", "BackupListResult", "BudgetCheck", "CreateResult",
    "CreateTimesResult",
    "DatabaseCheck", "DeleteResult", "DoctorResult", "DriftedTask", "OutboxEntry", "OutboxResult",
    "ListResult", "ModelCheck", "PauseAllResult", "ProfileCheck", "RunInfo", "RunOnceResult", "RuntimeInfo",
    "SchemaCheck", "SkippedTask", "StaleRun", "StorageCheck", "TableCheck", "TaskCounts", "TaskDetail",
    "TaskSummary", "TriggerCheck",
    "VersionCheck",
    "WaitResult",
]
