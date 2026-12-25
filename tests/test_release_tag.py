"""The release-tag helper keeps a GitHub Release aligned with project.version."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ReleaseTagTests(unittest.TestCase):
    def run_tool(self, *args):
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "check_release_tag.py"), *map(str, args)]
        return subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)

    def version(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        assert match is not None
        return match.group(1)

    def test_matching_tag(self):
        version = self.version()
        for tag in (f"v{version}", version):
            with self.subTest(tag=tag):
                result = self.run_tool(tag)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("matches project.version", result.stdout)

    def test_mismatched_or_missing_tag(self):
        result = self.run_tool("v9.9.9")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("does not match", result.stderr)
        missing = self.run_tool()
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("missing release tag", missing.stdout + missing.stderr)


if __name__ == "__main__":
    unittest.main()
