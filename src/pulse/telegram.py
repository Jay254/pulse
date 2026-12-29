"""Send digest items to Telegram through the Bot API (`sendMessage`)."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Sequence

import httpx

from pulse.models import Item

log = logging.getLogger(__name__)

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LENGTH = 4096
# Telegram advises at most one message per second in a single chat.
SEND_DELAY = 1.0
MAX_RETRIES = 3
# Used when a 429 response has no usable retry_after value.
_DEFAULT_RETRY_AFTER = 1.0
_TEXT_MAX = 300


def format_message(item: Item) -> str:
    """Plain text for one item: title, link, then sources and a one-line summary.

    No parse mode is set, so titles and text are never interpreted as markup. Telegram
    turns the bare URL into a link.
    """
    sources = ", ".join(item.sources or (item.source,))
    text = " ".join(item.text.split())
    if len(text) > _TEXT_MAX:
        text = text[: _TEXT_MAX - 3].rstrip() + "..."
    title = " ".join(item.title.split())
    detail = f"{sources}: {text}" if text else sources
    url = item.url.strip()
    # Cut the title and detail, never the URL, if the message would be too long.
    room = MAX_LENGTH - len(url) - 2
    head = f"{title}\n{url}\n{detail}"
    if len(head) <= MAX_LENGTH:
        return head
    return f"{title[: room // 2]}\n{url}\n{detail[: room - room // 2]}"[:MAX_LENGTH]


def _retry_after(response: httpx.Response) -> float:
    """Seconds Telegram asks us to wait, from `parameters.retry_after` in the body."""
    try:
        value = response.json()["parameters"]["retry_after"]
        return max(float(value), 0.0)
    except (ValueError, KeyError, TypeError):
        return _DEFAULT_RETRY_AFTER


def send_items(
    items: Sequence[Item],
    client: httpx.Client | None = None,
    *,
    token: str | None = None,
    chat_id: str | None = None,
    delay: float = SEND_DELAY,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Send one message per item; return how many were delivered.

    Waits `delay` seconds between messages. On HTTP 429 it waits the `retry_after`
    seconds Telegram returns and retries, up to `MAX_RETRIES` times per message.
    Skips when `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHAT_ID` is unset. A failed send is
    logged and the remaining items are still sent.
    """
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        log.info("telegram not configured, skipping send")
        return 0
    if not items:
        return 0

    owns_client = client is None
    client = client or httpx.Client(timeout=15.0)
    sent = 0
    try:
        for n, item in enumerate(items):
            if n:
                sleep(delay)
            payload = {
                "chat_id": chat_id,
                "text": format_message(item),
                "disable_web_page_preview": True,
            }
            try:
                response = client.post(API_URL.format(token=token), json=payload)
                for _ in range(MAX_RETRIES):
                    if response.status_code != 429:
                        break
                    wait = _retry_after(response)
                    log.warning("telegram rate limited, retrying in %.1fs", wait)
                    sleep(wait)
                    response = client.post(API_URL.format(token=token), json=payload)
                response.raise_for_status()
                sent += 1
            except httpx.HTTPStatusError as exc:
                # Do not log the exception text: it contains the URL with the bot token.
                log.warning("telegram send failed: HTTP %s", exc.response.status_code)
            except httpx.HTTPError as exc:
                log.warning("telegram send failed: %s", type(exc).__name__)
    finally:
        if owns_client:
            client.close()
    return sent
