"""Pull and push the encrypted `data` branch file (decision 0002).

The decrypted files only ever live in the ignored `state/` folder. Pushing refuses if the
branch moved since the pull, so a digest run in between is never overwritten.
"""

from __future__ import annotations

import io
import os
import subprocess
import tarfile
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


def pull(state: Path | str = "state") -> str:
    """Fetch `data`, decrypt it into `state`, and remember which commit it was."""
    _require_key()
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    sha = remote_sha()
    if sha != _NONE:
        _run(["git", "fetch", "--depth=1", "origin", "data"])
        sha = _run(["git", "rev-parse", "FETCH_HEAD"]).decode().strip()
        packed = _run(["git", "show", f"FETCH_HEAD:{ENC_NAME}"])
        plain = _run(_OPENSSL[:3] + ["-d"] + _OPENSSL[3:], packed)
        with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
            tar.extractall(state, filter="data")
    (state / MARKER).write_text(sha + "\n")
    return sha


def _pack(state: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for entry in sorted(state.iterdir()):
            if entry.name != MARKER:
                tar.add(entry, arcname=f"./{entry.name}")
    return buf.getvalue()


def push(state: Path | str = "state") -> str:
    """Encrypt `state` and force-push it as the only commit on `data`.

    Raises `SyncError` if `data` is not the commit that `pull` unpacked.
    """
    _require_key()
    state = Path(state)
    marker = state / MARKER
    if not marker.exists():
        raise SyncError("no pull recorded: run `pulse sync pull` first")
    expected = marker.read_text().strip()
    if remote_sha() != expected:
        raise SyncError("data changed since the pull: run `pulse sync pull` again")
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
