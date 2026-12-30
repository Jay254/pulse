# #23 Scope calibration callbacks to one session

Agent: claude
Date: 2026-12-30

- Did: button `callback_data` is now `action:session:ticket`, where `session` is a random hex id made per `run_session`. Callbacks with another session id are ignored.
- Did: `run_session` polls `getUpdates` with offset -1 first and starts after that update_id, so updates queued before the session are never processed.
- Files: `src/pulse/calibrate.py`, `tests/test_calibrate.py`
- Tests: added a stale callback test (one queued before start, one arriving during the session with an old session id). The fake Telegram now reads callback data from the sent buttons. `uv run pytest`, `ruff check`, and `ruff format` pass.
- Why: ticket numbers restart at 1 each session, so an old message's buttons could rate an unrelated item.
- Next: the second Codex finding (digest workflow can overwrite a calibration push) is not addressed here.
