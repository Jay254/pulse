# #23 Never skip a rating when merging feedback

Agent: claude
Date: 2026-12-30

- Did: `_merge_feedback` copies the rated item from the local `items` table into the fetched database (`INSERT OR IGNORE`, all columns) before inserting the feedback row. If the item is in neither database it raises `SyncError` before `state` is replaced, so nothing changes.
- Files: `src/pulse/sync.py`, `tests/test_sync.py`
- Tests: the merge test now rates a locally collected item and checks it survives a push that finds newer data. A new test covers the item in neither database. `uv run pytest`, `ruff check`, and `ruff format` pass.
