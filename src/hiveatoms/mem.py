# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``mem`` layer convention (SPEC-atoms 14.5; plan 2.9; D5): the hook R10 builds
on. R3 does not build R10: there is no memory writer here, nothing emits a
``memory.*`` event, and no record can hold one yet (hive-record's fold refuses event
types its policy lacks, so R10 starts with an amendment). What R3 gives is the fold:

- The reserved event family ``memory.``: ``memory.asserted``, ``memory.superseded``,
  ``memory.promoted``, ``memory.retracted``. Each names a claim (``data.claim``);
  ``asserted`` and ``superseded`` pin a committed ``.metta`` file (ref ``rel:
  memory``) holding the claim's atoms, one ground form per line.
- The fold of those events into ``mem/claims.metta``. Every agent-supplied atom is
  written **only** wrapped: ``(mem <claim> <atom>)``. The other facts are the
  projector's own: ``mem-source``, ``mem-pin``, ``mem-supersedes``, ``mem-standing``,
  ``mem-standing-now``. No line of the layer begins with a record predicate, so an
  agent cannot assert something that reads as a record fact.

The pinned files are resolved by the caller (``resolve(pin) -> bytes``): hivepin for a
real record, a local directory for the fixture. The fold is deterministic: the same
events and file bytes give the same lines."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from hiverecord.canonical import digest

from .atoms import (
    ID_RULE,
    Atom,
    Expr,
    ParseError,
    Sym,
    Text,
    Withheld,
    check_line,
    fact,
    parse_all,
    render,
    text,
    tokens,
)
from .state import pin_id

PREFIX = "memory."
ASSERTED, SUPERSEDED, PROMOTED, RETRACTED = ("memory.asserted", "memory.superseded", "memory.promoted",
                                             "memory.retracted")
TYPES = (ASSERTED, SUPERSEDED, PROMOTED, RETRACTED)
MEM_FILE = "mem/claims.metta"
SOURCE = "memory"                 # the manifest's ``sources`` entry for MEM_FILE
REF = "memory"                    # the ref rel that pins a claim's atoms
CLAIM_KIND = "claim"
# Every predicate the mem layer writes. All begin with ``mem``; no record, derived,
# side or library predicate may (SPEC 3.2, 14.5; tested).
PREDICATES = ("mem", "mem-source", "mem-pin", "mem-supersedes", "mem-standing", "mem-standing-now")
CLAIM_RULE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")   # the record's own id pattern


class MemError(ValueError):
    pass


Resolver = Callable[[dict], bytes]


def is_memory(ev: dict) -> bool:
    return isinstance(ev.get("type"), str) and ev["type"].startswith(PREFIX)


# --------------------------------------------------------------------------- one atom
_WITHHELD_SCHEME = re.compile(r"^(text|[a-z][a-z0-9+.-]{0,31})$")
_WITHHELD_HASH = re.compile(r"^h:[0-9a-f]{16}$")


def _check_atom(a: Atom, where: str) -> None:
    """Every parsed representation is checked: symbols, expressions, and the fields of
    a nested withheld form (the parser turns ``(withheld A B N)`` into its own value,
    so its fields are not symbols of an expression)."""
    if isinstance(a, Sym):
        _check_symbol(a.name, where)
    elif isinstance(a, Withheld):
        _check_symbol(a.scheme, where)
        _check_symbol(a.hash, where)
        if not _WITHHELD_SCHEME.match(a.scheme) or not _WITHHELD_HASH.match(a.hash) \
                or isinstance(a.length, bool) or a.length < 0:
            raise MemError(f"{where}: not a well-formed (withheld <scheme> h:<16 hex> <length>)")
    elif isinstance(a, Expr):
        for x in a.items:
            _check_atom(x, where)
    elif not isinstance(a, int | Text):
        raise MemError(f"{where}: not an atom of a claim: {a!r}")


def _check_symbol(name: str, where: str) -> None:
    if name.startswith("$"):
        raise MemError(f"{where}: a variable ({name}): a claim holds ground atoms only")
    if name.startswith("!"):
        raise MemError(f"{where}: '!' (evaluation) is not data")


