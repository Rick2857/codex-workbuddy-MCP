"""Default test uses a temporary SQLite backup. --live authorizes one real model run."""
import argparse
import asyncio
import json
import secrets
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import _path  # noqa: F401  (adds the repository root to sys.path)
from workbuddy_mcp.client import call, connect
from workbuddy_mcp.tasks import KEEP_BACKUPS, STATE, VERSION, Tasks, snapshot

HERE = Path(__file__).resolve().parent


def require(test, label):
    if not test:
        raise RuntimeError(label)


def inspect_db(tasks, task_id, expected):
    # Independent read-only connection; never print other sessions or message bodies.
    with tasks.connect() as (db, _):
        rows = db.execute("""SELECT status, result_success, failure_code, reason_code, created_at,
                                    updated_at, runs_json, metadata_json FROM automation_runs
                             WHERE automation_id=? ORDER BY created_at""", (task_id,)).fetchall()
        task = db.execute("SELECT status,deleted_at,next_run_at FROM automations WHERE id=?", (task_id,)).fetchone()
        return dict(runs=[dict(status=r[0], success=r[1], failure=r[2], reason=r[3],
                              created_ms=r[4], updated_ms=r[5],
                              marker_seen=expected in ((r[6] or "") + (r[7] or ""))) for r in rows],
                    paused=task["status"] == "PAUSED", soft_deleted=task["deleted_at"] is not None,
                    no_next_run=task["next_run_at"] is None, quick_check=db.execute("PRAGMA quick_check").fetchone()[0])


async def verify(tasks, args, live):
    trail = []
    def record(step, **values):
        line = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"), step=step, **values)
        print(json.dumps(line, ensure_ascii=False), flush=True)
        trail.append(line)
        if live:
            (HERE / "live-check.json").write_text(json.dumps(trail, indent=2, ensure_ascii=False), encoding="utf-8")

    async with connect(*args) as client:
        tools = sorted(t.name for t in (await client.list_tools()).tools)
        require(tools == ["wb_acp_status", "wb_backups", "wb_configure", "wb_create", "wb_create_times",
                          "wb_delete",
                          "wb_doctor", "wb_enable",
                          "wb_get", "wb_list", "wb_models", "wb_outbox", "wb_pause", "wb_pause_all",
                          "wb_run_once", "wb_update", "wb_wait"], "tools/list")
        initial = await call(client, "wb_list")
        record("mcp_initialized", version=initial["version"], live=live, tools=tools)
        require(initial["writable"], "not writable")
        token = secrets.token_hex(4).upper()
        marker = "WBOK-" + token
        prompt = f"只回复一行，把 WBOK- 和 {token} 直接拼在一起。不要解释、调用工具、访问文件、联网或发送消息。"
        when = (datetime.now(timezone.utc) + timedelta(seconds=45)).isoformat(timespec="seconds")
        row = await call(client, "wb_create", name="定时连通性验证 " + token, prompt=prompt, when=when)
        tid = row["id"]
        try:
            record("created", **row, expected=marker)
            readback = await call(client, "wb_get", task_id=tid)
            require(readback["model_id"] == "deepseek-v4.1-flash" and readback["thinking"] is True
                    and readback["reasoning_effort"] == "max" and readback["context_window"] == 1000000,
                    "default model settings")
            require(readback["status"] == "PAUSED" and readback["next_run_at"] is None
                    and readback["prompt"] == prompt and not readback["runs"], "paused readback")
            require(inspect_db(tasks, tid, marker)["paused"], "independent readback")
            active = await call(client, "wb_enable", task_id=tid, confirmed=True)
            require(active["status"] == "ACTIVE" and active["next_run_at"] == active["scheduled_at"], "enable")
            require((await call(client, "wb_get", task_id=tid))["next_run_at"] == active["scheduled_at"], "next run")
            record("enabled_and_read_back", due=active["next_run_at"])
            if live:
                baseline_run_id = readback["runs"][0]["run_id"] if readback["runs"] else None
                limit = time.monotonic() + 600
                while time.monotonic() < limit:
                    remaining = max(0, min(60, int(limit - time.monotonic())))
                    waited = await call(client, "wb_wait", task_id=tid,
                                        after_run_id=baseline_run_id, timeout_seconds=remaining)
                    record("workbuddy_wait", **waited)
                    if waited["finished"]:
                        break
                    await asyncio.sleep(4)
                runs = (await call(client, "wb_get", task_id=tid, include_output=True))["runs"]
                record("workbuddy_runs", runs=runs)
                proof = inspect_db(tasks, tid, marker)
                record("independent_check", **proof)
                require(len(proof["runs"]) == 1 and proof["runs"][0]["success"] == 1, "No successful WorkBuddy run")
                require(runs and runs[0]["kind"] == "scheduled" and runs[0].get("output", "").strip() == marker
                        and proof["runs"][0]["marker_seen"], "Expected exact scheduled output")
            else:
                early = await client.call_tool("wb_delete", {"task_id": tid, "confirmed": True})
                require(early.isError, "active delete allowed")
                await call(client, "wb_pause", task_id=tid)
                spec = dict(model_id="deepseek-v4.1-flash", thinking=True, reasoning_effort="max")
                choices = (await call(client, "wb_models"))["models"]
                caps = next((m for m in choices if m["model_id"] == spec["model_id"]), None)
                if caps and 1000000 in caps["context_windows"] and "max" in caps["reasoning_efforts"]:
                    for invalid_size in (500000, 1048576):
                        if invalid_size in caps["context_windows"]:
                            continue
                        invalid = await client.call_tool("wb_configure", dict(task_id=tid, context_window=invalid_size,
                                                                              **spec))
                        require(invalid.isError, "non-preset length accepted")
                    saved = await call(client, "wb_configure", task_id=tid, context_window="1M", **spec)
                    require(saved["context_window"] == 1000000 and saved["thinking"] is True
                            and saved["reasoning_effort"] == "max", "model setup")
                    await call(client, "wb_enable", task_id=tid, confirmed=True)
                    record("model_preset", **saved)
                switchable = next((m for m in choices if m["can_disable_thinking"]), None)
                if switchable:
                    await call(client, "wb_pause", task_id=tid)
                    disabled = await call(client, "wb_configure", task_id=tid, model_id=switchable["model_id"],
                                          thinking=False)
                    require(disabled["thinking"] is False and disabled["reasoning_effort"] is None,
                            "thinking switch")
                    record("thinking_off_on_copy", model_id=disabled["model_id"], thinking=disabled["thinking"])
        finally:
            await call(client, "wb_pause", task_id=tid)
            await call(client, "wb_delete", task_id=tid, confirmed=True)
            final = await call(client, "wb_list")
            require(tid not in [t["id"] for t in final["tasks"]], "deleted task visible")
            cleanup = inspect_db(tasks, tid, marker)
            record("cleanup", **cleanup)
            require(cleanup["soft_deleted"] and cleanup["paused"] and cleanup["no_next_run"]
                    and cleanup["quick_check"] == "ok", "cleanup check")


