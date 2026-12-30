"""Pull and push the encrypted `data` branch file (decision 0002).

The decrypted files only ever live in the ignored `state/` folder. Pushing refuses if the
branch moved since the pull, so a digest run in between is never overwritten. When it
moved, local feedback rows are merged into the new data first, so no rating is lost.
"""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from pathlib import Path

ENC_NAME = "state.tar.gz.enc"
KEY_VAR = "PULSE_DATA_KEY"
# Remembers the `data` commit that `pull` unpacked. Kept in `state/`, never packed.
MARKER = ".data-sha"
_OPENSSL = [
    "openssl",
    "enc",
    "-aes-256-cbc",
    "-pbkdf2",
    "-iter",
    "600000",
    "-pass",
    f"env:{KEY_VAR}",
]
_NONE = "none"
DB_NAME = "pulse.db"


class SyncError(RuntimeError):
    pass


def _run(cmd: list[str], data: bytes | None = None) -> bytes:
    try:
        done = subprocess.run(cmd, input=data, capture_output=True, check=True)
    except FileNotFoundError:
        raise SyncError(f"{cmd[0]} not found") from None
    except subprocess.CalledProcessError as exc:
        # stderr only: the command line never holds the key, which travels in the environment.
        msg = exc.stderr.decode(errors="replace").strip()
        raise SyncError(f"{' '.join(cmd[:2])} failed: {msg}") from None
    return done.stdout


def _require_key() -> None:
    if not os.environ.get(KEY_VAR):
        raise SyncError(f"{KEY_VAR} is not set")


def remote_sha() -> str:
    """Commit at the tip of `data` on origin, or `none` if the branch does not exist."""
    out = _run(["git", "ls-remote", "origin", "refs/heads/data"]).decode()
    return out.split()[0] if out.strip() else _NONE


def _fetch(dest: Path) -> str:
    """Fetch `data`, decrypt it into `dest`, and return its commit (`none` if absent)."""
    sha = remote_sha()
    if sha == _NONE:
        return sha
    _run(["git", "fetch", "--depth=1", "origin", "data"])
    sha = _run(["git", "rev-parse", "FETCH_HEAD"]).decode().strip()
    packed = _run(["git", "show", f"FETCH_HEAD:{ENC_NAME}"])
    plain = _run(_OPENSSL[:3] + ["-d"] + _OPENSSL[3:], packed)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        tar.extractall(dest, filter="data")
    return sha


def _backup_db(state: Path) -> None:
    """Keep the current database as `pulse.db.bak` before it is replaced."""
    db = state / DB_NAME
    if db.exists():
        shutil.copy2(db, state / f"{DB_NAME}.bak")


def pull(state: Path | str = "state") -> str:
    """Fetch `data`, decrypt it into `state`, and remember which commit it was.

    An existing `pulse.db` is first copied to `pulse.db.bak`.
    """
    _require_key()
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    _backup_db(state)
    sha = _fetch(state)
    (state / MARKER).write_text(sha + "\n")
    return sha


def _copy_item(local: sqlite3.Connection, remote: sqlite3.Connection, key: str) -> None:
    """Make sure `remote` has the item `key`, copying it from `local` if needed.

    Raises `SyncError` if neither database has the item.
    """
    if remote.execute("SELECT 1 FROM items WHERE key = ?", (key,)).fetchone():
        return
    cursor = local.execute("SELECT * FROM items WHERE key = ?", (key,))
    row = cursor.fetchone()
    if row is None:
        raise SyncError(f"rated item {key} is in neither database: nothing was changed")
    columns = ", ".join(d[0] for d in cursor.description)
    marks = ", ".join("?" * len(row))
    remote.execute(f"INSERT OR IGNORE INTO items ({columns}) VALUES ({marks})", row)


def _merge_feedback(local_db: Path, remote_db: Path) -> int:
    """Copy feedback rows from `local_db` that `remote_db` lacks; return how many.

    Rows match on (item_key, rating, created_at). A row's item is copied from `local_db`
    when `remote_db` lacks it. If the item is in neither, `SyncError` is raised and
    `remote_db` is left unchanged.
    """
    if not local_db.exists() or not remote_db.exists():
        return 0
    local = sqlite3.connect(local_db)
    remote = sqlite3.connect(remote_db)
    try:
        try:
            rows = local.execute(
                "SELECT item_key, rating, context, created_at FROM feedback"
            ).fetchall()
        except sqlite3.OperationalError:
            return 0  # the local database has no feedback table yet
        added = 0
        with remote:
            for key, rating, context, at in rows:
                known = remote.execute(
                    "SELECT 1 FROM feedback WHERE item_key = ? AND rating = ? AND created_at = ?",
                    (key, rating, at),
                ).fetchone()
                if known:
                    continue
                _copy_item(local, remote, key)
                remote.execute(
                    "INSERT INTO feedback (item_key, rating, context, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (key, rating, context, at),
                )
                added += 1
        return added
    finally:
        local.close()
        remote.close()


def _rebase_onto_remote(state: Path) -> str:
    """Replace `state` with the current `data`, plus local feedback it lacks.

    The old local database is kept as `pulse.db.bak`. Returns the fetched commit.
    """
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp)
        sha = _fetch(fresh)
        if sha == _NONE:
            raise SyncError("data branch no longer exists: run `pulse sync pull` again")
        _merge_feedback(state / DB_NAME, fresh / DB_NAME)
        _backup_db(state)
        for entry in state.iterdir():
            if entry.name not in (MARKER, f"{DB_NAME}.bak"):
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        for entry in fresh.iterdir():
            shutil.move(str(entry), state / entry.name)
    (state / MARKER).write_text(sha + "\n")
    return sha


def _pack(state: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for entry in sorted(state.iterdir()):
            if entry.name not in (MARKER, f"{DB_NAME}.bak"):
                tar.add(entry, arcname=f"./{entry.name}")
    return buf.getvalue()


def push(state: Path | str = "state") -> str:
    """Encrypt `state` and force-push it as the only commit on `data`.

    If `data` is not the commit that `pull` unpacked, the new data is fetched, local
    feedback rows missing from it are merged in, `state` is replaced with the result,
    and the push leases on the new commit.
    """
    _require_key()
    state = Path(state)
    marker = state / MARKER
    if not marker.exists():
        raise SyncError("no pull recorded: run `pulse sync pull` first")
    expected = marker.read_text().strip()
    if remote_sha() != expected:
        expected = _rebase_onto_remote(state)
    encrypted = _run(_OPENSSL[:3] + ["-salt"] + _OPENSSL[3:], _pack(state))
    # Build the commit from objects directly: no file is written in the working tree.
    blob = _run(["git", "hash-object", "-w", "--stdin"], encrypted).decode().strip()
    tree = _run(["git", "mktree"], f"100644 blob {blob}\t{ENC_NAME}\n".encode()).decode().strip()
    commit = (
        _run(
            [
                "git",
                "-c",
                "user.name=pulse",
                "-c",
                "user.email=pulse@localhost",
                "commit-tree",
                tree,
                "-m",
                "Update data from calibration",
            ]
        )
        .decode()
        .strip()
    )
    lease = "" if expected == _NONE else expected
    _run(
        [
            "git",
            "push",
            f"--force-with-lease=refs/heads/data:{lease}",
            "origin",
            f"{commit}:refs/heads/data",
        ]
    )
    marker.write_text(commit + "\n")
    return commit
