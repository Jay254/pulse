"""Command line entry point: `pulse digest`, `pulse calibrate`, `pulse sync`."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Sequence
from pathlib import Path

import httpx

from pulse import sync
from pulse.calibrate import Bot, run_session
from pulse.digest import DEFAULT_LIMIT, SLOT_NAMES, collect, default_collectors, run_digest
from pulse.store import Store


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pulse")
    sub = parser.add_subparsers(dest="command", required=True)
    digest = sub.add_parser("digest", help="collect items and write today's digest")
    digest.add_argument("--db", default="data/pulse.db", help="SQLite database path")
    digest.add_argument("--out", default="digests", help="directory for digest files")
    digest.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="items per digest")
    digest.add_argument("--slot", choices=SLOT_NAMES, help="time of day; names the digest file")
    cal = sub.add_parser("calibrate", help="rate items over Telegram to teach Pulse your taste")
    cal.add_argument("--db", default="state/pulse.db", help="SQLite database path")
    cal.add_argument("--minutes", type=float, default=30, help="session length")
    syn = sub.add_parser("sync", help="fetch or push the encrypted data branch")
    syn.add_argument("action", choices=("pull", "push"))
    syn.add_argument("--state", default="state", help="folder for the decrypted files")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # httpx logs request URLs at INFO, and the Telegram URL contains the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "sync":
        try:
            result = sync.pull(args.state) if args.action == "pull" else sync.push(args.state)
        except sync.SyncError as exc:
            print(f"error: {exc}")
            return 1
        print(f"{args.action} done: {result}")
        return 0
    if args.command == "calibrate":
        return _calibrate(args)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    with Store(args.db) as store:
        path = run_digest(store, default_collectors(), args.out, limit=args.limit, slot=args.slot)
    print(path)
    return 0


def _calibrate(args: argparse.Namespace) -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("error: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
        return 1
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    with Store(args.db) as store, httpx.Client() as client:
        store.upsert(collect(default_collectors()))
        # No ranker is merged yet (#24): until it is, items are picked by spread only.
        run_session(store, Bot(token, chat_id, client), args.minutes, model=None)
    return 0
