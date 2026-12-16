"""Read a ledger back as a timeline and a summary."""

from __future__ import annotations

import json
from collections import Counter

PREVIEW = 70


def load(path):
    """Every entry in the file as a dict. Call `verify_file` first if you need to trust them."""
    entries = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            if raw.strip():
                entries.append(json.loads(raw))
    return entries


def select(entries, agent=None, action=None, since=None, until=None):
    out = []
    for e in entries:
        if agent is not None and e["agent"] != agent:
            continue
        if action is not None and e["action"] != action:
            continue
        if since is not None and e["seq"] < since:
            continue
        if until is not None and e["seq"] > until:
            continue
        out.append(e)
    return out


def summarize(entries) -> dict:
    return {
        "entries": len(entries),
        "agents": dict(sorted(Counter(e["agent"] for e in entries).items())),
        "actions": dict(sorted(Counter(e["action"] for e in entries).items())),
        "first": entries[0]["ts"] if entries else None,
        "last": entries[-1]["ts"] if entries else None,
    }


def timeline_line(entry) -> str:
    data = json.dumps(entry["data"], sort_keys=True, ensure_ascii=False)
    if len(data) > PREVIEW:
        data = data[: PREVIEW - 3] + "..."
    return f"#{entry['seq']:<4} {entry['ts']}  {entry['agent']}  {entry['action']}  {data}"
