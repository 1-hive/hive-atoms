# SPDX-License-Identifier: GPL-3.0-or-later
"""The no-future-leak check (D5, plan 2.9; SPEC-atoms 10.4): an as-of tree at p holds
no position, time, id, text or derived value from after p.

R9's shadow trial gives an agent the view an actor had at p; a single fact from after
p would let the shadow see the future. The check reads the raw events (the export, not
the encoder), computes what **first appears after p**, and looks for each kind in every
file of the tree at p: the state, log, derived and side layers, the feed and the
manifest.

- **Positions:** every position slot holds a position <= p. Slots are known by
  construction: the subject of every log fact, ``ev-basis``, ``ev-cause`` and
  event-typed data (located with the typer that wrote them), the state's ``hive.head``
  and ``*.position``/``*.status_since`` fields, each derived predicate's position
  arguments (a closed table: an unclassified derived or side predicate fails the
  check), the feed's ``position`` and the manifest's ``head``, ``policies_seen`` and
  ``source.events``.
- **Times:** no integer equals a microsecond time that first appears after p (every
  RFC 3339 time anywhere in a later event: ``recorded_at`` and data), and no ``ev-at``
  is after p's own ``recorded_at``.
- **Ids:** no symbol is an id that first appears after p: later events' ids
  (``event:``) and idempotency keys (``idem:``), the pins they cite (``pin:``), and every
  envelope or map-typed id value (``task:``, ``actor:``, ``att:``, ``model:``, ...) whose
  raw string occurs in no event up to p.
- **Text:** no string, and no withheld hash (``h:``), of a text that first appears
  after p.
- **Derived values:** the tree equals, byte for byte and file for file, a tree built
  from the export physically cut at p (:func:`compare_cut`): a value computed from any
  later event would differ. (Done by the caller, which builds the cut tree.)

The future sets come from the raw JSON; the slot table and the id map are the only
knowledge of the encoding the check uses."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .atoms import Expr, Sym, Text, Withheld, normalize, parse_all, text_hash, time_to_int
from .mapping import AtomsMap, Typer
from .state import pin_id

# Derived and side predicates: which arguments (1-based, after the predicate; -1 is the
# last) are event positions. Every derived/side predicate MUST be listed (D5): a new one
# fails the check until it is classified here.
DERIVED_POSITION_ARGS: dict[str, tuple[int, ...]] = {
    "attempt": (), "attempt.role": (), "attempt.decided": (-1,), "attempt.decisions": (),
    "attempt.route": (), "attempt.tier": (), "attempt.model": (), "attempt.computed-tier": (),
    "attempt.pool": (), "attempt.mode": (), "attempt.harness": (), "attempt.effort": (), "attempt.runtime": (),
    "attempt.fact": (), "attempt.estimated": (), "attempt.outcome": (-1,),
    "attempt.cost.tokens": (), "attempt.cost.usd_micros": (), "attempt.cost.wall_clock_seconds": (),
    "attempt.cost.api.tokens": (), "attempt.cost.api.usd_micros": (),
    "result.round": (1,), "result.author": (1,), "result.author-model": (1,),
    "review.result": (1, -1), "review.verdict": (1,), "review.reviewer": (1,), "review.reviewer-model": (1,),
    "result.first-pass": (), "result.first-pass.review": (-1,), "result.first-pass.month": (),
    "result.standing": (1, -1), "result.standing-now": (1, -1),
    "route.table-pin-last": (1,), "route.decided-last": (-1,), "route.decided-count": (),
    "route.canary-last": (-1,), "route.canary-status": (),
    "task.seconds-to-close": (), "task.stale-after": (),
    "side.file": (), "model.family": (),
}
# Derived predicates whose last argument is a time computed forward from facts up to p
# (a lease deadline: assigned_at + accept_within): it may equal a later event's time by
# coincidence, and is checked by its inputs and by the cut build instead.
COMPUTED_TIMES = frozenset({"task.stale-after"})
_POSITIONED = re.compile(r"^\((\S+) (\d+)(?: |\))")
_PIN_HEAD = re.compile(r"^pin(\.|$)")
STATE_POSITION = re.compile(r"(^hive\.head$|\.position$|\.status_since$)")
# Envelope fields that hold ids: (kind, getter).
_ENVELOPE_IDS = (("event", lambda e: e.get("event_id")), ("idem", lambda e: e.get("idempotency_key")),
                 ("actor", lambda e: (e.get("actor") or {}).get("id")), ("task", lambda e: e.get("task")),
                 ("goal", lambda e: e.get("goal")), ("proposal", lambda e: e.get("on_proposal")),
                 ("exception", lambda e: e.get("on_exception")), ("via", lambda e: e.get("via")))


class LeakError(AssertionError):
    pass


# --------------------------------------------------------------------------- raw events
def _leaves(x, path: str = ""):
    """(path, value) for every leaf of a JSON value; list elements add ``[]``."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _leaves(v, f"{path}.{k}" if path else k)
    elif isinstance(x, list):
        for v in x:
            yield from _leaves(v, f"{path}[]" if path else "[]")
    else:
        yield path, x


