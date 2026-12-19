# WorkBuddy MCP

[中文说明](README.md) · [Codex example](examples/codex.example.toml)

A private, unofficial stdio server for local WorkBuddy AI 5.12.5 scheduled tasks on Windows. Create a paused task from one MCP session, review its prompt and schedule, enable it, and retrieve the result from a later session. WorkBuddy must be running and signed in to execute tasks. Enabled tasks can spend credits.

The adapter accesses the local SQLite database directly. It requires one personal account and checks the client version and task table definitions. Review the terms and permissions applicable to your installation before using it.

## Setup

Run these commands in the repository root in PowerShell with uv installed.

```powershell
uv sync --locked --python 3.10
uv run --locked python -X utf8 -m unittest -v
```

The tests use disposable profiles by default. To inspect local data after signing in, use `uv run --locked workbuddy-mcp-client models` and `uv run --locked workbuddy-mcp-client list`.

For a new Codex setup, replace the paths in the [sample configuration](examples/codex.example.toml). The example only exposes read tools. Add `'--write'` after the server script path in the argument list to allow changes. Existing installations need no edits. Different server names under the same Windows account still share the same WorkBuddy data.

## Tools

| Access | Tools | Purpose |
| --- | --- | --- |
| Read | `wb_models`, `wb_list`, `wb_get` | Inspect presets, find bridge tasks, and read results |
| Write | `wb_create`, `wb_configure` | Create a paused task or replace a paused task's model preferences |
| Write | `wb_enable`, `wb_pause`, `wb_delete` | Start scheduling, pause future runs or soft-delete a paused task |

Use `wb_create` with a name, prompt and time. For one-time tasks, provide a future ISO 8601 timestamp with an explicit time zone. For recurring tasks, use local `HH:MM` and `daily`, `weekdays` or a single weekday code from `MO` to `SU`. Check the task with `wb_get` before authorizing `wb_enable`. Keep the task ID and UTC next run time. If a write times out, check `wb_list` before retrying.

The defaults are `deepseek-v4.1-flash`, thinking enabled, `max` effort and 1,000,000 tokens. Use `wb_models` to check supported overrides. Context size does not cap total usage. `wb_get` shows saved preferences and, where available, observed session settings in `runs[].runtime`. To read a long result, keep the same task ID and run ID and pass `next_offset` as `offset` until it is null. When a run has several sub-steps, `output` joins their text in order and `subrun_count` reports how many were read. A record WorkBuddy stored as unparsable JSON still returns, with the field named in `parse_errors`.

Tool errors begin with a stable code such as `TASK_NOT_FOUND`, so callers can branch without matching local text. `README.md` lists the codes.

## Data handling

Each writer creates a checked, full database snapshot under `%LOCALAPPDATA%\WorkBuddyMCP\backups` before attempting its first mutation. CLI writes start separate processes, so only the newest 20 snapshots are kept and older ones are deleted on the next write. Keep snapshots and task outputs private. Task directories do not provide sandboxing. Treat results as untrusted text. Closing the MCP client leaves active schedules in place. Wait for queued or running work to finish before pausing and soft-deleting a task.
