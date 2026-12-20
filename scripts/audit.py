"""Recheck the last live test and replay wb_get in a disposable copy, without a new run."""
import asyncio
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import _path  # noqa: F401  (adds the repository root to sys.path)
from workbuddy_mcp.tasks import STATE, VERSION, Tasks, iso, run_history, snapshot
from workbuddy_mcp.client import call, connect
from verify import HERE, require


async def audit():
    history = json.loads((HERE / "live-check.json").read_text("utf-8"))
    test = next(row for row in history if row["step"] == "created")
    tid = test["id"]
    tasks = Tasks()
    with tempfile.TemporaryDirectory(prefix="isolated-", dir=STATE) as tmp:
        root = Path(tmp)
        with tasks.connect() as (db, uid):
            task = db.execute("SELECT * FROM automations WHERE id=? AND owner_user_id=?", (tid, uid)).fetchone()
            require(task and tasks.owned(task) and task["name"] == test["name"], "Unexpected task")
            require(task["deleted_at"] and task["next_run_at"] is None and task["status"] == "PAUSED", "cleanup")
            require(not (task["push_to_wechat"] or task["push_to_wecom_bot"]), "unexpected push")
            require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "database quick_check")
            runs = run_history(db, tid)
            require(len(runs) == 1 and runs[0]["kind"] == "scheduled" and runs[0]["result_success"] == 1,
                    "Expected one successful scheduled run")
            run = runs[0]
            require(run["output"] == test["expected"] and run["evidence"] == "assistant_output", "Output mismatch")
            meta = db.execute("SELECT metadata_json FROM automation_runs WHERE automation_id=?", (tid,)).fetchone()
            sid = json.loads(meta[0])["sessionId"]
            usage = db.execute("SELECT credit_json FROM session_usage WHERE session_id=?", (sid,)).fetchone()
            credits = sum(json.loads(usage[0]).values()) if usage and usage[0] else None
            snapshot(db, root / "workbuddy.db")

        events: list[dict[str, Any]] = []
        for path in (tasks.profile / "projects").rglob("*.jsonl"):
            if sid in str(path):
                events.extend(json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip())
        replies = [m for m in events if m.get("type") == "message" and m.get("role") == "assistant"
                   and m.get("status") == "completed"]
        require(any(x.get("text") == test["expected"] for m in replies for x in m["content"]
                    if x.get("type") == "output_text"), "No matching assistant reply")
        require(any(m.get("type") == "acp-terminal-state" and m.get("stopReason") == "end_turn"
                    for m in events), "Missing end_turn")

        # Only the copy gets a visible, paused task and a cwd in the copy's namespace.
        (root / f"user-{uid}-personal").mkdir()
        (root / "last-launch.json").write_text(json.dumps({"version": VERSION}))
        cwd = Tasks(root, root / "state").cwd(tid)
        with closing(sqlite3.connect(root / "workbuddy.db")) as copy, copy:
            copy.execute("UPDATE automations SET deleted_at=NULL,cwds=? WHERE id=? AND status='PAUSED'",
                         (json.dumps([str(cwd)]), tid))
        async with connect("verify.py", "--serve-copy", tmp) as session:
            replay = await call(session, "wb_get", task_id=tid)
            require(replay["runs"] == runs, "MCP result mismatch")

        due = int(datetime.fromisoformat(test["scheduled_at"].replace("Z", "+00:00")).timestamp() * 1000)
        proof = dict(version=VERSION, task_id=tid, scheduled_at=test["scheduled_at"],
                     actual_start=iso(run["created_at"]), finished_at=iso(run["updated_at"]),
                     start_delay_s=(run["created_at"] - due) / 1000,
                     duration_s=(run["updated_at"] - run["created_at"]) / 1000,
                     permission=task["permission_mode"], requested_model=replies[-1]["providerData"].get("requestModelName"),
                     local_credits=credits, expected=test["expected"], scheduled_runs=runs,
                     assistant_output_exact_match=True, stop_reason="end_turn", mcp_result_replayed_on_copy=True,
                     deleted_at=iso(task["deleted_at"]), next_run_at=None, quick_check="ok")
        (HERE / "run-proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
        print(json.dumps(proof))


if __name__ == "__main__":
    asyncio.run(audit())
