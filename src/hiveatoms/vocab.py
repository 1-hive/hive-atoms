# SPDX-License-Identifier: GPL-3.0-or-later
"""The record vocabulary: every predicate the generator can write in the record layers
(state, log, derived, side) and every symbol the rule libraries use as a head (D5).

The ``mem`` layer's negative test asserts each of these through the memory path and
shows none comes out as a bare fact; R10's claim-integrity pass can use the same set.
It is collected from the generator, never hand-listed, from four sources:

- ``schema``: every event-data field path of the three profiles' policy trees (the
  universe ``hive-atoms coverage`` checks), as ``<type>.<path>`` and every prefix of it
  (an empty object or list is written at its prefix);
- ``map``: every state and request field path ``atoms-map.json`` names, the entity
  kinds and their prefixes;
- ``source``: every predicate-shaped string literal in the generator modules
  (envelope, pin, derived and side names), with ``attempt.cost.<dim>`` expanded;
- ``library``: every head symbol of every expression in ``lib/*.metta``;

plus ``emitted``: the heads of every line of the record layers (and feed facts) of
any trees the caller passes, so what was really written is in the set too."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable
from pathlib import Path

from .atoms import PREDICATE_RULE, Expr, Sym, parse_all
from .mapping import AtomsMap

RECORD_LAYERS = ("state", "log", "derived", "side")
GENERATOR_MODULES = ("state.py", "log.py", "derived.py")
_HEAD = re.compile(r"^\(([^\s()\"]+)")


def _prefixes(path: str) -> set[str]:
    parts = path.replace("[]", "").split(".")
    return {".".join(parts[:i]) for i in range(1, len(parts) + 1)}


def schema_predicates(policy_root: str | Path | None = None, amap: AtomsMap | None = None) -> set[str]:
    from .coverage import default_policy_root, log_gaps
    amap = amap or AtomsMap()
    _, seen = log_gaps(amap, Path(policy_root) if policy_root else default_policy_root())
    out: set[str] = set()
    for path in seen:
        out |= _prefixes(path)
    return out


def map_predicates(amap: AtomsMap | None = None, data_paths: Iterable[str] = ()) -> set[str]:
    """The map's field paths. A request held in the state or in event data (type
    ``request``) is written under its field's name with the request's own fields, and
    its ``data`` typed as any event's data (SPEC 7.6), so each request root gets every
    request path and every ``data_paths`` suffix; a ``refused`` root gets its ``type``
    and ``task`` (SPEC 13)."""
    amap = amap or AtomsMap()
    raw = amap.raw
    out: set[str] = set(raw["entities"].values()) | {"hive", "pin"}

    def paths(section, group_names=("ids", "text", "types")) -> Iterable[tuple[str, str]]:
        for group in group_names:
            for typ, fields in (section.get(group) or {}).items():
                for f in fields:
                    yield typ, f

    for _, p in paths(raw["state"]):
        out |= _prefixes(p)
    request_roots = {"proposal.proposed"}
    for typ, p in paths(raw["log"]):
        out |= _prefixes(p)
        if typ == "request":
            request_roots.add(p.replace("[]", ""))
        if typ == "refused":
            out |= {f"{p}.type", f"{p}.task"}
    data_suffixes = {".".join(d.replace("[]", "").split(".")[2:]) for d in data_paths}
    for root in request_roots:
        for _, p in paths(raw["request"]):
            out |= {f"{root}.{x}" for x in _prefixes(p)}
        out |= {f"{root}.data.{x}" for d in data_suffixes if d for x in _prefixes(d)}
    return out


def source_predicates() -> set[str]:
    """Predicate-shaped string literals of the generator modules. A superset (it also
    holds words like ``state``): harmless here, where more is a stronger test."""
    here = Path(__file__).resolve().parent
    out: set[str] = set()
    for name in GENERATOR_MODULES:
        tree = ast.parse((here / name).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and PREDICATE_RULE.match(node.value):
                out.add(node.value)
    from .derived import COST_DIMS
    out |= {f"attempt.cost.{d}" for d in COST_DIMS}
    return out


def library_heads(lib_files: Iterable[str | Path] | None = None) -> set[str]:
    from .build import LIB_FILES, lib_path
    files = [Path(f) for f in lib_files] if lib_files is not None else [lib_path(n) for n in LIB_FILES]
    out: set[str] = set()

    def walk(a) -> None:
        if isinstance(a, Expr):
            if a.items and isinstance(a.items[0], Sym) and not a.items[0].name.startswith("$"):
                out.add(a.items[0].name)
            for x in a.items:
                walk(x)

    for f in files:
        for form in parse_all(f.read_text("utf-8")):
            walk(form)
    return out


def emitted_predicates(tree: str | Path) -> set[str]:
    """Heads of every line of a tree's record layers, and of its feed's facts."""
    tree = Path(tree)
    m = json.loads((tree / "manifest.json").read_text())
    out: set[str] = set()
    for layer in RECORD_LAYERS:
        for f in m["layers"].get(layer) or []:
            for line in (tree / f).read_text("utf-8").splitlines():
                h = _HEAD.match(line)
                if h:
                    out.add(h.group(1))
    feed = tree / "feed" / "events.jsonl"
    if feed.is_file():
        for line in feed.read_text("utf-8").splitlines():
            for fact in json.loads(line)["facts"]:
                h = _HEAD.match(fact)
                if h:
                    out.add(h.group(1))
    return out


def record_vocabulary(trees: Iterable[str | Path] = (), policy_root: str | Path | None = None) -> dict[str, set[str]]:
    """Every source's set; ``all`` is their union."""
    amap = AtomsMap()
    schema = schema_predicates(policy_root, amap)
    v = {"schema": schema, "map": map_predicates(amap, schema),
         "source": source_predicates(), "library": library_heads(), "emitted": set()}
    for t in trees:
        v["emitted"] |= emitted_predicates(t)
    v["all"] = set().union(*v.values())
    return v
