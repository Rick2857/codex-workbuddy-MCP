"""Restoring a snapshot is validated and snapshots the live database before overwriting it."""
import importlib.util
import io
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