async def main(live):
    tasks = Tasks()
    async with connect("server.py") as client:
        require({t.name for t in (await client.list_tools()).tools} == {"wb_acp_status", "wb_backups",
                                                                        "wb_doctor", "wb_get", "wb_list",
                                                                        "wb_models", "wb_outbox", "wb_wait"},
                "readonly tools")
        require(not (await call(client, "wb_list"))["writable"], "readonly server")
    if live:
        await verify(tasks, ["-m", "workbuddy_mcp.server", "--write"], True)
        return
    STATE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="isolated-", dir=STATE) as tmp:
        root = Path(tmp)
        with tasks.connect() as (db, uid):
            snapshot(db, root / "workbuddy.db")
        (root / f"user-{uid}-personal").mkdir()
        (root / "last-launch.json").write_text(json.dumps({"version": VERSION}), encoding="utf-8")
        source = max((tasks.profile / "product-snapshots").glob("acc-product-config*.json"),
                     key=lambda p: p.stat().st_mtime_ns)
        config = json.loads(source.read_text("utf-8-sig"))
        (root / "product-snapshots").mkdir()
        (root / "product-snapshots" / "acc-product-config-test.json").write_text(
            json.dumps({k: config[k] for k in ("agents", "models")}), encoding="utf-8")
        await verify(Tasks(root, root / "state"), ["scripts/verify.py", "--serve-copy", str(root)], False)
        require(2 <= len(list((root / "state" / "backups").glob("*.db"))) <= KEEP_BACKUPS,
                "copy backup was not refreshed and pruned")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--serve-copy", type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.serve_copy:
        from workbuddy_mcp.server import serve
        root = options.serve_copy.resolve()
        require(root.parent == STATE.resolve() and root.name.startswith("isolated-"), "unexpected test path")
        serve(Tasks(root, root / "state", write=True))
    else:
        asyncio.run(main(options.live))
