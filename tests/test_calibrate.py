import json
import random

import httpx

from pulse.calibrate import Bot, feed_of, pick_next, run_session
from pulse.models import Item
from pulse.store import Store


def make(n, source="hn", title=None, host="example.com"):
    return Item(source=source, url=f"https://{host}/{n}", title=title or f"Item {n}")


def test_spread_never_repeats_feed_and_balances():
    pool = [make(i, "hn") for i in range(4)] + [make(i + 10, "arxiv") for i in range(4)]
    pool += [make(i + 20, "rss", host="blog.org") for i in range(4)]
    shown: list[Item] = []
    for _ in range(9):
        item = pick_next(pool, shown)
        assert item not in shown
        if shown:
            assert feed_of(item) != feed_of(shown[-1])
        shown.append(item)
    feeds = [feed_of(i) for i in shown]
    assert {feeds.count(f) for f in set(feeds)} == {3}


def test_spread_splits_rss_by_site_and_repeats_only_when_forced():
    pool = [
        make(1, "rss", host="a.org"),
        make(2, "rss", host="b.org"),
        make(3, "rss", host="a.org"),
    ]
    first = pick_next(pool, [])
    second = pick_next(pool, [first])
    assert feed_of(first) != feed_of(second)
    only = [make(1), make(2)]
    assert pick_next(only, [only[0]]) == only[1]


def test_spread_prefers_new_title_words():
    shown = [make(1, "hn", "Transformer scaling laws")]
    pool = [
        make(2, "arxiv", "Transformer scaling laws revisited"),
        make(3, "arxiv", "Protein folding benchmark"),
    ]
    assert pick_next(pool, shown).title == "Protein folding benchmark"


def test_returns_none_when_everything_shown():
    pool = [make(1)]
    assert pick_next(pool, pool) is None


def test_uncertainty_picks_closest_to_half():
    pool = [make(1), make(2), make(3)]
    probs = {pool[0].key: 0.95, pool[1].key: 0.52, pool[2].key: 0.1}
    picked = pick_next(pool, [], model=lambda i: probs[i.key], rng=random.Random(1), random_share=0)
    assert picked == pool[1]


def test_uncertainty_mixes_in_random_picks():
    pool = [make(i) for i in range(20)]
    model = lambda i: 0.5 if i.key.endswith("/0") else 0.99  # noqa: E731
    picks = {
        pick_next(pool, [], model=model, rng=random.Random(s), random_share=0.5).key
        for s in range(30)
    }
    assert len(picks) > 1


class FakeTelegram:
    """Mock Telegram: each sent message is answered by the next scripted button press."""

    def __init__(self, presses, queued=(), stale=()):
        self.presses = list(presses)
        self.stale = list(stale)  # callback data injected before the first real press
        self.sent = []
        self.updates = list(queued)
        self.uid = max((u["update_id"] for u in queued), default=0)

    def _add(self, data, chat=42):
        self.uid += 1
        self.updates.append(
            {
                "update_id": self.uid,
                "callback_query": {
                    "id": str(self.uid),
                    "data": data,
                    "message": {"chat": {"id": chat}},
                },
            }
        )

    def handler(self, request):
        method = request.url.path.rsplit("/", 1)[1]
        payload = json.loads(request.content)
        if method == "sendMessage":
            self.sent.append(payload)
            while self.stale:
                self._add(self.stale.pop(0))
            if self.presses:
                action = self.presses.pop(0)
                buttons = payload["reply_markup"]["inline_keyboard"][0]
                data = next(
                    b["callback_data"] for b in buttons if b["callback_data"].startswith(action)
                )
                self._add(data)
            return httpx.Response(200, json={"ok": True, "result": {}})
        if method == "getUpdates":
            if payload["offset"] == -1:
                out = self.updates[-1:]
            else:
                out = [u for u in self.updates if u["update_id"] >= payload["offset"]]
            return httpx.Response(200, json={"ok": True, "result": out})
        return httpx.Response(200, json={"ok": True, "result": True})


def session(tmp_path, presses, items, **kw):
    fake = FakeTelegram(presses)
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    out = []
    with Store(tmp_path / "p.db") as store:
        store.upsert(items)
        count = run_session(store, Bot("T", "42", client), 30, out=out.append, **kw)
        fb = store._db.execute("SELECT item_key, rating, context FROM feedback").fetchall()
        rows = [tuple(r) for r in fb]
    return count, rows, fake, out


def test_loop_saves_ratings_and_skips(tmp_path):
    items = [make(1, "hn"), make(2, "arxiv"), make(3, "rss", host="b.org")]
    count, rows, fake, out = session(tmp_path, ["like", "skip", "dislike"], items)
    assert count == 2
    assert [r[1] for r in rows] == [1, -1]
    assert {r[2] for r in rows} == {"calibrate"}
    assert len(fake.sent) == 3  # next item sent right after each press
    assert "inline_keyboard" in fake.sent[0]["reply_markup"]
    assert out[-1] == "Saved 2 ratings."
    assert "Rated 2" in out


def test_loop_stops_at_time_limit(tmp_path):
    ticks = iter(range(0, 10_000, 600))
    fake = FakeTelegram([])
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    with Store(tmp_path / "p.db") as store:
        store.upsert([make(i) for i in range(5)])
        count = run_session(store, Bot("T", "42", client), 30, clock=lambda: next(ticks), out=print)
    assert count == 0
    assert len(fake.sent) <= 4


def test_loop_ignores_foreign_presses(tmp_path):
    fake = FakeTelegram(["like"])
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    with Store(tmp_path / "p.db") as store:
        store.upsert([make(1)])
        fake._add("like:abcd:1", chat=7)
        fake.updates.insert(0, fake.updates.pop())  # arrives before the session starts
        fake.presses = ["like"]
        count = run_session(store, Bot("T", "42", client), 30, out=lambda _: None)
        assert count == 1
        assert store.feedback_count("calibrate") == 1


def test_loop_ignores_callbacks_from_an_earlier_session(tmp_path):
    # Queued before the session starts: skipped by the initial offset -1 poll.
    queued = [
        {
            "update_id": 5,
            "callback_query": {
                "id": "q",
                "data": "like:oldsid:1",
                "message": {"chat": {"id": 42}},
            },
        }
    ]
    # Arrives during the session with the right ticket but another session id.
    fake = FakeTelegram(["skip"], queued=queued, stale=["like:oldsid:1"])
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    with Store(tmp_path / "p.db") as store:
        store.upsert([make(1)])
        count = run_session(store, Bot("T", "42", client), 30, out=lambda _: None)
        assert count == 0
        assert store.feedback_count("calibrate") == 0


def test_rated_items_leave_the_pool(tmp_path):
    with Store(tmp_path / "p.db") as store:
        store.upsert([make(1), make(2)])
        store.add_feedback(make(1).key, 1, "calibrate")
        assert [i.key for i in store.unrated()] == [make(2).key]
