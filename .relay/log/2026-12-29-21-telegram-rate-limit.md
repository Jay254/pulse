# #20 Pace Telegram messages and retry on 429

Agent: claude
Date: 2026-12-29

- Did: `send_items` waits 1 second between messages (Telegram's per-chat advice). On HTTP 429 it sleeps for `parameters.retry_after` from the response and retries, up to 3 times per message.
- Files: `src/pulse/telegram.py`, `tests/test_telegram.py`
- Tests: pacing, 429 retry, retry limit, and 429 without `retry_after` (waits 1 second).
- Why: bursts to one chat got 429, and rejected items are not resent because the digest already marks them sent.
- Next: none
