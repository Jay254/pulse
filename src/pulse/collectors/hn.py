"""Hacker News collector using the official Firebase API."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from pulse.models import Item

BASE_URL = "https://hacker-news.firebaseio.com/v0"
ITEM_URL = "https://news.ycombinator.com/item?id={id}"
STORY_LISTS = ("topstories", "beststories", "newstories")
DEFAULT_LIMIT = 60

logger = logging.getLogger(__name__)


def fetch_top(limit: int = DEFAULT_LIMIT, client: httpx.Client | None = None) -> list[Item]:
    """Return up to `limit` live HN stories from the top, best, and new lists.

    Story ids are interleaved round-robin (top, best, new, top, ...) and
    deduplicated. Walks the merged list until that many live stories are
    collected. A story that fails to load is logged and skipped. A list that
    fails to load is logged and skipped. If every list fails, the last error
    is raised.
    """
    if client is None:
        with httpx.Client(timeout=10) as own_client:
            return _fetch_top(limit, own_client)
    return _fetch_top(limit, client)


def _interleave(lists: list[list[int]]) -> list[int]:
    """Take one unseen id from each list in turn until every list is exhausted."""
    ids: list[int] = []
    seen: set[int] = set()
    indexes = [0] * len(lists)
    while True:
        progressed = False
        for i, story_ids in enumerate(lists):
            while indexes[i] < len(story_ids) and story_ids[indexes[i]] in seen:
                indexes[i] += 1
            if indexes[i] < len(story_ids):
                story_id = story_ids[indexes[i]]
                indexes[i] += 1
                seen.add(story_id)
                ids.append(story_id)
                progressed = True
        if not progressed:
            return ids


def _story_ids(client: httpx.Client) -> list[int]:
    lists: list[list[int]] = []
    last_error: Exception | None = None
    for name in STORY_LISTS:
        try:
            resp = client.get(f"{BASE_URL}/{name}.json")
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Skipping HN %s: %s", name, exc)
            last_error = exc
            continue
        lists.append(list(resp.json() or []))
    if not lists:
        if last_error is not None:
            raise last_error
        raise httpx.HTTPError("HN story lists returned no ids")
    return _interleave(lists)


def _fetch_top(limit: int, client: httpx.Client) -> list[Item]:
    items: list[Item] = []
    for story_id in _story_ids(client):
        if len(items) >= limit:
            break
        try:
            story_resp = client.get(f"{BASE_URL}/item/{story_id}.json")
            story_resp.raise_for_status()
        except (httpx.HTTPStatusError, httpx.TimeoutException) as exc:
            logger.warning("Skipping HN story %s: %s", story_id, exc)
            continue
        item = _to_item(story_resp.json())
        if item is not None:
            items.append(item)
    return items


def _to_item(data: dict | None) -> Item | None:
    if not data or data.get("deleted") or data.get("dead") or data.get("type") != "story":
        return None
    return Item(
        source="hn",
        url=data.get("url") or ITEM_URL.format(id=data["id"]),
        title=data.get("title", ""),
        text=data.get("text", ""),
        author=data.get("by"),
        published_at=datetime.fromtimestamp(data["time"], UTC) if "time" in data else None,
    )
