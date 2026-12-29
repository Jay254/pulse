# #25 Give arXiv a longer timeout and retry once

Agent: cursor
Date: 2026-12-29

- Did: arXiv requests now use a 60 second timeout and retry once after `httpx.TimeoutException`. A second timeout still raises.
- Files: `src/pulse/collectors/arxiv.py`, `tests/collectors/test_arxiv.py`
- Tests: retry after one read timeout, raise after two timeouts, and the request timeout of 60 seconds. `uv run pytest`, `ruff check`, and `ruff format --check` pass.
- Why: review on #31. Today's digest saw "The read operation timed out", and this PR raises `max_results` to 200.
- Next: none for this review comment.
