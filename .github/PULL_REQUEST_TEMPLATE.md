## What changed

<!-- One or two sentences. Link the issue if there is one. -->

## Why

<!-- The behaviour that motivated the change. -->

## Verification

<!-- Commands you ran, tests you added, and anything you checked by hand. -->

- [ ] `uv run --locked python -X utf8 -m unittest -v` passes
- [ ] `uv run --locked ruff check .` passes
- [ ] `uv run --locked mypy` passes
- [ ] `uv build` succeeds
- [ ] Tests never touch a live WorkBuddy database
- [ ] No personal data, task IDs, prompts, credentials or real `workbuddy.db` in this PR
- [ ] New rejections raise a `BridgeError` code instead of a bare `ValueError`

## Notes for the reviewer

<!-- Schema assumptions, compatibility, trade-offs, follow-up work. -->
