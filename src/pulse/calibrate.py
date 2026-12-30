"""Calibration session: rate items over Telegram to teach Pulse the owner's taste quickly."""

from __future__ import annotations

import logging
import random
import re
import secrets
import time
from collections.abc import Callable, Sequence
from urllib.parse import urlsplit

import httpx

from pulse.models import Item
from pulse.store import Store
from pulse.telegram import format_message

log = logging.getLogger(__name__)

CONTEXT = "calibrate"
API = "https://api.telegram.org/bot{token}/{method}"
POLL_TIMEOUT = 25
# Share of picks that are random once a model exists, so it keeps seeing unfamiliar items.
RANDOM_SHARE = 0.2
_RATINGS = {"like": 1, "dislike": -1}
_STOPWORDS = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "with", "is", "how", "from"}

# Returns the probability that the owner likes the item.
Model = Callable[[Item], float]


def feed_of(item: Item) -> str:
    """The feed an item came from: its source, or the site host for RSS items."""
    if item.source == "rss":
        return f"rss:{urlsplit(item.url).netloc.lower()}"
    return item.source


def _words(item: Item) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", item.title.lower()) if w not in _STOPWORDS}


def pick_next(
    pool: Sequence[Item],
    shown: Sequence[Item],
    model: Model | None = None,
    rng: random.Random | None = None,
    random_share: float = RANDOM_SHARE,
) -> Item | None:
    """Choose the next item to show from `pool`, which must not contain rated items.

    Items already in `shown` are never picked again.
    Without a model: take the feed shown least so far, never the feed just shown unless
    it is the only one left, and among those prefer titles with the fewest words already
    shown. With a model: mostly the item whose probability is closest to 0.5, and with
    chance `random_share` a random item.
    """
    rng = rng or random.Random()
    done = {i.key for i in shown}
    left = [i for i in pool if i.key not in done]
    if not left:
        return None

    if model is not None:
        if rng.random() < random_share:
            return rng.choice(left)
        return min(left, key=lambda i: (abs(model(i) - 0.5), i.key))

    last = feed_of(shown[-1]) if shown else None
    counts: dict[str, int] = {}
    for i in shown:
        counts[feed_of(i)] = counts.get(feed_of(i), 0) + 1
    feeds = {feed_of(i) for i in left}
    if len(feeds) > 1:
        feeds.discard(last)
    feed = min(feeds, key=lambda f: (counts.get(f, 0), f))
    seen_words: dict[str, int] = {}
    for i in shown:
        for w in _words(i):
            seen_words[w] = seen_words.get(w, 0) + 1
    candidates = [i for i in left if feed_of(i) == feed]
    return min(candidates, key=lambda i: (sum(seen_words.get(w, 0) for w in _words(i)), i.key))


class Bot:
    """The few Telegram Bot API calls the session needs."""

    def __init__(self, token: str, chat_id: str, client: httpx.Client) -> None:
        self._token = token
        self._chat_id = str(chat_id)
        self._client = client

    def _call(self, method: str, payload: dict) -> object:
        # Errors are re-raised without the URL, which contains the bot token.
        try:
            response = self._client.post(
                API.format(token=self._token, method=method),
                json=payload,
                timeout=POLL_TIMEOUT + 10,
            )
            response.raise_for_status()
            return response.json().get("result")
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"telegram {method} failed: HTTP {exc.response.status_code}"
            ) from None
        except httpx.HTTPError as exc:
            raise RuntimeError(f"telegram {method} failed: {type(exc).__name__}") from None

    def send_item(self, item: Item, session: str, ticket: int) -> None:
        buttons = [
            [
                {"text": "Like", "callback_data": f"like:{session}:{ticket}"},
                {"text": "Dislike", "callback_data": f"dislike:{session}:{ticket}"},
                {"text": "Skip", "callback_data": f"skip:{session}:{ticket}"},
            ]
        ]
        self._call(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "text": format_message(item),
                "disable_web_page_preview": True,
                "reply_markup": {"inline_keyboard": buttons},
            },
        )

    def send_text(self, text: str) -> None:
        self._call("sendMessage", {"chat_id": self._chat_id, "text": text})

    def poll(self, offset: int, timeout: int) -> list[dict]:
        result = self._call("getUpdates", {"offset": offset, "timeout": timeout})
        return result if isinstance(result, list) else []

    def answer(self, callback_id: str) -> None:
        try:
            self._call("answerCallbackQuery", {"callback_query_id": callback_id})
        except RuntimeError as exc:
            log.warning("%s", exc)

    def is_owner(self, callback: dict) -> bool:
        chat = (callback.get("message") or {}).get("chat") or {}
        return str(chat.get("id")) == self._chat_id


def run_session(
    store: Store,
    bot: Bot,
    minutes: float,
    model: Model | None = None,
    rng: random.Random | None = None,
    clock: Callable[[], float] = time.monotonic,
    out: Callable[[str], object] = print,
) -> int:
    """Send one item at a time and save each like or dislike; return the number saved.

    A skip saves nothing but the item is not shown again this session. The session ends
    at the time limit, when no unrated items remain, or on Ctrl+C.
    """
    deadline = clock() + minutes * 60
    pool = store.unrated()
    shown: list[Item] = []
    rated = 0
    session = secrets.token_hex(4)  # buttons from earlier sessions carry another id
    # Skip updates queued before the session started: offset -1 returns only the newest one.
    queued = bot.poll(-1, 0)
    offset = max((u.get("update_id", 0) for u in queued), default=-1) + 1
    ticket = 0
    current: Item | None = None
    try:
        while clock() < deadline:
            if current is None:
                current = pick_next(pool, shown, model, rng)
                if current is None:
                    out("No unrated items left.")
                    break
                ticket += 1
                bot.send_item(current, session, ticket)
                shown.append(current)
            wait = max(1, min(POLL_TIMEOUT, int(deadline - clock())))
            for update in bot.poll(offset, wait):
                offset = max(offset, update.get("update_id", 0) + 1)
                callback = update.get("callback_query")
                if not callback or not bot.is_owner(callback):
                    continue
                bot.answer(callback.get("id", ""))
                action, _, rest = str(callback.get("data", "")).partition(":")
                sid, _, number = rest.partition(":")
                if sid != session or number != str(ticket) or action not in (*_RATINGS, "skip"):
                    continue  # a button from an earlier item or session
                if action in _RATINGS:
                    store.add_feedback(current.key, _RATINGS[action], CONTEXT)
                    rated += 1
                    out(f"Rated {rated}")
                current = None
                break
    except KeyboardInterrupt:
        out("Interrupted.")
    out(f"Saved {rated} ratings.")
    return rated
