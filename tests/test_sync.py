import shutil
import subprocess

import pytest

from pulse import sync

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


def test_push_refuses_when_data_changed_since_pull(repo):
    work, _ = repo
    state = work / "state"
    sync.pull(state)
    (state / "pulse.db").write_text("mine")
    sync.push(state)

    sync.pull(state)  # recorded sha is now the first push
    digest = work / "digest-run"
    sync.pull(digest)
    (digest / "pulse.db").write_text("digest")
    sync.push(digest)  # a digest run moves data

    (state / "pulse.db").write_text("stale edit")
    with pytest.raises(sync.SyncError, match="pull` again"):
        sync.push(state)


def test_push_without_pull_and_without_key(repo, monkeypatch):
    work, _ = repo
    with pytest.raises(sync.SyncError, match="pull"):
        sync.push(work / "state")
    monkeypatch.delenv("PULSE_DATA_KEY")
    with pytest.raises(sync.SyncError, match="PULSE_DATA_KEY"):
        sync.pull(work / "state")
