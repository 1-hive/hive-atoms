# SPDX-License-Identifier: GPL-3.0-or-later
"""``feed/events.jsonl`` and ``hive-atoms follow`` (plan 2.5): a keyless notification
feed, one JSON line per event, for a reader with no record key."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path


def matches(entry: dict, *, types: list[str] | None = None, tasks: list[str] | None = None,
           from_pos: int | None = None) -> bool:
    if from_pos is not None and entry["position"] < from_pos:
        return False
    if types is not None and entry["type"] not in types:
        return False
    return not (tasks is not None and entry.get("task") not in tasks)


def read_feed(path: str | Path, **filters) -> list[dict]:
    """Every entry of a feed file (already written) that matches ``filters``."""
    p = Path(path)
    if not p.is_file():
        return []
    out = []
    for line in p.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if matches(entry, **filters):
            out.append(entry)
    return out


def follow(path: str | Path, *, types: list[str] | None = None, tasks: list[str] | None = None,
          from_pos: int | None = None, poll: float = 1.0, max_polls: int | None = None) -> Iterator[dict]:
    """New entries as the feed file grows, filtered. Stops after ``max_polls`` empty
    polls (``None``: never, the caller interrupts)."""
    p = Path(path)
    seen = from_pos
    idle = 0
    while True:
        for entry in read_feed(p, types=types, tasks=tasks, from_pos=(seen + 1) if seen is not None else None):
            yield entry
            seen = entry["position"]
            idle = 0
        if max_polls is not None:
            idle += 1
            if idle > max_polls:
                return
        time.sleep(poll)
