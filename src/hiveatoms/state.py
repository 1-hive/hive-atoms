# SPDX-License-Identifier: GPL-3.0-or-later
"""The state layer: the record's fold state as facts, and back (SPEC-atoms.md section 9).

Facts are ``(<kind>.<path> <subject> [<index>...] <value>)``; the hive's own fields have
no subject. Nulls, empty maps and empty lists are written, so reading back is exact."""

from __future__ import annotations

import hashlib
from collections.abc import Callable

from hiverecord.canonical import dumps

from .atoms import (
    EMPTY_LIST,
    EMPTY_MAP,
    ID_RULE,
    NULL,
    RESERVED,
    SYMBOL_RULE,
    Atom,
    Expr,
    Sym,
    Text,
    Withheld,
    fact,
    int_to_time,
    text,
    time_to_int,
)
from .mapping import Typer

CORE_COLLECTIONS = ("actors", "projects", "tasks", "exceptions")


class StateError(ValueError):
    pass


def pin_id(pin: dict) -> str:
    """``pin:`` + the first 16 hex digits of the sha256 of the pin's canonical JSON."""
    return "pin:" + hashlib.sha256(dumps(pin)).hexdigest()[:16]


def subject(kind: str, value: str) -> Sym:
    atom = f"{kind}:{value}"
    if not isinstance(value, str) or not ID_RULE.match(atom):
        raise StateError(f"entity id is not an id token: {atom!r}")
    return Sym(atom)


# --------------------------------------------------------------------------- encode
def encode_scalar(v, typ: str | None, level: str) -> Atom:
    """One leaf value. A value its declared type can't hold falls back as the SPEC says."""
    if isinstance(v, bool):
        return Sym("True" if v else "False")
    if isinstance(v, int):
        return v
    if not isinstance(v, str):
        raise StateError(f"not a JSON scalar: {v!r}")
    if typ is None:
        return text(v, "prose", level)
    if typ.startswith("text:"):
        return text(v, typ[5:], level)
    if typ.startswith("id:"):
        atom = f"{typ[3:]}:{v}"
        return Sym(atom) if ID_RULE.match(atom) else text(v, "prose", level)
    if typ in ("enum", "symbol"):
        return Sym(v) if SYMBOL_RULE.match(v) and v not in RESERVED else text(v, "label", level)
    if typ == "digest":
        return Sym(v) if ID_RULE.match(v) and ":" in v and SYMBOL_RULE.match(v.split(":", 1)[0]) \
            else text(v, "prose", level)
    if typ == "event":
        atom = f"event:{v}"
        return Sym(atom) if ID_RULE.match(atom) else text(v, "prose", level)
    if typ == "time":
        n = time_to_int(v)
        return n if n is not None else text(v, "label", level)
    return text(v, "prose", level)


class StateEncoder:
    def __init__(self, typer: Typer, level: str) -> None:
        self.typer = typer
        self.level = level
        self.pins: dict[str, dict] = {}
        self.lines: list[str] = []

    def emit(self, pred: str, subj: Sym | None, idx: list[int], value, typ_path: str,
             typ_of: Callable[[str], str | None]) -> None:
        typ = typ_of(typ_path)
        head = [subj] if subj is not None else []
        if value is None:
            self.lines.append(fact(pred, *head, *idx, Sym(NULL)))
        elif typ == "pin" and isinstance(value, dict):
            pid = pin_id(value)
            self.pins.setdefault(pid, value)
            self.lines.append(fact(pred, *head, *idx, Sym(pid)))
        elif typ == "request" and isinstance(value, dict):
            self.request(pred, head, idx, value)
        elif isinstance(value, dict):
            if not value:
                self.lines.append(fact(pred, *head, *idx, Sym(EMPTY_MAP)))
            for k in sorted(value):
                self.emit(f"{pred}.{k}", subj, idx, value[k], f"{typ_path}.{k}", typ_of)
        elif isinstance(value, list):
            if not value:
                self.lines.append(fact(pred, *head, *idx, Sym(EMPTY_LIST)))
            for i, x in enumerate(value):
                self.emit(pred, subj, [*idx, i], x, f"{typ_path}[]", typ_of)
        else:
            self.lines.append(fact(pred, *head, *idx, encode_scalar(value, typ, self.level)))

    def request(self, pred: str, head: list, idx: list[int], req: dict) -> None:
        """A request held in the state (a proposal's ``proposed``): its data is typed as
        the log types ``<type>.<path>``."""
        etype = req.get("type") if isinstance(req.get("type"), str) else ""
        subj = head[0] if head else None

        def typ_of(path: str) -> str | None:
            if path == "data" or path.startswith("data."):
                return self.typer.log(etype, path[5:]) if path != "data" else None
            return self.typer.request(path)

        if not req:
            self.lines.append(fact(pred, *head, *idx, Sym(EMPTY_MAP)))
        for k in sorted(req):
            self.emit(f"{pred}.{k}", subj, idx, req[k], k, typ_of)


