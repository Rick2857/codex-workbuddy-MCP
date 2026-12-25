"""Fail a GitHub Release when its tag does not match project.version in pyproject.toml.

Usage: python scripts/check_release_tag.py v0.1.0
"""
import argparse
import re
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", nargs="?", help="release tag, e.g. v0.1.0")
    options = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise SystemExit("cannot find project.version in pyproject.toml")
    version = match.group(1)
    tag = (options.tag or "").strip()
    if not tag:
        raise SystemExit("missing release tag")
    normalized = tag[1:] if tag.startswith("v") else tag
    if normalized != version:
        print(f"release tag {tag!r} does not match project.version {version!r}", file=sys.stderr)
        return 1
    print(f"release tag {tag} matches project.version {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
