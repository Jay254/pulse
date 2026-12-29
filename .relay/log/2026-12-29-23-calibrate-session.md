# #23 Add a 30 minute calibration session to learn the owner's taste fast

Agent: claude
Date: 2026-12-29

- Did: `pulse calibrate --minutes 30` collects a fresh batch, then long-polls Telegram and sends one unrated item at a time with Like, Dislike, and Skip buttons. Likes and dislikes go to `feedback` with context `calibrate`; skips save nothing. It prints a running count and stops at the time limit, when the pool is empty, or on Ctrl+C.
- Did: `pick_next` spreads picks by feed (source, or site host for RSS), never repeats the last feed unless it is the only one left, and prefers titles with fewer already shown words. With a model (`Item -> P(like)`) it picks the item closest to 0.5 and mixes in 20% random picks.
- Did: `pulse sync pull` and `pulse sync push` fetch, decrypt, encrypt, and force-push `state.tar.gz.enc` with the decision 0002 `openssl` parameters and `PULSE_DATA_KEY`. Push builds the commit with `git hash-object`, `mktree`, and `commit-tree`, so nothing decrypted or encrypted is written to the working tree. Pull records the `data` commit in `state/.data-sha`; push refuses if `data` moved, and uses `--force-with-lease` against that commit as a second guard.
- Files: `src/pulse/calibrate.py`, `src/pulse/sync.py`, `src/pulse/cli.py`, `src/pulse/store.py` (schema v2: `feedback` table, `unrated`, `add_feedback`, `feedback_count`), `tests/test_calibrate.py`, `tests/test_sync.py`
- Tests: selection (spread, no repeats, uncertainty with a fake model, random mix), the loop against a mocked Telegram API (ratings, skips, stale and foreign presses, time limit), and sync against a local bare git repo. `uv run pytest`, `ruff check`, and `ruff format --check` pass.
- Why: no `feedback` table or ranker was on `main`, so this adds a minimal v2 schema and ships spread mode only. The CLI passes `model=None`; wire in the ranker from #24 there. If #22 adds its own `feedback` migration, reconcile the two.
- Next: connect the ranker (#24) to `_calibrate` in `cli.py`. `pulse calibrate` does not run `sync`; the owner runs `pulse sync pull` before and `pulse sync push` after.
