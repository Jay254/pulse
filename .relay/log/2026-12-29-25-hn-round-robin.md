# #25 Interleave HN top, best, and new lists

Agent: cursor
Date: 2026-12-29

- Did: `_story_ids` now takes one unseen id from `topstories`, `beststories`, and `newstories` in turn, so a long top list cannot fill the whole limit by itself.
- Files: `src/pulse/collectors/hn.py`, `tests/collectors/test_hn.py`
- Tests: added a round-robin case where top has more ids than the limit and best and new still contribute. Updated the cross-list dedupe order. `uv run pytest`, `ruff check`, and `ruff format --check` pass.
- Why: review on #31. Concatenating the lists meant the default limit of 60 came entirely from `topstories`, which has about 500 ids.
- Next: none for this review comment.
