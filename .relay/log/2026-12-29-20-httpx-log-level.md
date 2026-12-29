# #20 Keep the Telegram bot token out of logs

Agent: claude
Date: 2026-12-29

- Did: `cli.main` sets the `httpx` logger to WARNING so request URLs are not logged.
- Files: `src/pulse/cli.py`, `tests/test_cli.py`
- Tests: `test_digest_silences_httpx_request_logs` added.
- Why: the Telegram API URL contains the bot token, and httpx logs URLs at INFO.
- Next: none
