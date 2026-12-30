# #23 Keep local ratings when a push is rejected

Agent: claude
Date: 2026-12-30

- Did: when `data` moved since the pull, `push` fetches and decrypts the new data into a temp folder and copies local feedback rows it lacks (match on item_key, rating, created_at; rows whose item is missing are skipped). It then replaces `state` with the result and pushes with a lease on the new commit.
- Did: `pull` copies an existing `pulse.db` to `pulse.db.bak` before overwriting it. `push` also backs up the local db before replacing it. The `.bak` file is never packed.
- Files: `src/pulse/sync.py`, `tests/test_sync.py`
- Tests: merge after a digest run moved data, no duplicate rows on a repeat, and the pull backup. `uv run pytest`, `ruff check`, and `ruff format` pass.
- Next: the digest workflow fix is tracked in #34.
