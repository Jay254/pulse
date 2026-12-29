import json
import logging
from datetime import UTC, date, datetime

import httpx

from pulse.digest import run_digest
from pulse.models import Item
from pulse.store import Store
from pulse.telegram import MAX_LENGTH, format_message, send_items


def make(title="A <b>title</b>", text="some *text* _here_", url="https://example.com/a"):
    return Item(
        source="hn",
        sources=("hn", "rss"),
        url=url,
        title=title,
        text=text,
        published_at=datetime(2026, 11, 20, tzinfo=UTC),
    )


def client_with(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_message_text_and_no_markup():
    msg = format_message(make())
    assert msg == "A <b>title</b>\nhttps://example.com/a\nhn, rss: some *text* _here_"


def test_message_collapses_whitespace_and_stays_under_limit():
    msg = format_message(make(title="x\n" * 5000, text="y " * 5000))
    assert len(msg) <= MAX_LENGTH
    assert "\n\n" not in msg
    assert "https://example.com/a" in msg


def test_send_posts_one_message_per_item_without_parse_mode():
    calls = []

    def handler(request):
        calls.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    items = [make(url="https://example.com/1"), make(url="https://example.com/2")]
    sent = send_items(items, client_with(handler), token="T", chat_id="42", delay=0)
    assert sent == 2
    assert calls[0][0] == "https://api.telegram.org/botT/sendMessage"
    assert calls[0][1]["chat_id"] == "42"
    assert "parse_mode" not in calls[0][1]
    assert "https://example.com/2" in calls[1][1]["text"]


def test_skips_when_not_configured(monkeypatch, caplog):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")

    def handler(request):
        raise AssertionError("must not send")

    with caplog.at_level(logging.INFO):
        assert send_items([make()], client_with(handler)) == 0
    assert "not configured" in caplog.text


def test_reads_environment(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "ENV")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "7")
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    assert send_items([make()], client_with(handler), delay=0) == 1
    assert urls == ["https://api.telegram.org/botENV/sendMessage"]


def test_failed_send_is_logged_without_token_and_does_not_stop(caplog):
    count = {"n": 0}

    def handler(request):
        count["n"] += 1
        if count["n"] == 1:
            return httpx.Response(500)
        return httpx.Response(200, json={"ok": True})

    with caplog.at_level(logging.WARNING):
        sent = send_items(
            [make(), make()], client_with(handler), token="SECRET", chat_id="1", delay=0
        )
    assert sent == 1
    assert "HTTP 500" in caplog.text
    assert "SECRET" not in caplog.text


def test_messages_are_paced_one_per_second():
    sleeps = []

    def handler(request):
        return httpx.Response(200, json={"ok": True})

    items = [make(url=f"https://example.com/{n}") for n in range(3)]
    sent = send_items(items, client_with(handler), token="T", chat_id="1", sleep=sleeps.append)
    assert sent == 3
    assert sleeps == [1.0, 1.0]


def rate_limited(retry_after):
    return httpx.Response(
        429,
        json={"ok": False, "error_code": 429, "parameters": {"retry_after": retry_after}},
    )


def test_429_waits_retry_after_then_retries():
    sleeps = []
    count = {"n": 0}

    def handler(request):
        count["n"] += 1
        if count["n"] == 1:
            return rate_limited(7)
        return httpx.Response(200, json={"ok": True})

    sent = send_items([make()], client_with(handler), token="T", chat_id="1", sleep=sleeps.append)
    assert sent == 1
    assert count["n"] == 2
    assert sleeps == [7.0]


def test_429_gives_up_after_three_retries(caplog):
    sleeps = []
    count = {"n": 0}

    def handler(request):
        count["n"] += 1
        return rate_limited(2)

    with caplog.at_level(logging.WARNING):
        sent = send_items(
            [make()], client_with(handler), token="SECRET", chat_id="1", sleep=sleeps.append
        )
    assert sent == 0
    assert count["n"] == 4
    assert sleeps == [2.0, 2.0, 2.0]
    assert "HTTP 429" in caplog.text
    assert "SECRET" not in caplog.text


def test_429_without_retry_after_uses_default_wait():
    sleeps = []
    count = {"n": 0}

    def handler(request):
        count["n"] += 1
        if count["n"] == 1:
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"ok": True})

    sent = send_items([make()], client_with(handler), token="T", chat_id="1", sleep=sleeps.append)
    assert sent == 1
    assert sleeps == [1.0]


def test_network_error_is_logged(caplog):
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    with caplog.at_level(logging.WARNING):
        assert send_items([make()], client_with(handler), token="T", chat_id="1") == 0
    assert "ConnectError" in caplog.text


def test_digest_still_written_when_notify_fails(tmp_path):
    def boom(items):
        raise RuntimeError("down")

    with Store(tmp_path / "p.db") as store:
        path = run_digest(
            store,
            {"x": lambda: [make()]},
            tmp_path,
            day=date(2026, 11, 20),
            now=datetime(2026, 11, 20, 4, tzinfo=UTC),
            notify=boom,
        )
    assert path.exists()
    assert "https://example.com/a" in path.read_text()


def test_digest_passes_picked_items_to_notify(tmp_path):
    got = []
    with Store(tmp_path / "p.db") as store:
        run_digest(
            store,
            {"x": lambda: [make()]},
            tmp_path,
            day=date(2026, 11, 20),
            now=datetime(2026, 11, 20, 4, tzinfo=UTC),
            notify=got.extend,
        )
    assert [i.url for i in got] == ["https://example.com/a"]