def _pins(x):
    """Every pin object in a JSON value (a dict with ``repository`` and ``version``)."""
    if isinstance(x, dict):
        if "repository" in x and "version" in x and ("commit_oid" in x or "object_oid" in x):
            yield x
            return
        for v in x.values():
            yield from _pins(v)
    elif isinstance(x, list):
        for v in x:
            yield from _pins(v)


def _id_candidates(ev: dict, log_ids: dict[str, str]) -> set[tuple[str, str]]:
    out = set()
    for kind, get in _ENVELOPE_IDS:
        v = get(ev)
        if isinstance(v, str) and v:
            out.add((kind, v))
    t = ev.get("type", "")
    for path, v in _leaves(ev.get("data") or {}):
        kind = log_ids.get(f"{t}.{path}")
        if kind and isinstance(v, str):
            out.add((kind, v))
    if t.startswith("route.") and isinstance((ev.get("data") or {}).get("attempt"), str):
        out.add(("att", ev["data"]["attempt"]))
    return out


@dataclass
class Future:
    """What first appears after p."""
    p: int
    head: int
    positions: set[int]
    times: set[int]
    ids: set[str]
    texts: set[str]
    hashes: set[str]
    p_time: int
    event_positions: dict[str, int] = field(default_factory=dict)


def future_of(events: list[dict], p: int, amap: AtomsMap | None = None) -> Future:
    """The future sets at p, from the raw events of a whole export (positions 1..N)."""
    amap = amap or AtomsMap()
    log_ids = {path: kind for kind, paths in (amap.raw["log"].get("ids") or {}).items() for path in paths}
    before, after = [e for e in events if e["position"] <= p], [e for e in events if e["position"] > p]
    if not before or before[-1]["position"] != p:
        raise LeakError(f"the export has no event at position {p}")

    def strings(evs) -> set[str]:
        return {v for e in evs for _, v in _leaves(e) if isinstance(v, str)}

    old_strings, new_strings = strings(before), strings(after)
    first = new_strings - old_strings
    times = {t for s in first if (t := time_to_int(s)) is not None}
    times |= {time_to_int(e["recorded_at"]) for e in after} - {time_to_int(e["recorded_at"]) for e in before}
    ids = {f"event:{e['event_id']}" for e in after}
    ids |= {f"idem:{e['idempotency_key']}" for e in after} - {f"idem:{e['idempotency_key']}" for e in before}
    old_pins = {pin_id(x) for e in before for x in _pins(e)}
    ids |= {pin_id(x) for e in after for x in _pins(e)} - old_pins
    for e in after:
        for kind, v in _id_candidates(e, log_ids):
            if v not in old_strings:
                ids.add(f"{kind}:{v}")
    return Future(p=p, head=events[-1]["position"], positions={e["position"] for e in after}, times=times,
                  ids=ids, texts={normalize(s) for s in first}, hashes={text_hash(s) for s in first},
                  p_time=time_to_int(before[-1]["recorded_at"]),
                  event_positions={e["event_id"]: e["position"] for e in events})


