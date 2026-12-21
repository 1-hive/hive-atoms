# SPDX-License-Identifier: GPL-3.0-or-later
"""``hive-atoms replay-feed``: the keyless event feed from history (plan 2.5, 2.9; D5).

R9's shadow trial gives a shadow agent the inputs a live role had. This module is
the hook for that and nothing more: it re-emits a tree's **log layer** as feed
entries, ``{position, type, task, facts}``, in exactly the form of
``feed/events.jsonl`` (SPEC-atoms 13, 17). It decides nothing and computes nothing
new: every fact it prints is a line of the log layer, in the same order, at the
tree's own text level. It launches no agent and keeps no state.

The source is the log layer, not the feed file: the log layer is the normative,
digested part of the tree (SPEC 5.3), and the feed is a convenience copy of it. The
tests check that the two agree byte for byte."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from hiverecord.canonical import digest

from .build import BuildError, read_manifest

# A positioned log line: ``(<predicate> <position> ...)`` (envelope and data facts).
_POSITIONED = re.compile(r"^\((\S+) (\d+)(?: |\))")
_EV = re.compile(r"^\(ev (\d+) (\S+)\)$")
_EV_TASK = re.compile(r"^\(ev-task (\d+) task:(\S+)\)$")
_EV_AT = re.compile(r"^\(ev-at (\d+) (-?\d+)\)$")
_PIN = re.compile(r"^\(pin(?:\.[A-Za-z0-9_.-]+)? pin:[0-9a-f]+[ )]")


class ReplayError(BuildError):
    pass


def feed_line(entry: dict) -> str:
    """One entry in the exact JSON form ``feed/events.jsonl`` uses (build.py)."""
    return json.dumps(entry, sort_keys=True, ensure_ascii=False)


def log_lines(tree: str | Path) -> Iterator[str]:
    """The tree's log layer, file by file in manifest order, each file checked against
    its manifest digest first (a replay never reads bytes the manifest doesn't name)."""
    tree = Path(tree)
    m = read_manifest(tree)
    names = m["layers"].get("log") or []
    if not names:
        raise ReplayError(f"{tree}: the tree has no log layer (build with --log, `at` or `tail`)")
    for name in names:
        data = (tree / name).read_bytes()
        entry = m["files"].get(name)
        if entry is None or digest(data) != entry["digest"]:
            raise ReplayError(f"{tree}/{name}: does not match the manifest's digest")
        yield from data.decode("utf-8").splitlines()


def events_of(lines: Iterable[str]) -> Iterator[dict]:
    """Group position-sorted log lines into feed entries. An event starts at its
    ``(ev P type)`` line; every following line up to the next ``ev`` line belongs to
    it: its envelope and data facts (which must all carry position P) and the pins it
    describes for the first time (SPEC 13: "right after the first event that cites
    them"). The entry also carries ``at`` (the ``ev-at`` value) for pacing; it is
    dropped before printing."""
    cur: dict | None = None
    for line in lines:
        if not line:
            continue
        ev = _EV.match(line)
        if ev:
            if cur is not None:
                yield cur
            pos = int(ev.group(1))
            if cur is not None and pos != cur["position"] + 1:
                raise ReplayError(f"log layer: position {pos} follows {cur['position']}")
            cur = {"position": pos, "type": ev.group(2), "task": None, "facts": [line], "at": None}
            continue
        if cur is None:
            raise ReplayError(f"log layer: a fact before the first event: {line[:80]}")
        m = _POSITIONED.match(line)
        if m and int(m.group(2)) != cur["position"]:
            raise ReplayError(f"log layer: a fact of position {m.group(2)} inside event {cur['position']}")
        if not m and not _PIN.match(line):
            raise ReplayError(f"log layer: neither an event fact nor a pin: {line[:80]}")
        t = _EV_TASK.match(line)
        if t:
            cur["task"] = t.group(2)
        a = _EV_AT.match(line)
        if a:
            cur["at"] = int(a.group(2))
        cur["facts"].append(line)
    if cur is not None:
        yield cur


def replay(tree: str | Path, *, from_pos: int = 1, to_pos: int | None = None,
           types: list[str] | None = None, tasks: list[str] | None = None) -> Iterator[dict]:
    """The feed entries of positions ``from_pos`` to ``to_pos`` (default: the tree's
    head), filtered by event type and task like ``follow``. Each entry still holds
    ``at`` (microseconds); :func:`replay_lines` drops it."""
    m = read_manifest(tree)
    head = m["head"]
    if from_pos < 1:
        raise ReplayError(f"--from must be a position (1 or more), not {from_pos}")
    if to_pos is None:
        to_pos = head
    if to_pos > head:
        raise ReplayError(f"the tree ends at position {head}, before --to {to_pos}: use a newer tree")
    for entry in events_of(log_lines(tree)):
        if entry["position"] > to_pos:
            return
        if entry["position"] < from_pos:
            continue
        if types is not None and entry["type"] not in types:
            continue
        if tasks is not None and entry["task"] not in tasks:
            continue
        yield entry


def replay_lines(tree: str | Path, *, pace: float | None = None, sleep: Callable[[float], None] = time.sleep,
                 **kw) -> Iterator[str]:
    """:func:`replay` serialized as feed lines. With ``pace`` (> 0), wait between two
    lines for the recorded time between their events divided by ``pace`` (1: as fast
    as they happened; 60: a minute per second). Pacing changes when a line is printed,
    never what it says."""
    if pace is not None and pace <= 0:
        raise ReplayError("--pace must be greater than 0")
    prior_at = None
    for entry in replay(tree, **kw):
        at = entry.pop("at")
        if pace is not None and prior_at is not None and at is not None and at > prior_at:
            sleep((at - prior_at) / 1_000_000 / pace)
        if at is not None:
            prior_at = at
        yield feed_line(entry)