def _check_rendered(line: str, where: str) -> None:
    """A second, representation-free check of what is written: outside strings, no
    token of the rendered fact starts with ``$`` or ``!``."""
    for tok in tokens(line):
        if isinstance(tok, str) and tok not in "()" and tok[0] in "$!":
            raise MemError(f"{where}: {tok!r} in a claim: a claim holds ground atoms only")


def _relevel(a: Atom, level: str) -> Atom:
    """Strings in a claim are agent text: class ``prose`` (SPEC 8), so withheld below
    ``all`` like any other prose."""
    if isinstance(a, Text):
        return text(a.value, "prose", level)
    if isinstance(a, Expr):
        return Expr(tuple(_relevel(x, level) for x in a.items))
    return a


def claim_atoms(data: bytes, level: str, where: str = "claim") -> list[Atom]:
    """The atoms of one pinned claim file: UTF-8, one ground expression per non-empty
    line, nothing else (no comment, no second form, no variable, no ``!``). Anything
    else refuses the file: a claim is data, and a refused file is never partly read."""
    try:
        src = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise MemError(f"{where}: not UTF-8: {e}") from None
    out = []
    for i, line in enumerate(src.splitlines(), 1):
        if not line.strip():
            continue
        at = f"{where}:{i}"
        try:
            check_line(line.strip())
            forms = parse_all(line)
        except ParseError as e:
            raise MemError(f"{at}: {e}") from None
        if len(forms) != 1 or not isinstance(forms[0], Expr) or isinstance(forms[0], Withheld):
            raise MemError(f"{at}: not one expression")
        _check_atom(forms[0], at)
        atom = _relevel(forms[0], level)
        _check_rendered(render(atom), at)
        out.append(atom)
    if not out:
        raise MemError(f"{where}: no atoms")
    return out


# --------------------------------------------------------------------------- the fold
@dataclass
class Claim:
    id: str
    source: int                                  # position of the event that asserted it
    pin: str | None
    atoms: list[Atom]
    supersedes: str | None = None
    standings: list[tuple[str, int]] = field(default_factory=list)

    @property
    def now(self) -> str:
        return self.standings[-1][0]


def _claim_id(ev: dict, key: str = "claim") -> str:
    v = (ev.get("data") or {}).get(key)
    if not isinstance(v, str) or not CLAIM_RULE.match(v) or not ID_RULE.match(f"{CLAIM_KIND}:{v}"):
        raise MemError(f"position {ev.get('position')}: data.{key} is not a claim id: {v!r}")
    return v


def _pinned(ev: dict, resolve: Resolver, level: str) -> tuple[str, list[Atom]]:
    refs = [r for r in ev.get("refs") or [] if r.get("rel") == REF]
    if len(refs) != 1:
        raise MemError(f"position {ev['position']}: {ev['type']} needs exactly one '{REF}' ref, has {len(refs)}")
    pin = refs[0]["pin"]
    return pin_id(pin), claim_atoms(resolve(pin), level, f"position {ev['position']} ({pin.get('path')})")


