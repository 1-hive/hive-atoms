# SPDX-License-Identifier: GPL-3.0-or-later
"""The log layer: one group of facts per event, in position order (SPEC-atoms.md
section 13; D2). Sealed 1,000-position segments are never rewritten; ``log/open.metta``
holds the tail. The fold is never redone here: the log layer only re-renders events the
record already recorded, it does not decide anything."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from .atoms import EMPTY_LIST, EMPTY_MAP, NULL, Sym, check_line, fact, parse_all, text, time_to_int
from .mapping import Typer
from .state import StateEncoder, encode_scalar, pin_id

SEGMENT_SIZE = 1000
SEGMENT_RULE = re.compile(r"^(\d{6})-(\d{6})\.metta$")
OPEN_FILE = "log/open.metta"


def segment_name(start: int, end: int) -> str:
    return f"log/{start:06d}-{end:06d}.metta"


# --------------------------------------------------------------------------- one event
class LogEncoder:
    """Event data: ``(<type>.<path> <position> [<index>...] <value>)`` (SPEC 13)."""

    def __init__(self, typer: Typer, level: str, pos_of: dict[str, int]) -> None:
        self.typer = typer
        self.level = level
        self.pos_of = pos_of
        self.pins: dict[str, dict] = {}
        self.lines: list[str] = []

    def emit(self, pred: str, pos: int, idx: list[int], value, path: str, etype: str) -> None:
        typ = self.typer.log(etype, path)
        if typ == "opaque":
            return  # not expanded (SPEC 13: gateway.rejected.detail)
        if typ == "refused":
            self.refused(pred, pos, idx, value)
            return
        if value is None:
            self.lines.append(fact(pred, pos, *idx, Sym(NULL)))
        elif typ == "pin" and isinstance(value, dict):
            pid = pin_id(value)
            self.pins.setdefault(pid, value)
            self.lines.append(fact(pred, pos, *idx, Sym(pid)))
        elif typ == "request" and isinstance(value, dict):
            self.request(pred, pos, idx, value)
        elif isinstance(value, dict):
            if not value:
                self.lines.append(fact(pred, pos, *idx, Sym(EMPTY_MAP)))
            for k in sorted(value):
                self.emit(f"{pred}.{k}", pos, idx, value[k], f"{path}.{k}" if path else k, etype)
        elif isinstance(value, list):
            if not value:
                self.lines.append(fact(pred, pos, *idx, Sym(EMPTY_LIST)))
            for i, x in enumerate(value):
                self.emit(pred, pos, [*idx, i], x, f"{path}[]" if path else "[]", etype)
        elif typ == "event" and isinstance(value, str):
            resolved = self.pos_of.get(value)
            self.lines.append(fact(pred, pos, *idx,
                                   resolved if resolved is not None else Sym(f"event:{value}")))
        else:
            self.lines.append(fact(pred, pos, *idx, encode_scalar(value, typ, self.level)))

    def refused(self, pred: str, pos: int, idx: list[int], value) -> None:
        """SPEC 13: the refused request's ``type`` and ``task`` only; the rest of the
        refused body (and ``detail``, typed ``opaque``) is never expanded."""
        if value is None:
            self.lines.append(fact(pred, pos, *idx, Sym(NULL)))
            return
        t = value.get("type")
        if isinstance(t, str):
            self.lines.append(fact(f"{pred}.type", pos, *idx, encode_scalar(t, "symbol", self.level)))
        tk = value.get("task")
        if isinstance(tk, str):
            self.lines.append(fact(f"{pred}.task", pos, *idx, encode_scalar(tk, "id:task", self.level)))

    def request(self, pred: str, pos: int, idx: list[int], req: dict) -> None:
        etype = req.get("type") if isinstance(req.get("type"), str) else ""

        def typ_of(path: str) -> str | None:
            if path == "data" or path.startswith("data."):
                return self.typer.log(etype, path[5:]) if path != "data" else None
            return self.typer.request(path)

        if not req:
            self.lines.append(fact(pred, pos, *idx, Sym(EMPTY_MAP)))
        for k in sorted(req):
            self._emit_typed(f"{pred}.{k}", pos, idx, req[k], k, typ_of)

    def _emit_typed(self, pred: str, pos: int, idx: list[int], value, path: str,
                    typ_of) -> None:
        """Like :meth:`emit`, but typed by ``typ_of`` (a request's fields, SPEC 7.6)."""
        typ = typ_of(path)
        if value is None:
            self.lines.append(fact(pred, pos, *idx, Sym(NULL)))
        elif typ == "pin" and isinstance(value, dict):
            pid = pin_id(value)
            self.pins.setdefault(pid, value)
            self.lines.append(fact(pred, pos, *idx, Sym(pid)))
        elif isinstance(value, dict):
            if not value:
                self.lines.append(fact(pred, pos, *idx, Sym(EMPTY_MAP)))
            for k in sorted(value):
                self._emit_typed(f"{pred}.{k}", pos, idx, value[k], f"{path}.{k}", typ_of)
        elif isinstance(value, list):
            if not value:
                self.lines.append(fact(pred, pos, *idx, Sym(EMPTY_LIST)))
            for i, x in enumerate(value):
                self._emit_typed(pred, pos, [*idx, i], x, f"{path}[]", typ_of)
        else:
            self.lines.append(fact(pred, pos, *idx, encode_scalar(value, typ, self.level)))


def envelope_facts(ev: dict, level: str, pos_of: dict[str, int], pins: dict[str, dict]) -> list[str]:
    """The envelope (SPEC 13). ``cause.event`` is resolved to a position when the log
    holds that event; otherwise it stays ``event:<uuid>``."""
    p = ev["position"]
    lines = [
        fact("ev", p, Sym(ev["type"])),
        fact("ev-id", p, Sym(f"event:{ev['event_id']}")),
        fact("ev-actor", p, Sym(f"actor:{ev['actor']['id']}")),
        fact("ev-class", p, Sym(ev["actor"]["class"])),
        fact("ev-at", p, time_to_int(ev["recorded_at"])),
    ]
    if ev.get("task"):
        lines.append(fact("ev-task", p, Sym(f"task:{ev['task']}")))
    if ev.get("goal"):
        lines.append(fact("ev-goal", p, Sym(f"goal:{ev['goal']}")))
    lines.append(fact("ev-basis", p, ev["basis"]))
    if "expected_revision" in ev:
        lines.append(fact("ev-revision", p, ev["expected_revision"]))
    cause = ev.get("cause") or {}
    if "event" in cause:
        cp = pos_of.get(cause["event"])
        lines.append(fact("ev-cause", p, cp if cp is not None else Sym(f"event:{cause['event']}")))
    if "external" in cause:
        lines.append(fact("ev-cause-external", p, text(cause["external"], "external", level)))
    if ev.get("via"):
        lines.append(fact("ev-via", p, Sym(f"via:{ev['via']}")))
    lines.append(fact("ev-idem", p, Sym(f"idem:{ev['idempotency_key']}")))
    if ev.get("on_proposal"):
        lines.append(fact("ev-on-proposal", p, Sym(f"proposal:{ev['on_proposal']}")))
    if ev.get("on_exception"):
        lines.append(fact("ev-on-exception", p, Sym(f"exception:{ev['on_exception']}")))
    verdict = ev.get("verdict")
    if verdict:
        lines.append(fact("ev-verdict", p, Sym("True" if verdict.get("legal") else "False")))
        if verdict.get("code"):
            lines.append(fact("ev-verdict-code", p, Sym(verdict["code"])))
    for ref in ev.get("refs") or []:
        pid = pin_id(ref["pin"])
        pins.setdefault(pid, ref["pin"])
        lines.append(fact("ev-ref", p, Sym(ref["rel"]), Sym(pid)))
    return lines


def encode_event(ev: dict, typer: Typer, level: str, pos_of: dict[str, int],
                 described_pins: set[str]) -> list[str]:
    """Every fact of one event: the envelope, the data, then any pin this event cites
    for the first time (SPEC 13: "right after the first event that cites them")."""
    pins: dict[str, dict] = {}
    lines = envelope_facts(ev, level, pos_of, pins)
    data = ev.get("data") or {}
    enc = LogEncoder(typer, level, pos_of)
    etype = ev["type"]
    for k in sorted(data):
        enc.emit(f"{etype}.{k}", ev["position"], [], data[k], k, etype)
    lines += enc.lines
    pins.update(enc.pins)
    pin_enc = StateEncoder(typer, level)
    for pid in sorted(pins):
        if pid in described_pins:
            continue
        described_pins.add(pid)
        pin_enc.lines.append(fact("pin", Sym(pid)))
        pin = pins[pid]
        for k in sorted(pin):
            pin_enc.emit(f"pin.{k}", Sym(pid), [], pin[k], f"pin.{k}", typer.state)
    lines += pin_enc.lines
    for line in lines:
        check_line(line)
    pos_of[ev["event_id"]] = ev["position"]
    return lines


# --------------------------------------------------------------------------- the tree
class LogTree:
    """What :func:`append_log` needs to resume: the sealed segments already on disk
    (untouched), the open segment's bytes, the position it reaches, and the id->position
    and already-described-pin state read back from those files (for ``ev-cause`` and
    "describe a pin once")."""

    def __init__(self, sealed: list[str], open_bytes: bytes, through: int,
                pos_of: dict[str, int], described_pins: set[str]) -> None:
        self.sealed = sealed
        self.open_bytes = open_bytes
        self.through = through
        self.pos_of = pos_of
        self.described_pins = described_pins


def _max_ev_position(forms) -> int:
    best = 0
    for f in forms:
        if hasattr(f, "items") and f.items and getattr(f.items[0], "name", None) == "ev":
            best = max(best, f.items[1])
    return best


def scan_log_tree(tree: Path) -> LogTree:
    """The log layer already on disk, for :func:`append_log` to resume from. Empty
    (nothing sealed, nothing open, position 0) when the tree has no ``log/`` yet."""
    log_dir = tree / "log"
    sealed = []
    pos_of: dict[str, int] = {}
    described: set[str] = set()
    if log_dir.is_dir():
        for p in sorted(log_dir.iterdir()):
            if p.name == "open.metta" or not SEGMENT_RULE.match(p.name):
                continue
            sealed.append(f"log/{p.name}")
    open_path = log_dir / "open.metta"
    open_bytes = open_path.read_bytes() if open_path.is_file() else b""
    through = 0
    for relname in [*sealed, OPEN_FILE if open_bytes else None]:
        if relname is None:
            continue
        forms = parse_all((tree / relname).read_text("utf-8"))
        through = max(through, _max_ev_position(forms))
        for f in forms:
            if not hasattr(f, "items") or not f.items:
                continue
            pred = getattr(f.items[0], "name", None)
            if pred == "ev-id" and len(f.items) == 3:
                eid = f.items[2].name
                if eid.startswith("event:"):
                    pos_of[eid[6:]] = f.items[1]
            elif pred == "pin" and len(f.items) == 2:
                described.add(f.items[1].name)
    return LogTree(sealed, open_bytes, through, pos_of, described)


def append_log(out: Path, events: Iterable[dict], typer_of, level: str,
               resume: LogTree | None = None) -> dict:
    """Append ``events`` (positions > ``resume.through``) to the log layer under
    ``out/log``: seal a segment whenever a position completes a thousand, otherwise grow
    ``log/open.metta``. Never rewrites a sealed segment. ``typer_of(event) -> Typer``
    (the policy in force for that event can change across the log).

    Returns ``{"layers": [...], "files": {path: data}, "facts": n, "head": p}``: the
    files are returned, not written, so the caller can fold them into one manifest
    write (the manifest is always written last)."""
    appending = resume is not None
    resume = resume or LogTree([], b"", 0, {}, set())
    pos_of = dict(resume.pos_of)
    described = set(resume.described_pins)
    seg_start = resume.through - (resume.through % SEGMENT_SIZE) + 1
    buf: list[str] = resume.open_bytes.decode("utf-8").splitlines() if resume.open_bytes else []
    files: dict[str, bytes] = {}
    sealed = list(resume.sealed)
    head = resume.through
    n_total = sum(1 for line in resume.open_bytes.splitlines() if line.strip())
    for name in resume.sealed:
        n_total += sum(1 for line in (out / name).read_bytes().splitlines() if line.strip())
    feed: list[dict] = []
    for ev in events:
        p = ev["position"]
        if p <= resume.through:
            continue
        if p != head + 1:
            raise ValueError(f"events out of order: {p} after {head}")
        lines = encode_event(ev, typer_of(ev), level, pos_of, described)
        buf.extend(lines)
        n_total += len(lines)
        feed.append({"position": p, "type": ev["type"], "task": ev.get("task"), "facts": lines})
        head = p
        if p % SEGMENT_SIZE == 0:
            name = segment_name(seg_start, p)
            files[name] = ("\n".join(buf) + "\n").encode("utf-8") if buf else b""
            sealed.append(name)
            buf = []
            seg_start = p + 1
    files[OPEN_FILE] = ("\n".join(buf) + "\n").encode("utf-8") if buf else b""
    return {"layers": [*sealed, OPEN_FILE], "files": files, "facts": n_total, "head": head,
            "pos_of": pos_of, "described_pins": described, "feed": feed,
            "append_feed": appending}


# --------------------------------------------------------------------------- slicing
# Every envelope and data fact's second token is its event position (an int); a
# ``pin*`` fact has no position (its first arg is the pin id, a symbol) and is
# position-free. Matching any predicate (not just ``ev*``) is what makes this see
# data facts like ``task.created.title`` as positioned, not position-free.
_POSITIONED_LINE = re.compile(r"^\((\S+) (\d+)(?: |\))")
_EV_LINE = re.compile(r"^\((ev\S*) (\d+) (\S+)\)?")
_PIN_LINE = re.compile(r"^\(pin\S* (\S+)[ )]")
_PIN_TOKEN = re.compile(r"\bpin:[0-9a-f]+\b")


def _ev_fields(line: str) -> tuple[str, int, str] | None:
    """(predicate, position, first value) of an ``ev*`` fact line; ``None`` for a
    ``pin*`` line (position-free) or anything else."""
    m = _EV_LINE.match(line)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


def _position_of(line: str) -> int | None:
    """The position of any positioned fact line (envelope or data); ``None`` for a
    ``pin*`` line (position-free)."""
    m = _POSITIONED_LINE.match(line)
    return int(m.group(2)) if m else None


def _pin_id_of(line: str) -> str | None:
    """The pin id a ``pin*`` fact describes (``pin pin:xyz`` or ``pin.key pin:xyz
    ...``); ``None`` for a positioned line."""
    m = _PIN_LINE.match(line)
    return m.group(1).rstrip(")") if m else None


def slice_lines(lines: Iterable[str], *, task: str | None = None, goal: str | None = None,
                after: int | None = None, before: int | None = None, cap: int | None = None) -> list[str]:
    """A line filter over position-sorted log text (SPEC 13, plan 2.3): keep every
    positioned fact (envelope and data) within the position range; filtering by task
    or goal keeps only positions whose ``ev-task``/``ev-goal`` names it, so an event's
    data facts travel with its envelope and nothing else. A ``pin*`` fact is kept only
    when some kept positioned fact -- an envelope ``ev-ref`` or typed event data (SPEC
    7.5) -- still cites its pin id (an unreferenced pin would otherwise bypass every
    filter). ``cap`` raises if the kept facts -- positioned and pin, everything the
    slice emits -- would exceed it (D0: PeTTa's 100,000-fact slice limit)."""
    raw = list(lines)
    wanted: set[int] | None = None
    if task is not None or goal is not None:
        task_positions: set[int] = set()
        goal_positions: set[int] = set()
        want_task, want_goal = f"task:{task}" if task is not None else None, f"goal:{goal}" if goal is not None else None
        for line in raw:
            f = _ev_fields(line)
            if f is None:
                continue
            pred, pos, val = f
            if pred == "ev-task" and val.rstrip(")") == want_task:
                task_positions.add(pos)
            if pred == "ev-goal" and val.rstrip(")") == want_goal:
                goal_positions.add(pos)
        if task is not None and goal is not None:
            wanted = task_positions & goal_positions
        else:
            wanted = task_positions if task is not None else goal_positions

    def kept_position(pos: int) -> bool:
        if after is not None and pos <= after:
            return False
        if before is not None and pos > before:
            return False
        return wanted is None or pos in wanted

    cited_pins: set[str] = set()
    for line in raw:
        pos = _position_of(line)
        if pos is not None and kept_position(pos):
            cited_pins.update(_PIN_TOKEN.findall(line))

    out, n_facts = [], 0
    for line in raw:
        pos = _position_of(line)
        if pos is None:
            pid = _pin_id_of(line)
            if pid is None or pid not in cited_pins:
                continue
        elif not kept_position(pos):
            continue
        out.append(line)
        n_facts += 1
    if cap is not None and n_facts > cap:
        raise ValueError(f"slice has {n_facts} facts, over the cap of {cap}")
    return out