def encode_state(state: dict, typer: Typer, level: str) -> list[str]:
    """The state layer's lines, in a fixed order: the hive, then each collection by
    kind, each entity by id, each field by path; then the pins, by pin id."""
    enc = StateEncoder(typer, level)
    hive = state.get("hive")
    if hive is None:
        enc.lines.append(fact("hive", Sym(NULL)))
    else:
        for k in sorted(hive):
            enc.emit(f"hive.{k}", None, [], hive[k], f"hive.{k}", typer.state)
    amap = typer.map
    for coll in sorted((c for c in state if c != "hive"), key=lambda c: (amap.kind_of(c), c)):
        kind = amap.kind_of(coll)
        for eid in sorted(state[coll]):
            entity = state[coll][eid]
            subj = subject(kind, eid)
            enc.lines.append(fact(kind, subj))
            for k in sorted(entity):
                if k == "id":
                    if entity[k] != eid:
                        raise StateError(f"{coll}/{eid}: id field {entity[k]!r} differs from its key")
                    continue
                enc.emit(f"{kind}.{k}", subj, [], entity[k], f"{kind}.{k}", typer.state)
    for pid in sorted(enc.pins):
        pin = enc.pins[pid]
        enc.lines.append(fact("pin", Sym(pid)))
        for k in sorted(pin):
            enc.emit(f"pin.{k}", Sym(pid), [], pin[k], f"pin.{k}", typer.state)
    return enc.lines


# --------------------------------------------------------------------------- read back
def decode_scalar(a: Atom, typ: str | None, pins: dict[str, dict] | None):
    if isinstance(a, int):
        return int_to_time(a) if typ == "time" else a
    if isinstance(a, Text):
        return a.value
    if isinstance(a, Withheld):
        return a
    if isinstance(a, Sym):
        n = a.name
        if n == NULL:
            return None
        if n == EMPTY_MAP:
            return {}
        if n == EMPTY_LIST:
            return []
        if n in ("True", "False"):
            return n == "True"
        if typ == "pin":
            if pins is None or n not in pins:
                raise StateError(f"unknown pin {n}")
            return pins[n]
        if typ and typ.startswith("id:"):
            prefix = typ[3:] + ":"
            if not n.startswith(prefix):
                raise StateError(f"{n} is not a {typ}")
            return n[len(prefix):]
        if typ == "event":
            if not n.startswith("event:"):
                raise StateError(f"{n} is not an event id")
            return n[6:]
        return n
    raise StateError(f"unexpected value {a!r}")


def _put(root: dict, keys: list, value) -> None:
    """Set ``value`` at a path of dict keys and list indexes, creating containers."""
    cur = root
    for i, k in enumerate(keys[:-1]):
        nxt = keys[i + 1]
        if isinstance(cur, list):
            while len(cur) <= k:
                cur.append(None)
            if cur[k] is None:
                cur[k] = [] if isinstance(nxt, int) else {}
            cur = cur[k]
        else:
            if k not in cur or cur[k] is None:
                cur[k] = [] if isinstance(nxt, int) else {}
            cur = cur[k]
    last = keys[-1]
    if isinstance(cur, list):
        while len(cur) <= last:
            cur.append(None)
        cur[last] = value
    else:
        cur[last] = value


