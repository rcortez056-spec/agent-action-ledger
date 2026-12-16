"""Command line: python -m actionledger append|verify|head|replay FILE ..."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import chain, replay
from .ledger import Ledger, LedgerError
from .verify import verify_file

KEY_ENV = "AGENT_LEDGER_KEY"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="actionledger", description="A tamper-evident log of agent actions.")
    sub = parser.add_subparsers(dest="command", required=True)

    ap = sub.add_parser("append", help="add one entry")
    ap.add_argument("file")
    ap.add_argument("--agent", required=True)
    ap.add_argument("--action", required=True)
    ap.add_argument("--data", default="{}", help="JSON object, default {}")

    vf = sub.add_parser("verify", help="check the whole ledger")
    vf.add_argument("file")
    vf.add_argument("--expect-head", help="the head hash you saved earlier")
    vf.add_argument("--expect-count", type=int, help="the entry count you saved earlier")
    vf.add_argument("--json", action="store_true")

    hd = sub.add_parser("head", help="print the entry count and last hash, to save somewhere else")
    hd.add_argument("file")

    rp = sub.add_parser("replay", help="print the timeline and a summary")
    rp.add_argument("file")
    rp.add_argument("--agent")
    rp.add_argument("--action")
    rp.add_argument("--since", type=int, help="first entry number to show")
    rp.add_argument("--until", type=int, help="last entry number to show")
    rp.add_argument("--no-verify", action="store_true", help="show entries even if the chain is broken")
    rp.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    key = os.environ.get(KEY_ENV, "").encode("utf-8") or None
    try:
        if args.command == "append":
            return _append(args, key)
        if args.command == "verify":
            return _verify(args, key)
        if args.command == "head":
            return _head(args)
        return _replay(args, key)
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc.strerror or exc}", file=sys.stderr)
        return 2
    except LedgerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _append(args, key) -> int:
    try:
        data = json.loads(args.data)
    except ValueError as exc:
        print(f"error: --data is not valid JSON ({exc})", file=sys.stderr)
        return 2
    entry = Ledger(args.file, key=key).append(args.agent, args.action, data)
    print(f"#{entry['seq']} {entry['hash']}")
    return 0


def _verify(args, key) -> int:
    result = verify_file(args.file, key=key, expect_head=args.expect_head, expect_count=args.expect_count)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
    elif result.ok:
        print(f"OK: {result.entries} entries, head {result.head}")
    else:
        p = result.problem
        where = f"line {p.line}" if p.line else "the ledger"
        print(f"BROKEN at {where}: {p.message}  [{p.kind}]")
        print(f"{result.entries} entries before it checked out")
    return 0 if result.ok else 1


def _head(args) -> int:
    count, head = Ledger(args.file).head() if os.path.exists(args.file) else (0, chain.GENESIS)
    print(f"count {count}")
    print(f"head  {head}")
    return 0


def _replay(args, key) -> int:
    if not args.no_verify:
        result = verify_file(args.file, key=key)
        if not result.ok:
            p = result.problem
            print(f"refusing to replay: ledger is broken at line {p.line}: {p.message} [{p.kind}]", file=sys.stderr)
            print("use --no-verify to read it anyway", file=sys.stderr)
            return 1
    try:
        entries = replay.load(args.file)
    except (ValueError, KeyError) as exc:
        print(f"error: {args.file} is not a readable ledger ({exc})", file=sys.stderr)
        return 2
    shown = replay.select(entries, args.agent, args.action, args.since, args.until)
    summary = replay.summarize(shown)
    if args.json:
        print(json.dumps({"summary": summary, "entries": shown}, indent=2, sort_keys=True))
        return 0
    for entry in shown:
        print(replay.timeline_line(entry))
    print(f"-- {summary['entries']} entries, {len(summary['agents'])} agent(s)")
    for name, count in summary["actions"].items():
        print(f"   {name}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
