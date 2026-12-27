"""Restoring a snapshot is validated and snapshots the live database before overwriting it."""
import importlib.util
import io
import json
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from workbuddy_mcp.errors import BridgeError
from workbuddy_mcp.tasks import check_schema
from .fixtures import BridgeCase

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location("restore_script", ROOT / "scripts" / "restore.py")
assert _spec is not None and _spec.loader is not None
restore_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(restore_script)


class RestoreTests(BridgeCase):
    @staticmethod
    def count(path):
        with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT count(*) FROM automations").fetchone()[0]

    def snapshot_name(self):
        files = sorted((self.tasks.state / "backups").glob("before-*.db"))
        return files[0].name

    def test_restore_validates_and_snapshots_live_first(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        self.assertEqual(self.count(self.tasks.db_path), 1)
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            result = restore_script.restore(name, self.root, self.tasks.state, yes=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["restored_from"], name)
            self.assertEqual(result["live_quick_check"], "ok")
            self.assertTrue(result["schema_ok"])
            self.assertEqual(self.count(self.tasks.db_path), 0)
            self.assertEqual(self.count(self.tasks.state / "backups" / result["safety_backup"]), 1)
            self.assertTrue(result["safety_backup"].startswith("before-restore-"))
            again = restore_script.restore(name, self.root, self.tasks.state, yes=True)
            self.assertTrue(again["ok"])
            self.assertEqual(self.count(self.tasks.db_path), 0)

    def test_restore_requires_confirmation(self):
        self.tasks.create("已恢复", "OK", self.when)
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            with self.assertRaises(RuntimeError):
                restore_script.restore(self.snapshot_name(), self.root, self.tasks.state)
            self.assertEqual(self.count(self.tasks.db_path), 1)

    def test_restore_refuses_running_workbuddy_unless_forced(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        with patch.object(restore_script, "workbuddy_processes", return_value=["WorkBuddy.exe"]):
            with self.assertRaises(RuntimeError) as caught:
                restore_script.restore(name, self.root, self.tasks.state, yes=True)
            self.assertIn("WorkBuddy", str(caught.exception))
            self.assertEqual(self.count(self.tasks.db_path), 1)
            result = restore_script.restore(name, self.root, self.tasks.state, yes=True, force=True)
            self.assertEqual(self.count(self.tasks.db_path), 0)
            self.assertTrue(result["ok"])

    def test_restore_refuses_corrupt_or_incompatible_snapshot(self):
        self.tasks.create("已恢复", "OK", self.when)
        bad = self.tasks.state / "backups" / "before-9999999999999-badbadbad.db"
        bad.write_bytes(b"not a sqlite database")
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            with self.assertRaises(RuntimeError):
                restore_script.restore(bad.name, self.root, self.tasks.state, yes=True)
        self.assertEqual(self.count(self.tasks.db_path), 1)
        self.assertFalse(list((self.tasks.state / "backups").glob("before-restore-*.db")))

    def test_restore_refuses_missing_or_self(self):
        self.tasks.create("已恢复", "OK", self.when)
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            with self.assertRaises(RuntimeError):
                restore_script.restore("before-nope.db", self.root, self.tasks.state, yes=True)
            with self.assertRaises(RuntimeError):
                restore_script.restore(self.tasks.db_path, self.root, self.tasks.state, yes=True)
        with redirect_stdout(io.StringIO()):
            self.assertNotEqual(restore_script.main([str(self.tasks.db_path), "--profile", str(self.root),
                                                     "--state", str(self.tasks.state), "--yes"]), 0)

    def test_restore_failure_rolls_back_to_safety_snapshot(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        real_apply = restore_script._apply_snapshot
        calls = []

        def apply_then_fail(source, db_path, **kwargs):
            calls.append(Path(source).name)
            real_apply(source, db_path, **kwargs)
            if len(calls) == 1:
                raise RuntimeError("simulated post-restore verification failure")

        with patch.object(restore_script, "workbuddy_processes", return_value=[]), \
                patch.object(restore_script, "_apply_snapshot", side_effect=apply_then_fail):
            with self.assertRaises(restore_script.RestoreError) as caught:
                restore_script.restore(name, self.root, self.tasks.state, yes=True)
        error = caught.exception
        self.assertEqual(error.phase, "restore")
        self.assertTrue(error.rolled_back)
        self.assertIsNone(error.rollback_error)
        self.assertEqual(calls, [name, error.safety_backup])
        self.assertTrue(str(error.safety_backup).startswith("before-restore-"))
        self.assertEqual(self.count(self.tasks.db_path), 1)
        self.assertEqual(self.count(self.tasks.state / "backups" / error.safety_backup), 1)

    def test_restore_snapshot_failure_does_not_touch_live_database(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        with patch.object(restore_script, "workbuddy_processes", return_value=[]), \
                patch.object(restore_script, "snapshot",
                             side_effect=BridgeError("BACKUP_FAILED", "simulated disk full")):
            with self.assertRaises(restore_script.RestoreError) as caught:
                restore_script.restore(name, self.root, self.tasks.state, yes=True)
        error = caught.exception
        self.assertEqual(error.phase, "safety_snapshot")
        self.assertIsNone(error.safety_backup)
        self.assertIsNone(error.rolled_back)
        self.assertIn("当前数据库未改动", str(error))
        self.assertEqual(self.count(self.tasks.db_path), 1)
        self.assertFalse(list((self.tasks.state / "backups").glob("before-restore-*.db")))

    def test_restore_main_reports_phase_and_rollback_fields(self):
        self.tasks.create("已恢复", "OK", self.when)
        out = io.StringIO()
        with patch.object(restore_script, "workbuddy_processes", return_value=[]), redirect_stdout(out):
            code = restore_script.main([str(self.tasks.db_path), "--profile", str(self.root),
                                        "--state", str(self.tasks.state), "--yes"])
        self.assertNotEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["phase"], "validate")
        self.assertIn("safety_backup", payload)
        self.assertIn("rolled_back", payload)

    def test_restore_main_success(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        out = io.StringIO()
        with patch.object(restore_script, "workbuddy_processes", return_value=[]), redirect_stdout(out):
            code = restore_script.main([name, "--profile", str(self.root),
                                        "--state", str(self.tasks.state), "--yes"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["restored_from"], name)
        self.assertEqual(self.count(self.tasks.db_path), 0)

    def test_workbuddy_processes_probe_returns_a_list(self):
        self.assertIsInstance(restore_script.workbuddy_processes(), list)

    def test_restore_recovers_when_live_schema_is_incompatible(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        self.db.execute("ALTER TABLE automations DROP COLUMN reasoning_effort")
        self.assertEqual(self.count(self.tasks.db_path), 1)
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            result = restore_script.restore(name, self.root, self.tasks.state, yes=True)
        self.assertTrue(result["ok"])
        self.assertEqual(self.count(self.tasks.db_path), 0)
        with closing(sqlite3.connect(self.tasks.db_path.as_uri() + "?mode=ro", uri=True)) as db:
            check_schema(db)
        safety = self.tasks.state / "backups" / result["safety_backup"]
        with closing(sqlite3.connect(safety.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM automations").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            columns = {row[1] for row in db.execute("PRAGMA table_info(automations)")}
            self.assertNotIn("reasoning_effort", columns)

    def test_restore_rollback_accepts_incompatible_safety_snapshot(self):
        self.tasks.create("已恢复", "OK", self.when)
        name = self.snapshot_name()
        self.db.execute("ALTER TABLE automations DROP COLUMN reasoning_effort")
        real_apply = restore_script._apply_snapshot
        calls = []

        def apply_then_fail(source, db_path, **kwargs):
            calls.append(Path(source).name)
            real_apply(source, db_path, **kwargs)
            if len(calls) == 1:
                raise RuntimeError("simulated post-restore verification failure")

        with patch.object(restore_script, "workbuddy_processes", return_value=[]), \
                patch.object(restore_script, "_apply_snapshot", side_effect=apply_then_fail):
            with self.assertRaises(restore_script.RestoreError) as caught:
                restore_script.restore(name, self.root, self.tasks.state, yes=True)
        error = caught.exception
        self.assertTrue(error.rolled_back)
        self.assertIsNone(error.rollback_error)
        self.assertEqual(calls, [name, error.safety_backup])
        self.assertEqual(self.count(self.tasks.db_path), 1)
        with closing(sqlite3.connect(self.tasks.db_path.as_uri() + "?mode=ro", uri=True)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(automations)")}
        self.assertNotIn("reasoning_effort", columns)

    def test_restore_still_refuses_incompatible_source_snapshot(self):
        self.tasks.create("已恢复", "OK", self.when)
        self.db.execute("ALTER TABLE automations DROP COLUMN reasoning_effort")
        bad = self.tasks.state / "backups" / "before-9999999999998-badincompat.db"
        with closing(sqlite3.connect(self.tasks.db_path)) as src, closing(sqlite3.connect(bad)) as dst:
            src.backup(dst)
        with patch.object(restore_script, "workbuddy_processes", return_value=[]):
            with self.assertRaises(restore_script.RestoreError) as caught:
                restore_script.restore(bad.name, self.root, self.tasks.state, yes=True)
        self.assertEqual(caught.exception.phase, "validate")
        self.assertEqual(self.count(self.tasks.db_path), 1)


if __name__ == "__main__":
    unittest.main()
