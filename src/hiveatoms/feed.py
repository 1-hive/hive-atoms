# SPDX-License-Identifier: GPL-3.0-or-later
"""``feed/events.jsonl`` and ``hive-atoms follow`` (plan 2.5): a keyless notification
feed, one JSON line per event, for a reader with no record key."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path


def validate_entry(entry: object) -> dict:
    """Return one well-formed projector feed entry, or raise ``ValueError``.

    The feed is JSONL, not MeTTa.  Its ``facts`` values are MeTTa source lines, but
    the outer line has the deliberately small schema from plan 2.5.
    """
    if not isinstance(entry, dict):
        raise ValueError("feed entry is not an object")
    required = {"position", "type", "task", "facts"}
    missing = required - set(entry)
    extra = set(entry) - required
    if missing:
        raise ValueError(f"feed entry is missing {', '.join(sorted(missing))}")
    if extra:
        raise ValueError(f"feed entry has unknown fields: {', '.join(sorted(extra))}")
    if isinstance(entry["position"], bool) or not isinstance(entry["position"], int) or entry["position"] < 1:
        raise ValueError("feed position is not a positive integer")
    if not isinstance(entry["type"], str) or not entry["type"]:
        raise ValueError("feed type is not a non-empty string")
    if entry["task"] is not None and not isinstance(entry["task"], str):
        raise ValueError("feed task is neither a string nor null")
    if not isinstance(entry["facts"], list) or not all(isinstance(f, str) for f in entry["facts"]):
        raise ValueError("feed facts is not a list of strings")
    return entry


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
        entry = validate_entry(json.loads(line))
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
