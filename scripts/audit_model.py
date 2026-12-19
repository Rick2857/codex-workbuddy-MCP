"""Read-only evidence for the global MCP model check. Do not send prompts or log raw traces."""
import json
import re
from datetime import datetime
from pathlib import Path

import _path  # noqa: F401  (adds the repository root to sys.path)
from workbuddy_mcp.tasks import Tasks, VERSION, iso, run_history

HERE = Path(__file__).resolve().parent


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def audit():
    log = json.loads((HERE / "model-live.json").read_text("utf-8"))
    tid = log["created"]["id"]
    requested = "deepseek-v4.1-flash"
    tasks = Tasks()
    with tasks.connect() as (db, uid):
        task = db.execute("SELECT * FROM automations WHERE id=? AND owner_user_id=?", (tid, uid)).fetchone()
        require(task and tasks.owned(task) and task["name"] == log["created"]["name"], "Wrong task")
        require((task["model_id"], task["model_is_thinking"], task["reasoning_effort"], task["context_window"])
                == (requested, 1, "max", 1000000), "Stored settings differ")
        runs = run_history(db, tid)
        require(len(runs) == 1 and runs[0]["kind"] == "scheduled" and runs[0]["result_success"] == 1,
                "Expected one successful scheduled run")
        run = runs[0]
        answer = (pow(17, 43, 997) + pow(23, 29, 997)) % 997
        expected = f"{task['name'].split()[-1]}-{answer}"
        require(run["output"] == log["expected"] == expected and log["marker_match"], "Answer mismatch")
        metadata = db.execute("SELECT metadata_json FROM automation_runs WHERE automation_id=?", (tid,)).fetchone()
        sid = json.loads(metadata[0])["sessionId"]
        session = db.execute("""SELECT s.model,s.thought_level,s.context_window,s.session_settings,
                                      s.permission_mode,u.used,u.size,u.credit_json
                               FROM sessions s JOIN session_usage u ON u.session_id=s.id
                               WHERE s.id=? AND s.user_id=? AND s.is_background_automation=1""", (sid, uid)).fetchone()
        require(session and json.loads(session["session_settings"])["conversationTags"]["automationId"] == tid,
                "Session mismatch")
        require(tuple(session[:3]) == (requested, "max", 1000000) and session["size"] == 1000000,
                "Session settings differ")
        require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "Database integrity")

    # Match the exact task log, extracting only the model and effort fields of the outgoing request.
    requests = []
    thinking = False
    clamped = False
    for file in (tasks.profile / "logs").rglob(tid + "__*.log"):
        for line in file.read_text("utf-8", errors="replace").splitlines():
            thinking |= "Extended thinking enabled" in line
            clamped |= "clamped to" in line or "reasoning effort fallback" in line
            match = re.search(r"Sending request: agent=cli, model=([^, ]+),.*?reasoning_effort=([a-z]+)", line)
            if match:
                requests.append({"model": match[1], "reasoning_effort": match[2]})
    require(thinking and not clamped and requests == [{"model": requested, "reasoning_effort": "max"}],
            "Missing or conflicting request evidence")
    # A single session may contain reasoning; retain only usage counters and the final reply check.
    replies = []
    ended = False
    for file in (tasks.profile / "projects").rglob(sid + "*.jsonl"):
        for line in file.read_text("utf-8").splitlines():
            event = json.loads(line)
            ended |= event.get("type") == "acp-terminal-state" and event.get("stopReason") == "end_turn"
            if event.get("role") == "assistant" and event.get("status") == "completed":
                require(event.get("sessionId") == sid, "Unexpected message")
                require(any(p.get("type") == "output_text" and p.get("text") == expected
                            for p in event["content"]), "Assistant output mismatch")
                replies.append(event["providerData"])
    require(ended and len(replies) == 1, "Expected one completed reply")
    reply = replies[0]
    raw = reply["rawUsage"]
    require(reply["requestModelId"] == reply["model"] == raw["quota"]["model"] == requested,
            "Returned model differs")
    reasoning = raw["completion_tokens_details"]["reasoning_tokens"]
    require(reasoning > 0 and raw["prompt_tokens"] == session["used"], "Missing reasoning or usage mismatch")
    due = datetime.fromisoformat(task["scheduled_at"].replace("Z", "+00:00"))
    return dict(workbuddy=VERSION, task_id=tid, source="global Codex MCP, live WorkBuddy schedule",
                scheduled_at=task["scheduled_at"], started_at=iso(run["created_at"]), finished_at=iso(run["updated_at"]),
                delay_seconds=round(run["created_at"] / 1000 - due.timestamp(), 3),
                duration_seconds=(run["updated_at"] - run["created_at"]) / 1000,
                scheduled_runs=len(runs), output=expected, answer_verified=True, end_turn=ended,
                permissions=session["permission_mode"], session_model=session["model"],
                thought_level=session["thought_level"], extended_thinking=thinking,
                outgoing_requests=requests, effort_clamp_seen=clamped, returned_model=reply["model"],
                quota_model=raw["quota"]["model"], window=session["context_window"], usage_capacity=session["size"],
                input_tokens=raw["prompt_tokens"], output_tokens=raw["completion_tokens"], reasoning_tokens=reasoning,
                total_tokens=raw["total_tokens"], reported_credit=raw.get("credit"),
                original_credit=raw.get("original_credit"), local_credit=sum(json.loads(session["credit_json"]).values()),
                full_window_test=False, status=task["status"], deleted_at=iso(task["deleted_at"]),
                next_run_at=iso(task["next_run_at"]), quick_check="ok")


if __name__ == "__main__":
    proof = audit()
    (HERE / "model-proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof))
