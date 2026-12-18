# SPDX-License-Identifier: GPL-3.0-or-later
"""``board``: the rows ``lib/hive.metta`` computes, printed as ``hive board`` prints
them (hiverecord.projections.board). MeTTa decides which tasks and goals are open,
their owners, activity and marks; this module only orders, pads and truncates."""

from __future__ import annotations

import copy

from .atoms import Atom, Expr, Sym, Text, Withheld, text_hash

BOARD_ORDER = ("created", "assigned", "in_progress", "blocked", "in_review")


class BoardError(ValueError):
    pass


def bare(a: Atom) -> str:
    """An id without its kind prefix; other atoms as text."""
    if isinstance(a, Sym):
        n = a.name
        return n.split(":", 1)[1] if ":" in n else n
    if isinstance(a, Text):
        return a.value
    if isinstance(a, Withheld):
        return withheld_label(a.hash, a.length)
    if isinstance(a, int):
        return str(a)
    raise BoardError(f"unexpected atom {a!r}")


def withheld_label(h: str, length: int) -> str:
    """How a withheld title shows on the board."""
    return f"[{h}/{length}]"


def mark(a: Atom) -> str | None:
    if a == Sym("none"):
        return None
    if not isinstance(a, Expr) or not a.items or not isinstance(a.items[0], Sym):
        raise BoardError(f"unexpected mark {a!r}")
    head, args = a.items[0].name, a.items[1:]
    if head == "review":
        return f"review:{bare(args[0])}"
    if head == "reviewer":
        return f"reviewer:{bare(args[0])}"
    if head == "needs":
        return f"needs:{bare(args[0])}" + ("(answered)" if args[1] == Sym("answered") else "")
    if head == "escalated":
        return f"ESCALATED:{bare(args[0])}"
    if head == "reviews":
        return f"reviews:{bare(args[0])}"
    if head in ("exceptions", "violations"):
        return f"{head}:{args[0]}"
    raise BoardError(f"unknown mark {head}")


def rows_of(results: list[Atom]) -> list[Expr]:
    """The engine printed one collapsed list for ``!(board)``."""
    if len(results) != 1 or not isinstance(results[0], Expr):
        raise BoardError(f"expected one list of rows, got {len(results)} results")
    rows = list(results[0].items)
    for r in rows:
        if not isinstance(r, Expr) or not r.items or not isinstance(r.items[0], Sym):
            raise BoardError(f"not a board row: {r!r}")
    return rows


def format_board(rows: list[Expr]) -> str:
    hive = [r for r in rows if r.items[0] == Sym("board-hive")]
    goals = [r for r in rows if r.items[0] == Sym("board-goal")]
    tasks = [r for r in rows if r.items[0] == Sym("board-task")]
    if len(hive) > 1:
        raise BoardError("more than one hive row")
    if hive:
        _, h, head, mode, profile = hive[0].items
        lines = [f"hive {bare(h)}  head {head}  mode {bare(mode)}  profile {bare(profile)}"]
    else:
        lines = ["hive None  head 0  mode None  profile None"]
    if goals:
        lines += ["", "GOALS"]
        for _, g, status, title, esc in (r.items for r in sorted(goals, key=lambda r: bare(r.items[1]))):
            e = f"  {mark(esc)}" if mark(esc) else ""
            lines.append(f"  {bare(g):<24} {bare(status):<10} {bare(title)}{e}")
    for status in BOARD_ORDER:
        group = sorted((r for r in tasks if bare(r.items[1]) == status), key=lambda r: bare(r.items[2]))
        if not group:
            continue
        lines += ["", status.upper()]
        for r in group:
            _, _s, t, owner, pos, title, *marks = r.items
            ms = [m for m in (mark(x) for x in marks) if m]
            own = "-" if owner == Sym("null") else bare(owner)
            lines.append(f"  {bare(t):<24} {own:<16} @{pos:<6} {bare(title)[:50]}  {' '.join(ms)}".rstrip())
    return "\n".join(lines) + "\n"


def redacted_state(state: dict, level: str) -> dict:
    """The fold state with titles as the board shows them at ``level`` (for comparing
    a board built below level ``labels`` with ``hive board``)."""
    if level != "none":
        return state
    s = copy.deepcopy(state)
    for coll in ("tasks", "goals"):
        for e in (s.get(coll) or {}).values():
            if isinstance(e.get("title"), str):
                e["title"] = withheld_label(text_hash(e["title"]), len(e["title"]))
    return s
