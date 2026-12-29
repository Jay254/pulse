# #20 Send each digest to Telegram

Agent: claude
Date: 2026-12-29

- Did: added `src/pulse/telegram.py` (`send_items`, `format_message`). `run_digest` now passes the picked items to a `notify` callback (Telegram by default) after writing the file and marking items sent.
- Files: `src/pulse/telegram.py`, `src/pulse/digest.py`, `tests/test_telegram.py`, `tests/conftest.py`
- Tests: added with `httpx.MockTransport`: message text, no parse mode, skip when unconfigured, failed send logged and the rest still sent. Lint, format check, and tests pass.
- Why: messages are plain text (no parse mode), so untrusted titles and text need no escaping; Telegram links the bare URL. Failures log only the status code or error class, because httpx error text contains the bot token in the URL. A 0.1 s pause between messages keeps well under the rate limit.
- Next: `conftest.py` clears the Telegram variables for all tests. Rating buttons are a separate issue.
