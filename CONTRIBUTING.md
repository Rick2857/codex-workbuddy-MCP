# Contributing to WorkBuddy MCP

Thanks for taking the time to help. This project is a small, security-sensitive adapter
between an MCP client and a local, personal WorkBuddy database, so the rules below are
stricter than a typical library.

## Before you start

- Open an issue first for anything beyond a small fix or typo, so the design can be
  agreed on before code is written.
- Never include a real `workbuddy.db`, model catalog, `live-check.json`, task ID,
  prompt text or run output in an issue, pull request or commit. Everything under
  `%USERPROFILE%\.workbuddy-ai` is private.
- Security problems must not be reported in public issues. Follow
  [SECURITY.md](SECURITY.md).

## Development setup

Requires Windows 10 or newer, Python 3.10+ and [uv](https://docs.astral.sh/uv/).
WorkBuddy AI 5.12.5 must be installed and signed in only for the optional manual
checks; the default test suite does not need it.

```powershell
uv sync --locked --python 3.10
uv pip check
uv run --locked python -X utf8 -m unittest -v
uv run --locked ruff check .
uv run --locked mypy
uv build
```

`ruff` and `mypy` come from the locked `dev` dependency group, so the versions match
between a local checkout and CI.

The test suite builds disposable profiles in the system temp directory and never
touches the live database. Keep it that way: a test that needs a real installation
belongs in `scripts/` and must be documented as optional.

To exercise the real schema, point `WB_TEST_SCHEMA_DB` at a **completed static
backup** (never the running database) and rerun the same suite. Remove the variable
afterwards.

## Style

- Python 3.10, standard library first, no new runtime dependency without discussion.
- `ruff` with the configuration in `pyproject.toml` (`E4/E7/E9/F`, 120 columns) and
  `mypy` with the settings in `pyproject.toml` must both pass.
- The `mcp` SDK stays on 1.x: 2.x renames `FastMCP` to `MCPServer` and requires
  Python 3.11, while this project supports 3.10. Treat that migration as a separate,
  deliberate change rather than a dependency bump.
- Keep the module boundaries: `server.py` defines tools, `tasks.py` owns database
  access and transactions, `models.py` owns the catalog, `errors.py` owns codes.
- User-facing errors raise `BridgeError(code, message)` from `workbuddy_mcp/errors.py`
  so callers keep a stable code. Do not raise bare `ValueError` for new rejections.
- Commit messages are English, imperative mood, one concern per commit. Describe the
  behaviour that changed, not the file list.

## Changing schema assumptions

The bridge refuses to operate when the WorkBuddy version or the task-table DDL does
not match the hashes in `tasks.py`. That is deliberate; do not loosen it to make a
local test pass.

1. Capture a static copy of the database from the new version.
2. Run `python scripts/schema_diff.py <copy> --baseline <old-copy>` and review the DDL
   diff.
3. Update `VERSION` and `SCHEMA` only together with a test that keeps failing closed
   on a mismatched table or an unexpected trigger.
4. Note the version change in `CHANGELOG.md` and in the README compatibility section.

## Pull requests

- Keep the description focused: what changed, why, and how you verified it.
- Add or extend tests for behaviour changes; the CI job runs the suite on
  `windows-latest`.
- Confirm that no test or fixture writes outside the temporary directory, and that
  no personal data is included.
- By contributing you agree that your contribution is licensed under the
  [MITNC-1.0 license](LICENSE) used by this repository.

## Code of conduct

Participation is covered by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Releasing

1. Move the entries out of `[Unreleased]` in `CHANGELOG.md` and update `version` in
   `pyproject.toml`.
2. Run `uv lock` if any dependency changed, then the full local check list above.
3. Commit, tag `vX.Y.Z` and publish a GitHub Release.
4. The `publish` workflow builds the sdist and wheel and uploads them to PyPI through
   trusted publishing; no token is stored in the repository.

Configure the PyPI trusted publisher before the first release: owner `Rick2857`,
repository `workbuddy-mcp`, workflow `publish.yml`, environment `pypi`. If that is
missing, the publish job fails without uploading anything.
