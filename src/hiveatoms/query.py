# SPDX-License-Identifier: GPL-3.0-or-later
"""``query`` and ``ask``: a MeTTa expression, or a named query from ``lib/queries.metta``,
run on a tree in an engine (plan 2.4). The engine decides every answer; this module only
chooses the files, wraps the expression in ``collapse``, and sorts and prints the rows
(the portable subset has no ordering, SPEC-atoms 11.3)."""

from __future__ import annotations

import json
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .atoms import ID_RULE, Atom, Expr, ParseError, Sym, Text, Withheld, parse_all, render, time_to_int
from .build import read_manifest
from .engine import EngineError, evaluate

LAYERS = ("state", "log", "derived", "side", "mem")
DEFAULT_TIMEOUT = 20.0


class QueryError(ValueError):
    pass


@dataclass(frozen=True)
class Named:
    """A named query: its arguments' kinds, the layers it reads, what it answers."""
    args: tuple[str, ...]
    layers: tuple[str, ...]
    help: str
    row: str


NAMED: dict[str, Named] = {
    "board": Named((), ("state",), "open tasks by state with owner and review status (N1)",
                   "printed as `hive board`"),
    "task-history": Named(("task",), ("log",), "the task's events, in position order (N2)",
                          "(history <position> <event type> <actor>)"),
    "review-pairs": Named((), ("derived",), "each review with author model, reviewer model, verdict, round (N3)",
                          "(review-pair <task> <round> <result> <review> <author model> <reviewer model> <verdict>)"),
    "same-family-reviews": Named((), ("derived", "side"), "reviews whose author and reviewer models share a family (N3)",
                                 "(same-family <task> <round> <result> <review> <family> <author model> "
                                 "<reviewer model> <verdict>)"),
    "first-pass-by": Named(("month",), ("derived",), "tasks whose first result was first reviewed in MONTH, "
                           "and whether it passed (N3)", "(first-pass <task> True|False)"),
    "first-passes": Named((), ("derived",), "every task's first-pass verdict and the month it was decided",
                          "(first-pass <task> True|False <yyyymm>)"),
    "attempts-by-route": Named((), ("derived",), "attempts with route, tier, outcome, cost (N4)",
                               "(attempt-row <route> <attempt> <task> <tier> <outcome> <tokens>)"),
    "canary-lapsed": Named((), ("derived",), "routes decided on since the last table pin with no canary after it (N4)",
                           "(lapsed <route> <its last decision>)"),
    "stale-candidates": Named(("now",), ("state", "derived"), "owned tasks silent past their lease at NOW (N8)",
                              "(stale <task> <owner> <status> <stale after, us>)"),
    "unauthorised-approvals": Named((), ("log",), "approvals with no cause event on the record (plan 1.3)",
                                    "(unauthorised <position> <type> <actor> external|none)"),
    "standing": Named(("position",), ("derived",), "a result's standings, each with the position that made it so (N7)",
                      "(result-standing <result> <standing> <position>), (result-standing-now ...)"),
    "goal-spend": Named((), ("state",), "each goal's spend, from the fold",
                        "(goal-spent <goal> <tokens> <usd_micros>)"),
}


