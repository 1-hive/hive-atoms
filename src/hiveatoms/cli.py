# SPDX-License-Identifier: GPL-3.0-or-later
"""``hive-atoms``: build the atom tree and render the board from it (SPEC-atoms.md)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .atoms import LEVELS

ENV_HELP = """environment (build --live; reads only: GET /v1/state, /v1/events, /v1/health):
  HIVE_URL        gateway URL: http://127.0.0.1:8470 or unix:///path/to/gateway.sock
  HIVE_ID         hive id
  HIVE_KEY_FILE   a key to sign reads with (the projector's own, class instrument)
  HIVE_ATOMS_TREE default tree for `board`, `query`, `ask` and `check`
"""


def _tree(args) -> str:
    tree = args.tree or os.environ.get("HIVE_ATOMS_TREE")
    if not tree:
        raise SystemExit("hive-atoms: give --tree DIR (or set HIVE_ATOMS_TREE)")
    return tree


def cmd_build(args) -> None:
    from .build import build, build_tree_from_export, build_tree_from_live, from_export, from_live
    from .mapping import AtomsMap
    if bool(args.from_export) == bool(args.live):
        raise SystemExit("hive-atoms build: give exactly one of --from-export FILE and --live")
    amap = AtomsMap(args.map) if args.map else None
    if args.from_export and not args.policy and not args.registry:
        raise SystemExit("hive-atoms build --from-export: give --policy DIR (repeatable) or --registry FILE")
    if args.log:
        if args.from_export:
            m = build_tree_from_export(args.from_export, args.policy or [], args.out, at=args.at,
                                       level=args.text_level, amap=amap, registry=args.registry, cache=args.cache)
        else:
            m = build_tree_from_live(args.out, at=args.at, level=args.text_level, amap=amap,
                                     policy_dirs=args.policy, registry=args.registry, cache=args.cache)
    else:
        if args.from_export:
            src = from_export(args.from_export, args.policy or [], at=args.at, registry=args.registry, cache=args.cache)
        else:
            src = from_live(at=args.at, policy_dirs=args.policy, registry=args.registry, cache=args.cache)
        m = build(src, args.out, level=args.text_level, amap=amap)
    print(f"{args.out}: {m['hive']} at {m['head']}, {m['facts']['state']} state facts, "
         f"{m['facts']['log']} log facts, text level {m['text_level']}")


def cmd_at(args) -> None:
    from .build import build_tree_from_export, build_tree_from_live, client_from_env, event_at
    from .mapping import AtomsMap
    if bool(args.from_export) == bool(args.live):
        raise SystemExit("hive-atoms at: give exactly one of --from-export FILE and --live")
    amap = AtomsMap(args.map) if args.map else None
    pos = args.position
    if args.basis_of is not None:
        if pos is not None:
            raise SystemExit("hive-atoms at: give a position or --basis-of, not both")
        if args.from_export:
            from hiverecord.canonical import loads
            target = None
            for raw in Path(args.from_export).read_bytes().splitlines():
                if raw.strip() and loads(raw)["position"] == args.basis_of:
                    target = loads(raw)
                    break
            if target is None:
                raise SystemExit(f"hive-atoms at: no event at position {args.basis_of}")
            pos = target["basis"]
        else:
            pos = event_at(client_from_env(), args.basis_of)["basis"]
    elif pos is None:
        raise SystemExit("hive-atoms at: give a position, or --basis-of POSITION")
    if args.from_export:
        if not args.policy and not args.registry:
            raise SystemExit("hive-atoms at --from-export: give --policy DIR (repeatable) or --registry FILE")
        m = build_tree_from_export(args.from_export, args.policy or [], args.out, at=pos,
                                   level=args.text_level, amap=amap, registry=args.registry, cache=args.cache)
    else:
        m = build_tree_from_live(args.out, at=pos, level=args.text_level, amap=amap,
                                 policy_dirs=args.policy, registry=args.registry, cache=args.cache)
    print(f"{args.out}: at {pos}, {m['facts']['state']} state facts, {m['facts']['log']} log facts")


def cmd_tail(args) -> None:
    from .build import tail_once
    from .mapping import AtomsMap
    m = tail_once(args.tree, level=args.text_level, amap=AtomsMap(args.map) if args.map else None,
                 policy_dirs=args.policy, registry=args.registry, cache=args.cache)
    print(f"{args.tree}: now at {m['head']}, {m['facts']['log']} new log facts this update")


def cmd_follow(args) -> None:
    from .feed import follow, read_feed
    path = Path(_tree(args)) / "feed" / "events.jsonl"
    entries = read_feed(path, types=args.types, tasks=args.tasks, from_pos=args.from_pos) if args.once else \
        follow(path, types=args.types, tasks=args.tasks, from_pos=args.from_pos)
    for e in entries:
        print(json.dumps(e, sort_keys=True, ensure_ascii=False))
        sys.stdout.flush()


def cmd_replay_feed(args) -> None:
    from .replay import replay_lines
    for line in replay_lines(_tree(args), from_pos=args.from_pos, to_pos=args.to_pos, types=args.types,
                             tasks=args.tasks, pace=args.pace):
        print(line)
        sys.stdout.flush()


def cmd_mem(args) -> None:
    from hiverecord.canonical import loads

    from .build import build_mem_tree
    from .mapping import AtomsMap
    from .mem import directory_resolver
    events = [loads(raw) for raw in Path(args.events).read_bytes().splitlines() if raw.strip()]
    m = build_mem_tree(events, directory_resolver(args.files), args.out, level=args.text_level,
                       amap=AtomsMap(args.map) if args.map else None)
    print(f"{args.out}: mem layer of {m['hive']} at {m['head']}, {m['facts']['mem']} facts, "
          f"text level {m['text_level']}")


def cmd_slice(args) -> None:
    from .build import read_manifest
    from .log import slice_lines
    tree = Path(_tree(args))
    m = read_manifest(tree)
    lines: list[str] = []
    for f in m["layers"]["log"]:
        lines += (tree / f).read_text("utf-8").splitlines()
    sliced = slice_lines(lines, task=args.task, goal=args.goal, after=args.after, before=args.before, cap=args.cap)
    text_out = "\n".join(sliced) + ("\n" if sliced else "")
    if args.out:
        Path(args.out).write_text(text_out)
    else:
        sys.stdout.write(text_out)


def cmd_board(args) -> None:
    from .board import format_board, rows_of
    from .build import read_manifest
    from .engine import evaluate
    tree = _tree(args)
    m = read_manifest(tree)
    results = evaluate(tree, [*m["layers"]["state"], *m["lib"]], "!(board)", args.engine, args.timeout)
    sys.stdout.write(format_board(rows_of(results)))


def cmd_query(args) -> None:
    from .query import format_rows, run_query
    layers = args.layers.split(",") if args.layers else None
    rows = run_query(_tree(args), args.expr, layers=layers, at=args.at, task=args.task, goal=args.goal,
                     engine=args.engine, timeout=args.timeout, required=bool(layers))
    sys.stdout.write(format_rows(rows, args.json))


def cmd_ask(args) -> None:
    from .query import NAMED, ask, format_rows
    if args.list or not args.name:
        for name, q in NAMED.items():
            print(f"{name} {' '.join(a.upper() for a in q.args)}".rstrip().ljust(30), q.help)
            print(" " * 30, "->", q.row)
        return
    if args.name == "board":
        if args.args:
            raise SystemExit("hive-atoms ask board: takes no arguments")
        if not args.json:
            args.tree = str(_at_tree(args))
            return cmd_board(args)
    rows = ask(_tree(args), args.name, args.args, at=args.at, engine=args.engine, timeout=args.timeout)
    sys.stdout.write(format_rows(rows, args.json))


def _at_tree(args):
    from .query import resolve_tree
    return resolve_tree(_tree(args), args.at)


def cmd_check(args) -> None:
    from .build import check_tree
    problems = check_tree(_tree(args))
    for p in problems:
        print(p)
    if problems:
        raise SystemExit(1)
    print("ok: every file matches the manifest and its declared format")


def cmd_read_state(args) -> None:
    from .build import read_back
    sys.stdout.write(json.dumps(read_back(_tree(args)), indent=2, sort_keys=True, ensure_ascii=False,
                                default=lambda w: {"withheld": [w.scheme, w.hash, w.length]}) + "\n")


def cmd_coverage(args) -> None:
    from .coverage import uncovered
    gaps = uncovered(args.policy_root, states=args.state or [])
    for g in gaps:
        print(g)
    if gaps:
        raise SystemExit(1)
    print("ok: atoms-map.json covers every field")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hive-atoms", description="The hive record as MeTTa atoms (One Hive R3).",
                                epilog=ENV_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"hiveatoms {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("build", help="write a tree: the state layer at one position, the library, the manifest")
    s.add_argument("--from-export", metavar="FILE", help="a `hive export` JSONL log, folded with hiverecord's engine")
    s.add_argument("--live", action="store_true", help="read GET /v1/state from the gateway in HIVE_URL")
    s.add_argument("--policy", action="append", metavar="DIR",
                   help="a policy tree the log pins (repeatable); with --live, to type event data")
    s.add_argument("--registry", metavar="FILE", help="hivepin registry: materialize other pinned trees (offline)")
    s.add_argument("--cache", metavar="DIR", help="where materialized trees go (default ~/.cache/hive-atoms)")
    s.add_argument("--at", type=int, help="the position (default: the head)")
    s.add_argument("--out", required=True, metavar="DIR")
    s.add_argument("--text-level", choices=list(LEVELS), default="none",
                   help="which text classes are written as text (default: none)")
    s.add_argument("--map", metavar="FILE", help="atoms-map.json (default: the packaged one)")
    s.add_argument("--log", action="store_true", help="also build the log layer, from position 1 (D2, SPEC 13)")
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("at", help="a read-only snapshot tree at a past position, or at an event's basis (D2, plan 2.3)")
    s.add_argument("position", type=int, nargs="?", help="the position (or give --basis-of instead)")
    s.add_argument("--basis-of", type=int, metavar="POSITION", help="build at that event's own basis")
    s.add_argument("--from-export", metavar="FILE")
    s.add_argument("--live", action="store_true")
    s.add_argument("--policy", action="append", metavar="DIR")
    s.add_argument("--registry", metavar="FILE")
    s.add_argument("--cache", metavar="DIR")
    s.add_argument("--out", required=True, metavar="DIR")
    s.add_argument("--text-level", choices=list(LEVELS), default="none")
    s.add_argument("--map", metavar="FILE")
    s.set_defaults(fn=cmd_at)

    s = sub.add_parser("tail", help="one incremental update of a live tree from the gateway (D2; run repeatedly)")
    s.add_argument("--tree", required=True, metavar="DIR")
    s.add_argument("--policy", action="append", metavar="DIR")
    s.add_argument("--registry", metavar="FILE")
    s.add_argument("--cache", metavar="DIR")
    s.add_argument("--text-level", choices=list(LEVELS), help="default: the tree's own, or none for a first build")
    s.add_argument("--map", metavar="FILE")
    s.set_defaults(fn=cmd_tail)

    s = sub.add_parser("follow", help="print new feed/events.jsonl entries, filtered (plan 2.5)")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--types", action="append", metavar="TYPE")
    s.add_argument("--tasks", action="append", metavar="TASK")
    s.add_argument("--from", dest="from_pos", type=int, metavar="POSITION")
    s.add_argument("--once", action="store_true", help="print what's there now and exit, no poll loop")
    s.set_defaults(fn=cmd_follow)

    s = sub.add_parser("replay-feed", help="the feed from history: positions A..B of the log layer as feed lines "
                       "(D5, for R9's shadow inputs)",
                       description="Prints the tree's log layer from --from to --to as feed/events.jsonl lines "
                                   "({position, type, task, facts}), at the tree's text level. Deterministic: "
                                   "--pace changes only when a line is printed.")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--from", dest="from_pos", type=int, default=1, metavar="A", help="first position (default 1)")
    s.add_argument("--to", dest="to_pos", type=int, metavar="B", help="last position (default: the tree's head)")
    s.add_argument("--types", action="append", metavar="TYPE")
    s.add_argument("--tasks", action="append", metavar="TASK")
    s.add_argument("--pace", type=float, metavar="X",
                   help="wait between lines for the recorded time between events / X (default: no wait)")
    s.set_defaults(fn=cmd_replay_feed)

    s = sub.add_parser("mem", help="fold a journal of memory.* events into a mem-only tree (D5, the R10 hook; "
                       "no record holds memory events before R10)")
    s.add_argument("--events", required=True, metavar="FILE", help="memory.* events, one JSON per line")
    s.add_argument("--files", required=True, metavar="DIR", help="the files they pin, by pin path")
    s.add_argument("--out", required=True, metavar="DIR")
    s.add_argument("--text-level", choices=list(LEVELS), default="none")
    s.add_argument("--map", metavar="FILE")
    s.set_defaults(fn=cmd_mem)

    s = sub.add_parser("slice", help="a line filter over the log layer's position-sorted text (plan 2.3)")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--task", metavar="ID")
    s.add_argument("--goal", metavar="ID")
    s.add_argument("--after", type=int, metavar="POSITION")
    s.add_argument("--before", type=int, metavar="POSITION")
    s.add_argument("--cap", type=int, metavar="N", default=100_000,
                   help="raise if the slice would hold more than N facts (default: D0's PeTTa-safe 100000)")
    s.add_argument("--out", metavar="FILE")
    s.set_defaults(fn=cmd_slice)

    s = sub.add_parser("board", help="run lib/hive.metta's board in an engine container; print it as `hive board`")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--engine", choices=["cetta", "petta", "petta-1.0.4", "petta-1.1.0"], default="cetta")
    s.add_argument("--timeout", type=float, default=60.0, metavar="SECONDS")
    s.set_defaults(fn=cmd_board)

    engines = ["cetta", "petta", "petta-1.0.4", "petta-1.1.0"]
    s = sub.add_parser("query", help="run a MeTTa expression on a tree; one result per line, sorted",
                       description="Runs `!(collapse EXPR)` on the tree's layers and the rule library. "
                                   "Rows are printed one per line, sorted (the engine's order is not kept).")
    s.add_argument("expr", metavar="EXPR", help="a MeTTa expression, e.g. '(match &self (task.status $t done) $t)'")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--at", type=int, metavar="P", help="use the as-of tree at/<P>/ (built by `hive-atoms at`, D2)")
    s.add_argument("--task", metavar="T", help="cut the log layer to task T's events")
    s.add_argument("--goal", metavar="G", help="cut the log layer to goal G's events")
    s.add_argument("--layers", metavar="L,...", help="layers to load: state,log,derived,side,mem (default: all present)")
    s.add_argument("--engine", choices=engines, default="cetta")
    s.add_argument("--timeout", type=float, default=20.0, metavar="SECONDS")
    s.add_argument("--json", action="store_true", help="one JSON value per line")
    s.set_defaults(fn=cmd_query)

    s = sub.add_parser("ask", help="run a named query from lib/queries.metta (--list lists them)")
    s.add_argument("name", nargs="?", metavar="NAME")
    s.add_argument("args", nargs="*", metavar="ARG")
    s.add_argument("--list", action="store_true", help="list the named queries and their rows")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--at", type=int, metavar="P", help="use the as-of tree at/<P>/ (D2)")
    s.add_argument("--engine", choices=engines, default="cetta")
    s.add_argument("--timeout", type=float, default=20.0, metavar="SECONDS")
    s.add_argument("--json", action="store_true", help="one JSON value per line")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("check", help="check a tree's files against its manifest and the line rules")
    s.add_argument("--tree", metavar="DIR")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("read-state", help="the fold state read back from a tree (JSON)")
    s.add_argument("--tree", metavar="DIR")
    s.set_defaults(fn=cmd_read_state)

    s = sub.add_parser("coverage", help="list every field atoms-map.json doesn't cover")
    s.add_argument("--policy-root", metavar="DIR", help="a policy tree (default: the hive-record checkout's)")
    s.add_argument("--state", action="append", metavar="FILE", help="also check a state JSON's fields (repeatable)")
    s.set_defaults(fn=cmd_coverage)
    return p


def main(argv: list[str] | None = None) -> None:
    from .board import BoardError
    from .build import BuildError
    from .engine import EngineError
    from .query import QueryError
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (BuildError, EngineError, BoardError, QueryError, ValueError) as e:
        raise SystemExit(f"hive-atoms: {e}") from None


if __name__ == "__main__":
    main()
