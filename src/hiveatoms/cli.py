# SPDX-License-Identifier: GPL-3.0-or-later
"""``hive-atoms``: build the atom tree and render the board from it (SPEC-atoms.md)."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .atoms import LEVELS

ENV_HELP = """environment (build --live; reads only: GET /v1/state, /v1/events, /v1/health):
  HIVE_URL        gateway URL: http://127.0.0.1:8470 or unix:///path/to/gateway.sock
  HIVE_ID         hive id
  HIVE_KEY_FILE   a key to sign reads with (the projector's own, class instrument)
  HIVE_ATOMS_TREE default tree for `board` and `check`
"""


def _tree(args) -> str:
    tree = args.tree or os.environ.get("HIVE_ATOMS_TREE")
    if not tree:
        raise SystemExit("hive-atoms: give --tree DIR (or set HIVE_ATOMS_TREE)")
    return tree


def cmd_build(args) -> None:
    from .build import build, from_export, from_live
    from .mapping import AtomsMap
    if bool(args.from_export) == bool(args.live):
        raise SystemExit("hive-atoms build: give exactly one of --from-export FILE and --live")
    if args.from_export:
        if not args.policy and not args.registry:
            raise SystemExit("hive-atoms build --from-export: give --policy DIR (repeatable) or --registry FILE")
        src = from_export(args.from_export, args.policy or [], at=args.at, registry=args.registry, cache=args.cache)
    else:
        src = from_live(at=args.at, policy_dirs=args.policy, registry=args.registry, cache=args.cache)
    m = build(src, args.out, level=args.text_level, amap=AtomsMap(args.map) if args.map else None)
    print(f"{args.out}: {m['hive']} at {m['head']}, {m['facts']['state']} state facts, text level {m['text_level']}")


def cmd_board(args) -> None:
    from .board import format_board, rows_of
    from .build import read_manifest
    from .engine import evaluate
    tree = _tree(args)
    m = read_manifest(tree)
    results = evaluate(tree, [*m["layers"]["state"], *m["lib"]], "!(board)", args.engine, args.timeout)
    sys.stdout.write(format_board(rows_of(results)))


def cmd_check(args) -> None:
    from .build import check_tree
    problems = check_tree(_tree(args))
    for p in problems:
        print(p)
    if problems:
        raise SystemExit(1)
    print("ok: every file matches the manifest and every line is one balanced form")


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
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("board", help="run lib/hive.metta's board in an engine container; print it as `hive board`")
    s.add_argument("--tree", metavar="DIR")
    s.add_argument("--engine", choices=["cetta", "petta", "petta-1.0.4", "petta-1.1.0"], default="cetta")
    s.add_argument("--timeout", type=float, default=60.0, metavar="SECONDS")
    s.set_defaults(fn=cmd_board)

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
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (BuildError, EngineError, BoardError) as e:
        raise SystemExit(f"hive-atoms: {e}") from None


if __name__ == "__main__":
    main()