# --------------------------------------------------------------------------- arguments
def parse_arg(kind: str, raw: str) -> Atom:
    if kind == "task":
        atom = raw if raw.startswith("task:") else f"task:{raw}"
        if not ID_RULE.match(atom):
            raise QueryError(f"not a task id: {raw!r}")
        return Sym(atom)
    if kind == "month":
        m = re.match(r"^([0-9]{4})-?([0-9]{2})$", raw)
        if not m or not 1 <= int(m.group(2)) <= 12:
            raise QueryError(f"not a month (YYYY-MM): {raw!r}")
        return int(m.group(1)) * 100 + int(m.group(2))
    if kind == "now":
        if raw == "now":
            return time.time_ns() // 1000
        if re.match(r"^-?[0-9]+$", raw):
            return int(raw)
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as e:
            raise QueryError(f"not a time (now, RFC 3339 or microseconds): {raw!r}") from e
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return time_to_int(dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
    if kind == "position":
        if not re.match(r"^[0-9]+$", raw):
            raise QueryError(f"not a position: {raw!r}")
        return int(raw)
    raise QueryError(f"unknown argument kind {kind}")


def named_expr(name: str, args: list[str]) -> str:
    if name not in NAMED:
        raise QueryError(f"no named query {name!r}; `hive-atoms ask --list` lists them")
    q = NAMED[name]
    if len(args) != len(q.args):
        want = " ".join(a.upper() for a in q.args)
        raise QueryError(f"{name} takes {len(q.args)} argument(s): {name} {want}".rstrip())
    vals = [render(parse_arg(k, a)) for k, a in zip(q.args, args, strict=True)]
    return "(" + " ".join([name, *vals]) + ")"


# --------------------------------------------------------------------------- files
def resolve_tree(tree: str | Path, at: int | None) -> Path:
    """The tree, or its as-of tree ``at/<p>/`` (built by `hive-atoms at`, D2)."""
    tree = Path(tree)
    if at is None:
        return tree
    if read_manifest(tree)["head"] == at:
        return tree
    sub = tree / "at" / str(at)
    if not (sub / "manifest.json").is_file():
        raise QueryError(f"{tree}: no as-of tree at {at} (at/{at}/); build it with `hive-atoms at {at}`")
    return sub


def layer_files(manifest: dict, layers: tuple[str, ...] | list[str], *, required: bool = True) -> list[str]:
    files = []
    for layer in layers:
        if layer not in LAYERS:
            raise QueryError(f"unknown layer {layer!r} (one of {', '.join(LAYERS)})")
        got = manifest["layers"].get(layer) or []
        if not got and required:
            hint = " (the log layer is D2's: build the tree with `hive-atoms tail` or `at`)" if layer == "log" else \
                " (rebuild the tree from an export or a gateway: the derived layer needs the log)" \
                if layer in ("derived", "side") else ""
            raise QueryError(f"this tree has no {layer} layer{hint}")
        files += got
    return files


_POS_LINE = re.compile(rb"^\((\S+) (-?[0-9]+)[ )]")


def slice_log(tree: Path, manifest: dict, out: Path, *, task: str | None, goal: str | None) -> str:
    """The log layer cut to the events of one task or goal: a line filter over the
    position-sorted text (plan 2.3). Lines that aren't keyed by a position (pins) stay.
    (D2 owns slicing; this is the minimum ``query --task/--goal`` needs.)"""
    files = layer_files(manifest, ["log"])
    key = (b"ev-task", f"task:{task}".encode()) if task else (b"ev-goal", f"goal:{goal}".encode())
    data = b"".join((tree / f).read_bytes() for f in files)
    keep = set()
    for line in data.splitlines():
        parts = line[1:-1].split(b" ")
        if len(parts) == 3 and parts[0] == key[0] and parts[2] == key[1]:
            keep.add(parts[1])
    lines = []
    for line in data.splitlines(keepends=True):
        m = _POS_LINE.match(line)
        if m is None or m.group(2) in keep:
            lines.append(line)
    (out / "log").mkdir(parents=True, exist_ok=True)
    (out / "log" / "slice.metta").write_bytes(b"".join(lines))
    return "log/slice.metta"


# --------------------------------------------------------------------------- running
def strip_bang(expr: str) -> str:
    expr = expr.strip()
    return expr[1:].strip() if expr.startswith("!") else expr


def run_query(tree: str | Path, expr: str, *, layers: list[str] | tuple[str, ...] | None = None,
              at: int | None = None, task: str | None = None, goal: str | None = None,
              engine: str = "cetta", timeout: float = DEFAULT_TIMEOUT, required: bool = False) -> list[Atom]:
    """The rows ``expr`` gives on the tree, sorted. Every layer the tree has unless ``layers``."""
    root = resolve_tree(tree, at)
    m = read_manifest(root)
    want = list(layers) if layers else [x for x in LAYERS if m["layers"].get(x)]
    if task and goal:
        raise QueryError("give --task or --goal, not both")
    expression = strip_bang(expr)
    try:
        forms = parse_all(expression)
    except ParseError as e:
        raise QueryError(f"invalid expression: {e}") from e
    if len(forms) != 1:
        raise QueryError("give exactly one MeTTa expression")
    q = f"!(collapse {expression})"
    with tempfile.TemporaryDirectory() as tmp:
        files: list[str] = []
        base = root
        if task or goal:
            base = Path(tmp)
            for layer in want:
                if layer == "log":
                    files.append(slice_log(root, m, base, task=task, goal=goal))
                else:
                    for f in layer_files(m, [layer], required=required):
                        (base / f).parent.mkdir(parents=True, exist_ok=True)
                        (base / f).write_bytes((root / f).read_bytes())
                        files.append(f)
            for f in m["lib"]:
                (base / f).parent.mkdir(parents=True, exist_ok=True)
                (base / f).write_bytes((root / f).read_bytes())
        else:
            files = layer_files(m, want, required=required)
        results = evaluate(base, [*files, *m["lib"]], q, engine, timeout)
    if len(results) != 1 or not isinstance(results[0], Expr):
        raise QueryError(f"expected one collapsed list from the engine, got {len(results)} results")
    return sorted((normal(r) for r in results[0].items), key=sort_key)


def ask(tree: str | Path, name: str, args: list[str], **kw) -> list[Atom]:
    expr = named_expr(name, args)
    if name == "board":
        expr = "(board-row)"   # board itself already collapses; ask returns individual rows
    return run_query(tree, expr, layers=list(NAMED[name].layers), required=True, **kw)


# --------------------------------------------------------------------------- output
def normal(a: Atom) -> Atom:
    """Engines print booleans as ``true``/``false``; the tree writes ``True``/``False``."""
    if isinstance(a, Sym) and a.name in ("true", "false"):
        return Sym(a.name.capitalize())
    if isinstance(a, Expr):
        return Expr(tuple(normal(x) for x in a.items))
    return a


def sort_key(a: Atom):
    if isinstance(a, int) and not isinstance(a, bool):
        return (0, a, ())
    if isinstance(a, Expr):
        return (2, 0, tuple(sort_key(x) for x in a.items))
    return (1, 0, (render(a),))


def to_json(a: Atom):
    if isinstance(a, int):
        return a
    if isinstance(a, Sym):
        return {"True": True, "False": False}.get(a.name, a.name)
    if isinstance(a, Text):
        return a.value
    if isinstance(a, Withheld):
        return {"withheld": {"scheme": a.scheme, "hash": a.hash, "length": a.length}}
    if isinstance(a, Expr):
        return [to_json(x) for x in a.items]
    raise QueryError(f"not an atom: {a!r}")


def format_rows(rows: list[Atom], as_json: bool = False) -> str:
    if as_json:
        return "".join(json.dumps(to_json(r), ensure_ascii=False) + "\n" for r in rows)
    return "".join(render(r) + "\n" for r in rows)


__all__ = ["NAMED", "EngineError", "QueryError", "ask", "format_rows", "named_expr", "run_query"]
