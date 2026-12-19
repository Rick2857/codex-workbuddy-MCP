"""Compare a WorkBuddy backup's task-table DDL with the hashes this bridge accepts.

Usage: python scripts/schema_diff.py <static-copy.db> [--baseline <older-copy.db>]

Read-only: the copy is opened with immutable=1 and never written. The live database
under %USERPROFILE%\\.workbuddy-ai is refused, because a static copy is the only safe
input. Exit code 1 means at least one accepted hash no longer matches, so the bridge
correctly refuses to operate until tasks.py is updated and reviewed.
"""
import argparse
import difflib
import hashlib
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import _path  # noqa: F401  (adds the repository root to sys.path)
from workbuddy_mcp.tasks import HOME, SCHEMA, VERSION


def read_schema(path):
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""SELECT type,name,sql FROM sqlite_master
                             WHERE type IN ('table','trigger') ORDER BY type,name""").fetchall()
    return {name: dict(type=kind, sql=sql) for kind, name, sql in rows}


def print_table(table, expected, current, baseline):
    entry = current.get(table)
    actual = hashlib.sha256(entry["sql"].encode()).hexdigest() if entry and entry["sql"] else None
    state = "match" if actual == expected else "DIFF "
    print(f"{state} {table}")
    print(f"      expected {expected}")
    print(f"      actual   {actual}")
    if baseline is None:
        return actual == expected
    old = (baseline.get(table) or {}).get("sql") or ""
    new = entry["sql"] if entry else ""
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                     fromfile=f"baseline/{table}", tofile=f"current/{table}", lineterm=""))
    print("\n".join("      " + line for line in diff) if diff else "      (no DDL change)")
    return actual == expected


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("database", type=Path, help="static copy of workbuddy.db")
    parser.add_argument("--baseline", type=Path, help="older copy; prints a DDL diff against it")
    options = parser.parse_args()
    if options.database.resolve() == (HOME / "workbuddy.db").resolve():
        raise SystemExit("拒绝读取运行中的数据库，请先复制一份静态备份再比较")
    if not options.database.is_file():
        raise SystemExit(f"找不到数据库文件 {options.database}")
    current = read_schema(options.database)
    baseline = read_schema(options.baseline) if options.baseline else None
    matched = True
    for table, expected in SCHEMA.items():
        matched = print_table(table, expected, current, baseline) and matched
    extra = sorted(set(current) - set(SCHEMA))
    triggers = sorted(name for name, entry in current.items() if entry["type"] == "trigger")
    if extra:
        print(f"extra {len(extra)} unverified object(s): {', '.join(extra)}")
    if triggers:
        print(f"note  bridge refuses writes while triggers exist: {', '.join(triggers)}")
    print(f"version expected {VERSION}; review any DIFF before editing SCHEMA in tasks.py")
    return 0 if matched else 1


if __name__ == "__main__":
    sys.exit(main())