def fold(events: Iterable[dict], resolve: Resolver, level: str = "none") -> list[Claim]:
    """The claims the ``memory.*`` events of ``events`` make, in position order. Other
    events are ignored. A move the convention doesn't allow (re-asserting a claim id,
    superseding or retracting an unknown or retracted claim, an unknown ``memory.``
    type) refuses the fold: R10's legality rules belong in the record's policy, and
    until they exist the projector refuses rather than guesses."""
    claims: dict[str, Claim] = {}

    def known(cid: str, ev: dict) -> Claim:
        c = claims.get(cid)
        if c is None:
            raise MemError(f"position {ev['position']}: {ev['type']} names an unknown claim {cid!r}")
        if c.now in (RETRACTED_S, SUPERSEDED_S):
            raise MemError(f"position {ev['position']}: claim {cid!r} is already {c.now}")
        return c

    def new(cid: str, ev: dict) -> Claim:
        if cid in claims:
            raise MemError(f"position {ev['position']}: claim {cid!r} already exists")
        pid, atoms = _pinned(ev, resolve, level)
        c = claims[cid] = Claim(cid, ev["position"], pid, atoms)
        c.standings.append((ASSERTED_S, ev["position"]))
        return c

    last = 0
    for ev in events:
        if not is_memory(ev):
            continue
        p = ev["position"]
        if p <= last:
            raise MemError(f"memory events out of order: {p} after {last}")
        last = p
        t = ev["type"]
        if t == ASSERTED:
            new(_claim_id(ev), ev)
        elif t == SUPERSEDED:
            old = known(_claim_id(ev, "supersedes"), ev)
            c = new(_claim_id(ev), ev)
            c.supersedes = old.id
            old.standings.append((SUPERSEDED_S, p))
        elif t == PROMOTED:
            c = known(_claim_id(ev), ev)
            c.standings.append((PROMOTED_S, p))
        elif t == RETRACTED:
            c = known(_claim_id(ev), ev)
            c.standings.append((RETRACTED_S, p))
        else:
            raise MemError(f"position {p}: {t} is not a memory event type ({', '.join(TYPES)})")
    return sorted(claims.values(), key=lambda c: c.source)


ASSERTED_S, SUPERSEDED_S, PROMOTED_S, RETRACTED_S = "asserted", "superseded", "promoted", "retracted"


def claim_lines(claims: list[Claim]) -> list[str]:
    """``mem/claims.metta``: claims by source position; within a claim its source, pin,
    atoms in file order, what it supersedes, its standings in position order, and the
    standing now."""
    lines = []
    for c in claims:
        cid = Sym(f"{CLAIM_KIND}:{c.id}")
        lines.append(fact("mem-source", cid, c.source))
        if c.pin:
            lines.append(fact("mem-pin", cid, Sym(c.pin)))
        lines += [fact("mem", cid, a) for a in c.atoms]
        if c.supersedes:
            lines.append(fact("mem-supersedes", cid, Sym(f"{CLAIM_KIND}:{c.supersedes}")))
        lines += [fact("mem-standing", cid, Sym(s), p) for s, p in c.standings]
        s, p = c.standings[-1]
        lines.append(fact("mem-standing-now", cid, Sym(s), p))
    for line in lines:
        check_line(line)
        if not line.startswith("(mem"):
            raise MemError(f"not a mem fact: {line[:80]}")
        _check_rendered(line, "mem layer")
    return lines


def mem_files(events: Iterable[dict], resolve: Resolver | None, level: str) -> dict[str, bytes]:
    """The mem layer's files: none when there is no ``memory.*`` event."""
    mem_events = [ev for ev in events if is_memory(ev)]
    if not mem_events:
        return {}
    if resolve is None:
        raise MemError("the log holds memory.* events: give a resolver for the files they pin")
    lines = claim_lines(fold(mem_events, resolve, level))
    return {MEM_FILE: "".join(line + "\n" for line in lines).encode("utf-8")}


# --------------------------------------------------------------------------- resolvers
def git_blob_oid(data: bytes) -> str:
    return "sha1:" + hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def directory_resolver(root: str | Path) -> Resolver:
    """Pinned files from a local directory, by the pin's ``path`` (the fixture's form).
    When the pin carries them, ``content_digest`` and ``object_oid`` are checked, so a
    changed file is refused rather than folded."""
    root = Path(root).resolve()

    def resolve(pin: dict) -> bytes:
        path = (root / pin["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise MemError(f"pinned file not found under {root}: {pin.get('path')!r}")
        data = path.read_bytes()
        if "content_digest" in pin and digest(data) != pin["content_digest"]:
            raise MemError(f"{pin['path']}: content does not match the pin's content_digest")
        if "object_oid" in pin and git_blob_oid(data) != pin["object_oid"]:
            raise MemError(f"{pin['path']}: content does not match the pin's object_oid")
        return data
    return resolve
