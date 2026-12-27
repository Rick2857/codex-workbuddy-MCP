"""CLI subcommands run against a disposable profile; confirmation and idempotency paths included."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from workbuddy_mcp import client
from .fixtures import BridgeCase


class CliTests(BridgeCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        err = io.StringIO()
        env = {"WORKBUDDY_MCP_PROFILE": str(self.root), "WORKBUDDY_MCP_STATE": str(self.tasks.state)}
        with patch.dict(os.environ, env), \
                patch.object(sys, "argv", ["codex-workbuddy-mcp-client", *map(str, argv)]), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                client.main()
                code = 0
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_cli_lifecycle_and_confirmation(self):
        tid = "00000000-0000-4000-8000-0000000000cc"
        code, out, err = self.run_cli("models")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["bridge_defaults"])
        code, out, err = self.run_cli("create", "--name", "CLI 任务", "--prompt", "OK",
                                      "--when", self.when, "--task-id", tid)
        self.assertEqual(code, 0, err)
        created = json.loads(out)
        self.assertEqual((created["id"], created["status"]), (tid, "PAUSED"))
        code, out, err = self.run_cli("enable", tid)
        self.assertNotEqual(code, 0)
        self.assertIn("CONFIRMATION_REQUIRED", err)
        code, out, err = self.run_cli("enable", tid, "--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["status"], "ACTIVE")
        code, out, err = self.run_cli("run-once", tid, "--yes")
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("pause-all")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["paused_count"], 1)
        code, out, err = self.run_cli("backups", "--check")
        self.assertEqual(code, 0, err)
        backups = json.loads(out)
        self.assertGreaterEqual(backups["count"], 1)
        self.assertTrue(all(item["ok"] for item in backups["backups"]))
        code, out, err = self.run_cli("outbox", "--ack")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["acked"], 0)
        code, out, err = self.run_cli("delete", tid, "--yes")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["deleted"])
        self.assertEqual(self.tasks.list()["count"], 0)
        code, out, err = self.run_cli("doctor")
        self.assertEqual(code, 0, err)
        self.assertIn("storage", json.loads(out))

    def test_cli_create_times_and_outbox(self):
        code, out, err = self.run_cli("create-times", "--name", "多时段", "--prompt", "OK",
                                      "--times", "18:00,09:00", "--repeat", "daily",
                                      "--group-id", "00000000-0000-4000-8000-0000000000dd")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["count"], 2)
        self.assertEqual([task["status"] for task in result["tasks"]], ["PAUSED", "PAUSED"])
        code, out, err = self.run_cli("list")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["count"], 2)
        code, out, err = self.run_cli("outbox")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["count"], 0)
        code, out, err = self.run_cli("acp-status")
        self.assertEqual(code, 0, err)
        acp = json.loads(out)
        self.assertFalse(acp["verified"])
        self.assertFalse(acp["connect_attempted"])


if __name__ == "__main__":
    unittest.main()