def event_typed_predicates(events_with_policy: Iterable[tuple[dict, object]], amap: AtomsMap | None = None) -> set[str]:
    """Log predicates whose value is an event (written as its position, SPEC 13), as the
    typer that wrote the log types them."""
    amap = amap or AtomsMap()
    cache: dict[int, Typer] = {}
    out = set()
    for ev, policy in events_with_policy:
        typer = cache.setdefault(id(policy), Typer(amap, policy))
        for path, _ in _leaves(ev.get("data") or {}):
            if typer.log(ev["type"], path) == "event":
                out.add(f"{ev['type']}.{path.replace('[]', '')}")
    return out


# --------------------------------------------------------------------------- the tree
@dataclass
class Finding:
    kind: str
    where: str
    what: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.where}: {self.what}"


def _atoms(a):
    if isinstance(a, Expr):
        for x in a.items:
            yield from _atoms(x)
    else:
        yield a


def _arg(items: tuple, i: int):
    args = items[1:]
    if not args:
        return None
    try:
        return args[i if i < 0 else i - 1]
    except IndexError:
        return None


def check_tree_at(tree: str | Path, fut: Future, event_preds: set[str]) -> list[Finding]:
    """Every future position, time, id and text the tree at ``fut.p`` holds."""
    tree = Path(tree)
    m = json.loads((tree / "manifest.json").read_text())
    out: list[Finding] = []
    p = fut.p

    def pos(where: str, v) -> None:
        if isinstance(v, int) and not isinstance(v, bool) and v > p:
            out.append(Finding("position", where, str(v)))

    # manifest
    pos("manifest.json head", m["head"])
    if m["head"] != p:
        out.append(Finding("position", "manifest.json head", f"{m['head']} is not {p}"))
    for ps in m.get("policies_seen") or []:
        pos("manifest.json policies_seen", ps["position"])
        if ps["pin"] in fut.ids:
            out.append(Finding("id", "manifest.json policies_seen", ps["pin"]))
    if (m.get("source") or {}).get("events") is not None:
        pos("manifest.json source.events", m["source"]["events"])

    def scan_line(layer: str, where: str, line: str) -> None:
        forms = parse_all(line)
        if len(forms) != 1 or not isinstance(forms[0], Expr) or not forms[0].items:
            out.append(Finding("format", where, line[:80]))
            return
        items = forms[0].items
        head = items[0].name if isinstance(items[0], Sym) else ""
        # positions
        if layer == "log":
            if not _PIN_HEAD.match(head):
                pos(where, _arg(items, 1))
                if head in ("ev-basis", "ev-cause") or head in event_preds:
                    pos(where, _arg(items, -1))
            if head == "ev-at" and isinstance(_arg(items, -1), int) and _arg(items, -1) > fut.p_time:
                out.append(Finding("time", where, f"ev-at {_arg(items, -1)} is after position {p}'s time"))
        elif layer == "state":
            if STATE_POSITION.search(head):
                pos(where, _arg(items, -1))
        elif layer in ("derived", "side"):
            if head not in DERIVED_POSITION_ARGS:
                out.append(Finding("unclassified", where, f"{head} is not in DERIVED_POSITION_ARGS"))
            for i in DERIVED_POSITION_ARGS.get(head, ()):
                pos(where, _arg(items, i))
        # times, ids, text
        atoms = list(_atoms(forms[0]))
        if head in COMPUTED_TIMES:
            atoms = atoms[:-1]
        for a in atoms:
            if isinstance(a, int) and not isinstance(a, bool) and a in fut.times:
                out.append(Finding("time", where, str(a)))
            elif isinstance(a, Sym) and a.name in fut.ids:
                out.append(Finding("id", where, a.name))
            elif isinstance(a, Text) and a.value in fut.texts:
                out.append(Finding("text", where, f"a string of {len(a.value)} characters"))
            elif isinstance(a, Withheld) and a.hash in fut.hashes:
                out.append(Finding("text", where, f"withheld hash {a.hash}"))

    for layer in ("state", "log", "derived", "side", "mem"):
        for f in m["layers"].get(layer) or []:
            for i, line in enumerate((tree / f).read_text("utf-8").splitlines(), 1):
                scan_line(layer, f"{f}:{i}", line)
    feed = tree / "feed" / "events.jsonl"
    if feed.is_file():
        for i, line in enumerate(feed.read_text("utf-8").splitlines(), 1):
            entry = json.loads(line)
            pos(f"feed/events.jsonl:{i} position", entry["position"])
            for fact in entry["facts"]:
                scan_line("log", f"feed/events.jsonl:{i}", fact)
    return out


