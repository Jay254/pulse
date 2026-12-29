import logging
from datetime import UTC, datetime

import httpx
import pytest

from pulse.collectors.hn import fetch_top

STORIES = {
    1: {
        "id": 1,
        "type": "story",
        "by": "alice",
        "time": 1700000000,
        "title": "A",
        "url": "https://example.com/a",
    },
    2: {
        "id": 2,
        "type": "story",
        "by": "bob",
        "time": 1700000100,
        "title": "Ask HN: Q",
        "text": "body",
    },
    3: {"id": 3, "type": "story", "dead": True, "title": "Dead"},
    4: {"id": 4, "deleted": True},
    5: {"id": 5, "type": "comment", "text": "hi"},
    6: {
        "id": 6,
        "type": "story",
        "title": "Best",
        "url": "https://example.com/best",
    },
    7: {
        "id": 7,
        "type": "story",
        "title": "New",
        "url": "https://example.com/new",
    },
}

LIST_NAMES = ("topstories.json", "beststories.json", "newstories.json")


def make_client(
    calls: list[str] | None = None,
    lists: dict[str, list[int]] | None = None,
    stories: dict[int, dict] | None = None,
) -> httpx.Client:
    lists = lists or {
        "topstories.json": list(STORIES),
        "beststories.json": [],
        "newstories.json": [],
    }
    stories = stories or STORIES

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if calls is not None:
            calls.append(path)
        name = path.rsplit("/", 1)[-1]
        if name in lists:
            return httpx.Response(200, json=lists[name])
        story_id = int(name.removesuffix(".json"))
        return httpx.Response(200, json=stories[story_id])

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_normal_story():
    [item] = fetch_top(limit=1, client=make_client())
    assert item.source == "hn"
    assert item.title == "A"
    assert item.url == "https://example.com/a"
    assert item.author == "alice"
    assert item.published_at == datetime.fromtimestamp(1700000000, UTC)


def test_story_without_url_uses_hn_link():
    items = fetch_top(limit=2, client=make_client())
    assert items[1].url == "https://news.ycombinator.com/item?id=2"
    assert items[1].text == "body"


def test_dead_deleted_and_non_story_skipped():
    items = fetch_top(client=make_client())
    assert [i.title for i in items] == ["A", "Ask HN: Q", "Best", "New"]


def test_limit_respected():
    calls: list[str] = []
    fetch_top(limit=2, client=make_client(calls))
    assert len(calls) == 5  # three lists + 2 items


def test_fills_limit_past_dead_and_deleted():
    extra = {
        6: {
            "id": 6,
            "type": "story",
            "title": "Extra",
            "url": "https://example.com/extra",
        }
    }
    # Dead, deleted, and a comment sit inside the first `limit` ids.
    ids = [3, 4, 5, 1, 2, 6]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(path)
        name = path.rsplit("/", 1)[-1]
        if name in LIST_NAMES:
            return httpx.Response(200, json=ids if name == "topstories.json" else [])
        story_id = int(name.removesuffix(".json"))
        return httpx.Response(200, json={**STORIES, **extra}[story_id])

    items = fetch_top(limit=2, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert [item.title for item in items] == ["A", "Ask HN: Q"]
    assert not any(path.endswith("/6.json") for path in calls)


def test_failed_story_is_skipped(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        name = path.rsplit("/", 1)[-1]
        if name in LIST_NAMES:
            return httpx.Response(200, json=[1, 99, 2] if name == "topstories.json" else [])
        story_id = int(name.removesuffix(".json"))
        if story_id == 99:
            return httpx.Response(500)
        return httpx.Response(200, json=STORIES[story_id])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.WARNING, logger="pulse.collectors.hn"):
        items = fetch_top(limit=2, client=client)
    assert [item.title for item in items] == ["A", "Ask HN: Q"]
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("99" in message for message in warned)


def test_timed_out_story_is_skipped(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        name = path.rsplit("/", 1)[-1]
        if name in LIST_NAMES:
            return httpx.Response(200, json=[1, 99, 2] if name == "topstories.json" else [])
        story_id = int(name.removesuffix(".json"))
        if story_id == 99:
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(200, json=STORIES[story_id])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.WARNING, logger="pulse.collectors.hn"):
        items = fetch_top(limit=2, client=client)
    assert [item.title for item in items] == ["A", "Ask HN: Q"]
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("99" in message for message in warned)


def test_reads_top_best_and_new_lists():
    calls: list[str] = []
    lists = {
        "topstories.json": [1],
        "beststories.json": [6],
        "newstories.json": [7],
    }
    items = fetch_top(client=make_client(calls, lists=lists))
    assert [item.title for item in items] == ["A", "Best", "New"]
    assert any(path.endswith("topstories.json") for path in calls)
    assert any(path.endswith("beststories.json") for path in calls)
    assert any(path.endswith("newstories.json") for path in calls)


def test_deduplicates_ids_across_lists():
    calls: list[str] = []
    lists = {
        "topstories.json": [1, 2],
        "beststories.json": [2, 6],
        "newstories.json": [1, 7],
    }
    items = fetch_top(client=make_client(calls, lists=lists))
    assert [item.title for item in items] == ["A", "Ask HN: Q", "New", "Best"]
    assert sum(path.endswith("/1.json") for path in calls) == 1
    assert sum(path.endswith("/2.json") for path in calls) == 1


def test_round_robin_lets_each_list_contribute():
    extra = {
        n: {
            "id": n,
            "type": "story",
            "title": f"S{n}",
            "url": f"https://example.com/{n}",
        }
        for n in range(10, 20)
    }
    lists = {
        "topstories.json": [10, 11, 12, 13, 14, 15],
        "beststories.json": [16, 17],
        "newstories.json": [18, 19],
    }
    items = fetch_top(limit=6, client=make_client(lists=lists, stories=extra))
    assert [item.title for item in items] == ["S10", "S16", "S18", "S11", "S17", "S19"]


def test_failed_list_is_skipped(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        name = path.rsplit("/", 1)[-1]
        if name == "topstories.json":
            return httpx.Response(500)
        if name == "beststories.json":
            return httpx.Response(200, json=[6])
        if name == "newstories.json":
            return httpx.Response(200, json=[7])
        story_id = int(name.removesuffix(".json"))
        return httpx.Response(200, json=STORIES[story_id])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.WARNING, logger="pulse.collectors.hn"):
        items = fetch_top(client=client)
    assert [item.title for item in items] == ["Best", "New"]
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("topstories" in message for message in warned)


def test_story_list_failure_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        fetch_top(limit=2, client=client)
