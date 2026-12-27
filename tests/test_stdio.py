"""Exercise MCP across two processes with a shared, disposable profile."""
import asyncio
import json
import os
import sys
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, get_default_environment, stdio_client
from pydantic import AnyUrl

from workbuddy_mcp.client import ENV_PASSTHROUGH, call, connect
from workbuddy_mcp.server import serve
from workbuddy_mcp.tasks import SCHEMA, Tasks, encode_position
from .fixtures import BridgeCase, TEST_HASHES

READ = {"wb_get", "wb_list", "wb_models", "wb_doctor", "wb_backups", "wb_outbox", "wb_acp_status",
        "wb_wait"}
WRITE = {"wb_create", "wb_create_times", "wb_configure", "wb_update", "wb_enable", "wb_pause",
         "wb_pause_all", "wb_delete", "wb_run_once"}
ROOT = Path(__file__).resolve().parent.parent


class StdioTests(BridgeCase):
    def test_cross_session_lifecycle(self):
        asyncio.run(self.exercise_tools())

    async def exercise_tools(self):
        args = ["-m", "tests.test_stdio", str(self.root)]
        if SCHEMA == TEST_HASHES:
            args.append("--synthetic")
        async with connect(*args, "--write") as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            self.assertEqual(set(tools), READ | WRITE)
            self.assertFalse(tools["wb_configure"].annotations.destructiveHint)
            self.assertTrue(tools["wb_run_once"].annotations.destructiveHint)
            self.assertTrue(tools["wb_doctor"].annotations.readOnlyHint)
            self.assertIn("runs", tools["wb_get"].outputSchema["properties"])
            bad_when = await client.call_tool("wb_create", {"name": "bad", "prompt": "OK",
                                                            "when": "not-a-date"})
            self.assertTrue(bad_when.isError)
            self.assertEqual(bad_when.structuredContent["code"], "INVALID_SCHEDULE")
            no_task = await client.call_tool("wb_enable", {"task_id": str(uuid.uuid4())})
            self.assertTrue(no_task.isError)
            self.assertEqual(no_task.structuredContent["code"], "TASK_NOT_FOUND")
            defaults = (await call(client, "wb_models"))["bridge_defaults"]
            task = await call(client, "wb_create", name="中文测试", prompt="仅回答 OK", when=self.when)
            self.assertEqual({k: task[k] for k in defaults}, defaults)
            self.assertEqual(task["status"], "PAUSED")
            tid = task["id"]
            updated = await call(client, "wb_configure", task_id=tid, model_id=task["model_id"],
                                 context_window="600K", reasoning_effort="low")
            self.assertEqual(updated["context_window"], 600000)
            renamed = await call(client, "wb_update", task_id=tid, prompt="仅回答 OK（更新后）",
                                 when=self.when, repeat="once")
            self.assertEqual(renamed["status"], "PAUSED")
            resources = {str(item.uri) for item in (await client.list_resources()).resources}
            self.assertIn("workbuddy://tasks", resources)
            self.assertIn("workbuddy://tasks/deleted", resources)
            self.assertIn("workbuddy://tasks/drifted", resources)
            self.assertIn("workbuddy://tasks/all", resources)
            templates = {item.uriTemplate
                         for item in (await client.list_resource_templates()).resourceTemplates}
            self.assertIn("workbuddy://tasks/{task_id}", templates)
            self.assertIn("workbuddy://tasks/{task_id}/runs/{run_id}/pages/{offset}", templates)
            self.assertIn("workbuddy://tasks/{task_id}/run-pages/{runs_cursor}", templates)
            self.assertIn("workbuddy://tasks/pages/{cursor}", templates)
            self.assertIn("workbuddy://tasks/deleted/pages/{cursor}", templates)
            self.assertIn("workbuddy://tasks/drifted/pages/{cursor}", templates)
            self.assertIn("workbuddy://tasks/all/pages/{cursor}", templates)
            listed = json.loads((await client.read_resource(AnyUrl("workbuddy://tasks"))).contents[0].text)
            self.assertTrue(listed["writable"])
            self.assertIn(tid, [task["id"] for task in listed["tasks"]])
            detail = json.loads((await client.read_resource(AnyUrl(f"workbuddy://tasks/{tid}"))).contents[0].text)
            self.assertEqual(detail["prompt"], "仅回答 OK（更新后）")
            prompt_names = {prompt.name for prompt in (await client.list_prompts()).prompts}
            self.assertEqual(prompt_names, {"schedule_digest", "review_task"})
            message = await client.get_prompt("schedule_digest", {"topic": "AI 新闻"})
            self.assertIn("AI 新闻", message.messages[0].content.text)
            refused = await client.call_tool("wb_enable", {"task_id": tid})
            self.assertTrue(refused.isError)
            self.assertEqual(refused.structuredContent["code"], "CONFIRMATION_REQUIRED")
            self.assertEqual(refused.structuredContent["details"]["action"], "wb_enable")
            self.assertEqual((await call(client, "wb_get", task_id=tid))["status"], "PAUSED")
            self.assertEqual((await call(client, "wb_enable", task_id=tid, confirmed=True))["status"], "ACTIVE")
            unconfirmed = await client.call_tool("wb_run_once", {"task_id": tid})
            self.assertTrue(unconfirmed.isError)
            self.assertEqual(unconfirmed.structuredContent["code"], "CONFIRMATION_REQUIRED")
            once = await call(client, "wb_run_once", task_id=tid, confirmed=True)
            self.assertEqual(once["status"], "ACTIVE")
            self.assertIsNone(once["baseline_run_id"])
            self.assertIn("previous_next_run_at", once)
            paused_all = await call(client, "wb_pause_all")
            self.assertEqual(paused_all["paused_count"], 1)
            self.assertEqual([task["id"] for task in paused_all["paused"]], [tid])
            self.assertEqual(paused_all["skipped_running"], [])

        # Only this test writes a synthetic result. The bridge reads it via wb_get.
        text = "内容" * 2100
        self.db.execute("""INSERT INTO automation_runs
            (thread_id,automation_id,status,runs_json,created_at,updated_at)
            VALUES('r',?,'ACCEPTED',?,1,2)""", (tid, json.dumps([{"output": text}])))
        async with connect(*args) as client:
            self.assertEqual({t.name for t in (await client.list_tools()).tools}, READ)
            summary = await call(client, "wb_list")
            self.assertFalse(summary["writable"])
            self.assertEqual(summary["count"], 1)
            self.assertIsNone(summary["next_cursor"])
            self.assertEqual([t["id"] for t in summary["tasks"]], [tid])
            future_cursor = encode_position(10**15, "zz")
            page_doc = json.loads((await client.read_resource(
                AnyUrl(f"workbuddy://tasks/all/pages/{future_cursor}"))).contents[0].text)
            self.assertEqual(page_doc["count"], 1)
            self.assertEqual([task["id"] for task in page_doc["tasks"]], [tid])
            waited = await call(client, "wb_wait", task_id=tid, timeout_seconds=0)
            self.assertTrue(waited["found"])
            self.assertFalse(waited["finished"])
            self.assertTrue(waited["timed_out"])
            self.assertEqual(waited["run"]["run_id"], "r")
            backups = await call(client, "wb_backups", check=True)
            self.assertGreaterEqual(backups["count"], 1)
            self.assertIsNotNone(backups["latest"])
            self.assertTrue(all(entry["ok"] for entry in backups["backups"]))
            self.assertTrue(all(entry["quick_check"] == "ok" for entry in backups["backups"]))
            outbox = await call(client, "wb_outbox")
            self.assertEqual(outbox["count"], 0)
            self.assertEqual(outbox["entries"], [])
            acp = await call(client, "wb_acp_status")
            self.assertFalse(acp["verified"])
            self.assertFalse(acp["connect_attempted"])
            self.assertIn("editor-sdk-recent-port.json", acp["discovery_files"])
            self.assertTrue((await call(client, "wb_doctor"))["ok"])
            redacted = await call(client, "wb_doctor", redact=True)
            self.assertTrue(redacted["redacted"])
            self.assertEqual(redacted["profile"]["path"], "<redacted>")
            self.assertEqual(redacted["account"]["user_id"], "<redacted>")
            missing = await client.call_tool("wb_get", {"task_id": str(uuid.uuid4())})
            self.assertTrue(missing.isError)
            self.assertIn("TASK_NOT_FOUND: ", missing.content[0].text)
            self.assertEqual(missing.structuredContent["code"], "TASK_NOT_FOUND")
            self.assertTrue(missing.structuredContent["message"])
            self.assertFalse(missing.structuredContent["retryable"])
            self.assertEqual(missing.structuredContent["details"], {})
            bad_args = await client.call_tool("wb_get", {"task_id": tid, "offset": 5})
            self.assertTrue(bad_args.isError)
            self.assertEqual(bad_args.structuredContent["code"], "INVALID_ARGUMENT")
            self.assertFalse(bad_args.structuredContent["retryable"])
            bad_type = await client.call_tool("wb_wait", {"task_id": tid, "timeout_seconds": "soon"})
            self.assertTrue(bad_type.isError)
            self.assertEqual(bad_type.structuredContent["code"], "INVALID_ARGUMENT")
            self.assertFalse(bad_type.structuredContent["retryable"])
            self.assertTrue(bad_type.structuredContent["details"]["errors"])
            lean = await call(client, "wb_get", task_id=tid)
            self.assertFalse(lean["runs"][0].get("output"))
            self.assertEqual(lean["runs"][0]["output_chars"], len(text))
            self.assertEqual(lean["prompt"], "仅回答 OK（更新后）")
            result = await call(client, "wb_get", task_id=tid, include_output=True)
            self.assertEqual(result["reasoning_effort"], "low")
            first = result["runs"][0]
            second = await call(client, "wb_get", task_id=tid, run_id=first["run_id"],
                                offset=first["next_offset"], include_output=True)
            self.assertEqual(first["output"] + second["runs"][0]["output"], text)
            page_doc = json.loads((await client.read_resource(
                AnyUrl(f"workbuddy://tasks/{tid}/runs/r/pages/{first['next_offset']}"))).contents[0].text)
            self.assertEqual(page_doc["output"], second["runs"][0]["output"])
        async with connect(*args, "--write") as client:
            self.assertEqual((await call(client, "wb_pause", task_id=tid))["status"], "PAUSED")
            self.assertTrue((await call(client, "wb_delete", task_id=tid, confirmed=True))["deleted"])
            self.assertEqual((await call(client, "wb_list"))["tasks"], [])
            deleted_doc = json.loads((await client.read_resource(AnyUrl("workbuddy://tasks/deleted"))).contents[0].text)
            deleted_row = next(task for task in deleted_doc["tasks"] if task["id"] == tid)
            self.assertTrue(deleted_row["deleted"])
        audit_file = self.root / "state" / "audit.jsonl"
        self.assertTrue(audit_file.exists())
        entries = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines() if line]
        logged = [entry["tool"] for entry in entries]
        for tool in ("wb_create", "wb_configure", "wb_update", "wb_pause_all", "wb_enable",
                     "wb_run_once", "wb_pause", "wb_delete"):
            self.assertIn(tool, logged)
        self.assertTrue(any(entry.get("outcome") == "ERROR" and entry.get("code") == "INVALID_SCHEDULE"
                            for entry in entries))
        self.assertTrue(all("time" in entry and "outcome" in entry for entry in entries))
        self.assertNotIn("仅回答 OK", json.dumps(entries, ensure_ascii=False))
        enable_entries = [entry for entry in entries if entry["tool"] == "wb_enable"]
        self.assertTrue(any(entry.get("confirmation") == "argument" and entry.get("confirmed") is True
                            for entry in enable_entries))
        self.assertTrue(any(entry.get("confirmation") == "required" and entry.get("confirmed") is False
                            and entry.get("code") == "CONFIRMATION_REQUIRED" for entry in enable_entries))
        self.assertTrue(any(entry.get("confirmation") == "preflight_failed"
                            and entry.get("code") == "TASK_NOT_FOUND" for entry in enable_entries))
        run_entries = [entry for entry in entries if entry["tool"] == "wb_run_once"]
        self.assertTrue(any(entry.get("confirmation") == "argument" for entry in run_entries))
        self.assertTrue(any(entry.get("confirmation") == "required" for entry in run_entries))
        delete_entries = [entry for entry in entries if entry["tool"] == "wb_delete"]
        self.assertTrue(any(entry.get("confirmation") == "argument" and entry.get("confirmed") is True
                            for entry in delete_entries))

    def test_invalid_defaults_env_reports_structured_error(self):
        asyncio.run(self.exercise_invalid_defaults())

    def test_elicitation_confirmation(self):
        asyncio.run(self.exercise_elicitation())

    def test_elicitation_detects_change_during_prompt(self):
        asyncio.run(self.exercise_elicitation_race())

    async def exercise_elicitation_race(self):
        tid = self.tasks.create("确认漂移", "原始提示", self.when)["id"]
        prompts = []
        mutated = {"done": False}

        async def callback(context, params):
            prompts.append(params.message)
            if not mutated["done"]:
                mutated["done"] = True
                self.db.execute("UPDATE automations SET prompt='确认期间被替换' WHERE id=?", (tid,))
            return types.ElicitResult(action="accept", content={"confirm": True})

        args = ["-m", "tests.test_stdio", str(self.root)]
        if SCHEMA == TEST_HASHES:
            args.append("--synthetic")
        env = {**get_default_environment(), "LOCALAPPDATA": os.environ["LOCALAPPDATA"]}
        env.update({name: os.environ[name] for name in ENV_PASSTHROUGH if name in os.environ})
        params = StdioServerParameters(command=sys.executable,
                                       args=["-E", "-s", "-X", "utf8", *args, "--write"],
                                       cwd=str(ROOT), env=env)
        async with stdio_client(params) as (source, sink):
            async with ClientSession(source, sink, elicitation_callback=callback) as client:
                await client.initialize()
                result = await client.call_tool("wb_enable", {"task_id": tid})
                self.assertTrue(result.isError)
                data = result.structuredContent or {}
                self.assertEqual(data["code"], "TASK_CHANGED")
                self.assertEqual(data["details"]["task_id"], tid)
                self.assertIn("expected_fingerprint", data["details"])
                self.assertEqual(len(prompts), 1)
                self.assertIn(tid, prompts[0])
                self.assertEqual(self.tasks.get(tid)["status"], "PAUSED")
                self.assertEqual(self.tasks.get(tid)["prompt"], "确认期间被替换")

    def test_create_times_stdio(self):
        asyncio.run(self.exercise_create_times())

    async def exercise_create_times(self):
        args = ["-m", "tests.test_stdio", str(self.root)]
        if SCHEMA == TEST_HASHES:
            args.append("--synthetic")
        async with connect(*args, "--write") as client:
            result = await call(client, "wb_create_times", name="多时段", prompt="OK",
                                times=["09:00", "18:00"],
                                group_id="00000000-0000-4000-8000-0000000000bb")
            self.assertEqual(result["count"], 2)
            self.assertEqual([task["status"] for task in result["tasks"]], ["PAUSED", "PAUSED"])
            again = await call(client, "wb_create_times", name="多时段", prompt="OK",
                               times=["18:00", "09:00"],
                               group_id="00000000-0000-4000-8000-0000000000bb")
            self.assertTrue(again["idempotent"])
            self.assertEqual([task["id"] for task in again["tasks"]],
                             [task["id"] for task in result["tasks"]])
        self.assertEqual(self.tasks.list()["count"], 2)

    async def exercise_elicitation(self):
        tid = self.tasks.create("确认测试", "OK", self.when)["id"]
        prompts = []
        approve = {"value": False}

        async def callback(context, params):
            prompts.append(params.message)
            if approve["value"]:
                return types.ElicitResult(action="accept", content={"confirm": True})
            return types.ElicitResult(action="decline")

        args = ["-m", "tests.test_stdio", str(self.root)]
        if SCHEMA == TEST_HASHES:
            args.append("--synthetic")
        env = {**get_default_environment(), "LOCALAPPDATA": os.environ["LOCALAPPDATA"]}
        env.update({name: os.environ[name] for name in ENV_PASSTHROUGH if name in os.environ})
        params = StdioServerParameters(command=sys.executable,
                                       args=["-E", "-s", "-X", "utf8", *args, "--write"],
                                       cwd=str(ROOT), env=env)
        async with stdio_client(params) as (source, sink):
            async with ClientSession(source, sink, elicitation_callback=callback) as client:
                await client.initialize()
                declined = await client.call_tool("wb_enable", {"task_id": tid})
                self.assertTrue(declined.isError)
                declined_data = declined.structuredContent or {}
                self.assertEqual(declined_data["code"], "USER_DECLINED")
                self.assertEqual(declined_data["details"]["elicitation_action"], "decline")
                self.assertEqual(self.tasks.get(tid)["status"], "PAUSED")
                approve["value"] = True
                enabled = await client.call_tool("wb_enable", {"task_id": tid})
                self.assertFalse(enabled.isError)
                self.assertEqual((enabled.structuredContent or {})["status"], "ACTIVE")
                self.assertEqual(self.tasks.get(tid)["status"], "ACTIVE")
                self.assertEqual(len(prompts), 2)
                self.assertIn(tid, prompts[0])
                self.assertIn("wb_enable", prompts[0])
                self.assertIn("确认测试", prompts[0])
                self.assertIn("提示词摘要", prompts[0])
                self.assertIn("模型", prompts[0])
                delete_active = await client.call_tool("wb_delete", {"task_id": tid})
                self.assertTrue(delete_active.isError)
                self.assertEqual((delete_active.structuredContent or {})["code"], "TASK_STATE")
                self.assertEqual(len(prompts), 2)
                triggered = await client.call_tool("wb_run_once", {"task_id": tid})
                self.assertFalse(triggered.isError)
                self.assertEqual((triggered.structuredContent or {})["status"], "ACTIVE")
                await call(client, "wb_pause", task_id=tid)
                deleted = await client.call_tool("wb_delete", {"task_id": tid})
                self.assertFalse(deleted.isError)
                self.assertTrue((deleted.structuredContent or {})["deleted"])
                self.assertEqual(len(prompts), 4)
                self.assertIn("确认测试", prompts[2])
        audit_file = self.root / "state" / "audit.jsonl"
        audit_entries = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines() if line]
        enable_audit = [entry for entry in audit_entries if entry["tool"] == "wb_enable"]
        self.assertTrue(any(entry.get("confirmation") == "declined" and entry.get("confirmed") is False
                            and entry.get("code") == "USER_DECLINED" for entry in enable_audit))
        self.assertTrue(any(entry.get("confirmation") == "elicitation" and entry.get("confirmed") is True
                            and entry.get("outcome") == "OK" for entry in enable_audit))
        self.assertTrue(any(entry.get("confirmation") == "elicitation"
                            for entry in audit_entries if entry["tool"] == "wb_run_once"))
        self.assertTrue(any(entry.get("confirmation") == "preflight_failed" and entry.get("code") == "TASK_STATE"
                            for entry in audit_entries if entry["tool"] == "wb_delete"))
        self.assertTrue(any(entry.get("confirmation") == "elicitation" and entry.get("outcome") == "OK"
                            for entry in audit_entries if entry["tool"] == "wb_delete"))

    async def exercise_invalid_defaults(self):
        args = ["-m", "tests.test_stdio", str(self.root)]
        if SCHEMA == TEST_HASHES:
            args.append("--synthetic")
        with patch.dict(os.environ, {"WORKBUDDY_MCP_DEFAULT_THINKING": "maybe"}):
            async with connect(*args, "--write") as client:
                result = await client.call_tool("wb_models", {})
                self.assertFalse(result.isError)
                listed = result.structuredContent or {}
                self.assertIsNone(listed["bridge_defaults"])
                self.assertEqual(listed["bridge_defaults_error"]["code"], "INVALID_CONFIGURATION")
                self.assertEqual(listed["bridge_defaults_error"]["details"]["env"],
                                 "WORKBUDDY_MCP_DEFAULT_THINKING")
                self.assertTrue(listed["models"])
                report = await call(client, "wb_doctor")
                self.assertFalse(report["ok"])
                self.assertFalse(report["models"]["ok"])
                self.assertEqual(report["models"]["reason"], "INVALID_CONFIGURATION")
                self.assertEqual(report["models"]["defaults_error"]["code"], "INVALID_CONFIGURATION")
                created = await client.call_tool("wb_create", {"name": "x", "prompt": "OK",
                                                               "when": self.when})
                self.assertTrue(created.isError)
                self.assertEqual(created.structuredContent["code"], "INVALID_CONFIGURATION")
                explicit = await call(client, "wb_create", name="显式", prompt="OK", when=self.when,
                                      model_id="switchable", thinking=False, context_window=600000)
                self.assertEqual((explicit["model_id"], explicit["thinking"], explicit["reasoning_effort"],
                                  explicit["context_window"]), ("switchable", False, None, 600000))


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("wb-mcp-test-"):
        raise ValueError("Expected a disposable test profile")
    with patch.dict(SCHEMA, TEST_HASHES if "--synthetic" in sys.argv else {}):
        serve(Tasks(root, root / "state", write="--write" in sys.argv))
