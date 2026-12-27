# Security Policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Use GitHub's private vulnerability reporting on this repository
(**Security** tab → **Report a vulnerability**). If that is unavailable, open an
issue containing only a short, non-sensitive summary and ask the maintainer to
contact you privately.

Never include a real database, model catalog, task ID, prompt, run output,
credential or machine path in the report. Reproduce with a disposable profile
from `tests/` or with a redacted static copy made by `scripts/schema_diff.py`.

Expect an acknowledgement within a week. Please give the maintainer a reasonable
window to fix the issue before publishing details.

## Supported versions

Only the latest `main` and the most recent release are supported. This is a Windows-only,
single-user adapter. The WorkBuddy version string is diagnostic; the bridge refuses to
operate when the task tables, referenced columns, type affinities, INSERT constraints or
account match no longer satisfy its schema contract.

## Threat model

What this project assumes and what it will not protect against:

- **Local data.** The bridge reads and, with `--write`, modifies the personal
  `workbuddy.db` under `%USERPROFILE%\.workbuddy-ai`, and stores full snapshots under
  `%LOCALAPPDATA%\WorkBuddyMCP\backups`. Those snapshots contain private task and
  session data. Directory permissions are the ones WorkBuddy already uses; there is
  no additional encryption. The state directory also holds `audit.jsonl` (write tool
  name, task ID, outcome code, count fields and confirmation provenance; never prompt,
  task name or output text) with size-based rotation (`WORKBUDDY_MCP_AUDIT_MAX_BYTES`,
  default 2 MB, three rotated copies), and the `outbox/` directory plus
  `outbox-state.json` (completion metadata only: task ID/name, run ID, status,
  success/failure codes and timestamps; newest `WORKBUDDY_MCP_OUTBOX_KEEP` entries,
  default 500; `outbox-state.json` also keeps hashed `task_id/run_id` fingerprints with
  last-updated timestamps, newest 2000, to avoid duplicate notifications). A short-lived
  `outbox-state.lock` file serializes state updates across processes (stale locks older
  than 30 seconds are cleared). `groups/<group_id>.json` stores the time set and repeat
  rule bound to a `wb_create_times` group (no prompt text). Audit can be disabled with
  `WORKBUDDY_MCP_AUDIT=false`.
  `scripts/restore.py` validates a snapshot and saves a `before-restore-*.db` safety
  snapshot before overwriting the live database; on a restore/verification failure it
  automatically writes that safety snapshot back (both the safety snapshot and rollback
  use SQLite `quick_check` only, so a drifted live schema does not block recovery; the
  source snapshot being restored still requires the schema and account gates), and
  refuses while WorkBuddy appears to be running or the database is locked unless
  `--force` is given.
- **Untrusted model output.** Prompts, results and evidence returned by `wb_get` are
  untrusted text. The server never executes, resolves or follows content returned by
  WorkBuddy. A client that treats that text as instructions can still be influenced
  by model output; this is a prompt-injection risk of the client, not of the bridge.
  To limit that risk, `wb_enable`, `wb_run_once` and `wb_delete` ask the user through
  MCP elicitation when the client supports it, and otherwise fail with
  `CONFIRMATION_REQUIRED` until the caller passes `confirmed=true` after explicit user
  approval. Before prompting, the server runs read-only preflight checks so invalid or
  already-no-op requests fail without a prompt. The confirmation text includes a prompt
  excerpt (untrusted text shown only for identification; the server never executes it)
  plus schedule, model and budget summary. The preflight fingerprint is rechecked inside
  the final write transaction (`TASK_CHANGED` on mismatch), so content changed during a
  confirmation prompt is not enabled/deleted/triggered. A client that always passes
  `confirmed=true` or auto-approves elicitation bypasses the user prompt and must be
  trusted.
- **No network.** The server speaks stdio only. It opens no port, sends no telemetry
  and uses no credentials. The CLI spawns a local child process with a standard
  environment. `wb_acp_status` only reads local discovery-file metadata and the process
  list: it opens no socket, performs no ACP handshake and never returns secret values
  found in discovery files (only key names and a numeric candidate port).
- **Explicit write mode.** Only read tools are registered unless `--write` is passed.
  A checked snapshot is taken before the first write of a batch and refreshed after each
  successful commit. Read-only mode writes no WorkBuddy database rows; local state files
  (outbox notifications when `wb_wait` observes a finished run, `wb_outbox` and
  `wb_backups` metadata scans) may still be maintained under the state directory.
- **Fail closed.** A changed task or dependency table, an unexpected trigger, an
  ambiguous account or a task whose name prefix or workspace changed is rejected rather
  than guessed.
- **Ownership.** Tasks created by this bridge (`[WB-MCP] ` prefix plus a dedicated
  workspace under `%LOCALAPPDATA%`) are listed and modified by default. The explicit
  `include_deleted` / `include_drifted` flags can expose soft-deleted or drifted
  bridge-like tasks for inspection, but writes to drifted tasks still fail closed.

Out of scope: vulnerabilities in WorkBuddy itself, account-level credit spend caused
by tasks the user authorized, model quality, and the terms of use of WorkBuddy or any
MCP client. Report those to the respective vendor.

## Hardening for users

- Give write access to trusted MCP clients only.
- Keep `%LOCALAPPDATA%\WorkBuddyMCP\backups` and task folders private; they are not
  sandboxed. Do not share snapshots, `audit.jsonl` or outbox files as if they were
  redacted reports; use `wb_doctor(redact=true)` before sharing diagnostics.
- Do not put credentials in prompts, logs or command lines.
- Discovery files under the WorkBuddy profile may contain credentials; only share
  `wb_acp_status` output, which reports key names and candidate ports but not values.