def compare_cut(tree: str | Path, cut_tree: str | Path) -> list[Finding]:
    """Every file that differs between the as-of tree and the tree built from the export
    cut at the same position (derived values computed from a later event would)."""
    a, b = Path(tree), Path(cut_tree)
    fa = {str(x.relative_to(a)): x.read_bytes() for x in sorted(a.rglob("*")) if x.is_file()}
    fb = {str(x.relative_to(b)): x.read_bytes() for x in sorted(b.rglob("*")) if x.is_file()}
    out = [Finding("derived", name, "only in one tree") for name in sorted(set(fa) ^ set(fb))]
    out += [Finding("derived", name, "differs from the build of the cut export")
            for name in sorted(set(fa) & set(fb)) if fa[name] != fb[name]]
    return out


def spread(n: int, k: int = 20) -> list[int]:
    """``k`` positions spread evenly over 1..n-1 (each has a future), deterministic."""
    if n < 2:
        return []
    k = min(k, n - 1)
    if k == 1:
        return [1]
    return sorted({round(1 + i * (n - 2) / (k - 1)) for i in range(k)})


# --------------------------------------------------------------------------- one export
@dataclass
class Export:
    """An export read once: its raw events and the event-typed log predicates."""
    path: Path
    events: list[dict]
    event_preds: set[str]
    policy_dirs: list[str]
    registry: str | None = None
    cache: str | None = None


def load_export(path: str | Path, policy_dirs: list[str], *, registry: str | None = None,
                cache: str | None = None) -> Export:
    from hiverecord.canonical import loads

    from .build import export_events_with_policy
    pairs = list(export_events_with_policy(str(path), policy_dirs, registry=registry, cache=cache))
    events = [loads(raw) for raw in Path(path).read_bytes().splitlines() if raw.strip()]
    return Export(Path(path), events, event_typed_predicates(pairs), policy_dirs, registry, cache)


def check_export_at(ex: Export, p: int, work: str | Path, level: str = "none") -> dict:
    """Build the as-of tree at ``p`` from the whole export and a tree from the export
    cut at ``p``; return the findings of every kind (none is a pass) and counts (no
    record content) for a report."""
    from .build import build_tree_from_export
    work = Path(work)
    tree, cut_tree, cut = work / f"at-{p}-{level}", work / f"cut-{p}-{level}", work / f"cut-{p}.jsonl"
    build_tree_from_export(str(ex.path), ex.policy_dirs, tree, at=p, level=level, registry=ex.registry,
                           cache=ex.cache)
    lines = [raw for raw in ex.path.read_bytes().splitlines() if raw.strip()]
    cut.write_bytes(b"".join(raw + b"\n" for raw in lines[:p]))
    build_tree_from_export(str(cut), ex.policy_dirs, cut_tree, level=level, registry=ex.registry, cache=ex.cache)
    fut = future_of(ex.events, p)
    findings = check_tree_at(tree, fut, ex.event_preds) + compare_cut(tree, cut_tree)
    m = json.loads((tree / "manifest.json").read_text())
    return {"position": p, "level": level, "head": fut.head, "findings": [str(f) for f in findings],
            "facts": m["facts"], "files": len(m["files"]),
            "future": {"positions": len(fut.positions), "times": len(fut.times), "ids": len(fut.ids),
                       "texts": len(fut.texts)}}
