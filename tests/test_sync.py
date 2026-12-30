import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime

import pytest

from pulse import sync
from pulse.models import Item
from pulse.store import Store

pytestmark = pytest.mark.skipif(not shutil.which("openssl"), reason="openssl not installed")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A working repo whose origin is a local bare repo; no network."""
    bare = tmp_path / "origin.git"
    git("init", "--bare", str(bare), cwd=tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    git("init", cwd=work)
    git("remote", "add", "origin", str(bare), cwd=work)
    monkeypatch.chdir(work)
    monkeypatch.setenv("PULSE_DATA_KEY", "secret")
    return work, bare


def test_push_then_pull_round_trip_is_encrypted(repo):
    work, bare = repo
    state = work / "state"
    assert sync.pull(state) == "none"
    (state / "pulse.db").write_text("db v1")
    sync.push(state)

    blob = subprocess.run(
        ["git", f"--git-dir={bare}", "show", f"refs/heads/data:{sync.ENC_NAME}"],
        cwd=bare,
        capture_output=True,
        check=True,
    ).stdout
    assert b"db v1" not in blob
    assert git(
        f"--git-dir={bare}", "ls-tree", "--name-only", "refs/heads/data", cwd=bare
    ).stdout.split() == [sync.ENC_NAME]

    other = work / "other"
    sync.pull(other)
    assert (other / "pulse.db").read_text() == "db v1"


def make_db(path, items, feedback=()):
    with Store(path) as store:
        store.upsert([Item(url=u, title=u, text="", source="hn") for u in items])
        for key, rating, at in feedback:
            store.add_feedback(key, rating, "calibrate", at)


def feedback_rows(path):
    db = sqlite3.connect(path)
    try:
        return sorted(db.execute("SELECT item_key, rating, created_at FROM feedback").fetchall())
    finally:
        db.close()


def test_push_after_data_moved_merges_local_feedback(repo):
    work, _ = repo
    state = work / "state"
    sync.pull(state)
    make_db(state / "pulse.db", ["https://example.com/a"])
    sync.push(state)
    sync.pull(state)
    key_a = Item(url="https://example.com/a", title="a", text="", source="hn").key
    key_local = Item(url="https://example.com/local", title="l", text="", source="hn").key
    t1, t2 = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    with Store(state / "pulse.db") as store:
        store.add_feedback(key_a, 1, "calibrate", t1)
        # an item collected locally by calibrate, absent from the digest run's data
        store.upsert([Item(url="https://example.com/local", title="l", text="", source="hn")])
        store.add_feedback(key_local, -1, "calibrate", t2)

    digest = work / "digest-run"  # a digest run moves data and adds an item
    sync.pull(digest)
    make_db(digest / "pulse.db", ["https://example.com/b"], [])
    sync.push(digest)

    sha = sync.push(state)
    assert sha == sync.remote_sha()
    check = work / "check"
    sync.pull(check)
    rows = feedback_rows(check / "pulse.db")
    assert sorted((r[0], r[1]) for r in rows) == sorted([(key_a, 1), (key_local, -1)])
    with Store(check / "pulse.db") as store:
        assert len(store.unrated()) == 1  # the digest run's item b is kept
    db = sqlite3.connect(check / "pulse.db")
    try:
        assert db.execute("SELECT title FROM items WHERE key = ?", (key_local,)).fetchone() == (
            "l",
        )
    finally:
        db.close()
    # the local state was replaced by the merged result and can push again
    assert feedback_rows(state / "pulse.db") == rows
    assert (state / "pulse.db.bak").exists()


def test_push_refuses_when_rated_item_is_in_neither_database(repo):
    work, _ = repo
    state = work / "state"
    sync.pull(state)
    make_db(state / "pulse.db", ["https://example.com/a"])
    sync.push(state)
    sync.pull(state)
    with Store(state / "pulse.db") as store:
        store.add_feedback("ghost-key", 1, "calibrate")
    other = work / "other"
    sync.pull(other)
    sync.push(other)  # moves data
    moved = sync.remote_sha()

    with pytest.raises(sync.SyncError, match="ghost-key"):
        sync.push(state)
    assert sync.remote_sha() == moved
    assert [r[0] for r in feedback_rows(state / "pulse.db")] == ["ghost-key"]


def test_merge_does_not_duplicate_rows_already_present(repo):
    work, _ = repo
    state = work / "state"
    sync.pull(state)
    key = Item(url="https://example.com/a", title="a", text="", source="hn").key
    at = datetime(2026, 1, 1, tzinfo=UTC)
    make_db(state / "pulse.db", ["https://example.com/a"], [(key, 1, at)])
    sync.push(state)
    other = work / "other"
    sync.pull(other)
    sync.push(other)  # moves data with identical content
    sync.push(state)
    check = work / "check"
    sync.pull(check)
    assert len(feedback_rows(check / "pulse.db")) == 1


def test_pull_backs_up_existing_database(repo):
    work, _ = repo
    state = work / "state"
    sync.pull(state)
    (state / "pulse.db").write_text("remote db")
    sync.push(state)
    (state / "pulse.db").write_text("unsynced local db")
    sync.pull(state)
    assert (state / "pulse.db").read_text() == "remote db"
    assert (state / "pulse.db.bak").read_text() == "unsynced local db"
    # the backup is never packed into the branch
    other = work / "other"
    sync.pull(other)
    assert not (other / "pulse.db.bak").exists()


def test_push_without_pull_and_without_key(repo, monkeypatch):
    work, _ = repo
    with pytest.raises(sync.SyncError, match="pull"):
        sync.push(work / "state")
    monkeypatch.delenv("PULSE_DATA_KEY")
    with pytest.raises(sync.SyncError, match="PULSE_DATA_KEY"):
        sync.pull(work / "state")