class Shape:
    """Where a fact's value goes in the JSON state, and its declared type. List
    positions come from the map (and, inside a request's data, the log schemas); an
    index the map doesn't place belongs to the last field (an unmapped list)."""

    def __init__(self, typer: Typer) -> None:
        self.typer = typer

    def _is_list(self, ctx: str, path: str, etype: str) -> bool:
        t = self.typer
        if ctx == "state":
            keys = t.map.state
        elif ctx == "request":
            keys = t.map.request
        else:
            keys = {k[len(etype) + 1:] for k in t.map.log if k.startswith(etype + ".")}
            keys |= set(t._schema_fields(etype))
        return any(k.startswith(path + "[]") for k in keys)

    def resolve(self, root: str, parts: list[str], n_idx: int, etypes: dict[str, str]):
        """-> (key path with None for each index, declared type)."""
        ctx, path, etype = "state", root, ""
        keys: list = []
        left = n_idx
        for i, part in enumerate(parts):
            keys.append(part)
            if ctx == "state":
                path = f"{path}.{part}"
                if self.typer.state(path) == "request":
                    ctx, path = "request", ""
                    etype = etypes.get(".".join(parts[:i + 1]), "")
                    continue
            elif ctx == "request":
                path = f"{path}.{part}" if path else part
                if path == "data":
                    ctx, path = "data", ""
                    continue
            else:
                path = f"{path}.{part}" if path else part
            if left and (self._is_list(ctx, path, etype) or (i == len(parts) - 1)):
                keys.append(None)
                path += "[]"
                left -= 1
        if left:
            raise StateError(f"{root}.{'.'.join(parts)}: {left} unplaced list index(es)")
        if ctx == "state":
            typ = self.typer.state(path)
        elif ctx == "request":
            typ = self.typer.request(path)
        else:
            typ = self.typer.log(etype, path) if path else None
        return keys, typ


def read_state(forms: list[Atom], typer: Typer) -> dict:
    """The fold state from state-layer facts (the inverse of :func:`encode_state`)."""
    amap = typer.map
    kinds = {k: c for c, k in amap.entities.items()}
    shape = Shape(typer)
    facts = [f.items for f in forms if isinstance(f, Expr) and f.items and isinstance(f.items[0], Sym)]
    # a request's type types its data: find each request's type first
    etypes: dict[tuple, str] = {}
    for f in facts:
        parts = f[0].name.split(".")
        if len(parts) > 2 and parts[-1] == "type" and typer.state(".".join(parts[:-1])) == "request":
            etypes[(f[1].name, ".".join(parts[1:-1]))] = f[2].name if isinstance(f[2], Sym) else ""
    pins: dict[str, dict] = {}
    for f in facts:
        if f[0].name == "pin":
            pins[f[1].name] = {}
    for f in facts:
        p = f[0].name
        if p.startswith("pin."):
            keys, typ = shape.resolve("pin", p.split(".")[1:], len(f) - 3, {})
            _put(pins[f[1].name], _fill(keys, f[2:-1]), decode_scalar(f[-1], typ, None))
    state: dict = {"hive": {}}
    for c in CORE_COLLECTIONS:
        state[c] = {}
    for f in facts:
        p = f[0].name
        parts = p.split(".")
        if p == "pin" or parts[0] == "pin":
            continue
        if p == "hive":
            state["hive"] = None
            continue
        if parts[0] == "hive":
            keys, typ = shape.resolve("hive", parts[1:], len(f) - 2, {})
            _put(state["hive"], _fill(keys, f[1:-1]), decode_scalar(f[-1], typ, pins))
            continue
        kind = parts[0]
        subj = f[1].name
        if not subj.startswith(kind + ":"):
            raise StateError(f"{p}: subject {subj} is not a {kind}")
        eid = subj[len(kind) + 1:]
        ent = state.setdefault(kinds.get(kind, kind), {}).setdefault(eid, {"id": eid})
        if len(parts) == 1:
            continue
        et = {k[1]: v for k, v in etypes.items() if k[0] == subj}
        keys, typ = shape.resolve(kind, parts[1:], len(f) - 3, et)
        _put(ent, _fill(keys, f[2:-1]), decode_scalar(f[-1], typ, pins))
    return state


def _fill(keys: list, idx: tuple) -> list:
    it = iter(idx)
    return [next(it) if k is None else k for k in keys]
