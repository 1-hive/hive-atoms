# SPDX-License-Identifier: GPL-3.0-or-later
"""The board rendered from the atoms equals `hive board` (plan D1 acceptance 1), on
CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0, in rootless Podman."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import expected_state, image_ok

from hiveatoms.board import format_board, redacted_state, rows_of
from hiveatoms.build import LIB_FILE, STATE_FILE, build, export_sources, from_export
from hiveatoms.engine import ENGINES, EngineError, evaluate_many, native_bin
from hiveatoms.fixtures import fixture_path, fixtures, last_position, policy_dir, positions

pytestmark = pytest.mark.engine
CASES = [(n, p) for n in fixtures() for p in positions(n)]
ENGINE_NAMES = ["cetta", "petta-1.0.4", "petta-1.1.0"]


def need(engine: str) -> None:
    if not native_bin(engine) and not image_ok(ENGINES[engine].image):
        pytest.skip(f"no image {ENGINES[engine].image} (d0/images/build.sh)")


def hive_board(name: str, pos: int) -> str:
    """`hive fold --at P --board`: the record CLI's board for an exported log."""
    return subprocess.run([sys.executable, "-m", "hiverecord.cli", "fold", str(fixture_path(name) / "log.jsonl"), "--policy", str(policy_dir()),
                           "--at", str(pos), "--board"], capture_output=True, text=True, check=True).stdout


def build_trees(root: Path, cases, level: str) -> dict[str, tuple]:
    trees = {}
    for name, pos in cases:
        key = f"{name.replace('/', '_')}@{pos}"
        build(from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], at=pos), root / key,
              level=level)
        trees[key] = (name, pos)
    return trees


def boards(root: Path, trees: dict, engine: str) -> dict[str, str]:
    res = evaluate_many(root, sorted(trees), [STATE_FILE, LIB_FILE], "!(board)", engine)
    out = {}
    for k, r in res.items():
        if isinstance(r, EngineError):
            out[k] = f"ERROR {r}"
        else:
            out[k] = format_board(rows_of(r))
    return out


@pytest.fixture(scope="module")
def snapshot_trees(tmp_path_factory):
    root = tmp_path_factory.mktemp("snapshots")
    return root, build_trees(root, CASES, "all")


@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_board_at_every_fixture_snapshot(snapshot_trees, engine):
    need(engine)
    root, trees = snapshot_trees
    got = boards(root, trees, engine)
    bad = [k for k, (n, p) in trees.items() if got[k] != hive_board(n, p)]
    assert not bad, f"{len(bad)} of {len(trees)} boards differ, e.g. {bad[0]}:\n{got[bad[0]]}"
    assert len(trees) == 51


def test_board_at_every_position_of_every_fixture(tmp_path):
    """All positions, not only the snapshots, so every mark shows up somewhere. CeTTa only."""
    need("cetta")
    from hiverecord import projections
    trees, want = {}, {}
    for name in fixtures():
        for pos, src in enumerate(export_sources(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())]), 1):
            key = f"{name.replace('/', '_')}@{pos}"
            build(src, tmp_path / key, level="all")
            trees[key] = (name, pos)
            want[key] = projections.board(src.state)
    got = boards(tmp_path, trees, "cetta")
    bad = [k for k in trees if got[k] != want[k]]
    assert not bad, f"{len(bad)} of {len(trees)} differ, e.g. {bad[0]}:\n{got[bad[0]]}"
    assert len(trees) == sum(last_position(n) for n in fixtures())
    marks = "".join(got.values())
    for m in ("review:passed", "reviewer:", "review:unassigned", "needs:", "(answered)",
              "ESCALATED:", "reviews:", "exceptions:", "violations:", "GOALS"):
        assert m in marks, f"no fixture position shows {m}"


def test_board_at_level_none(tmp_path):
    """Below level labels the titles are withheld; everything else on the board is the same."""
    need("cetta")
    trees = build_trees(tmp_path, CASES, "none")
    got = boards(tmp_path, trees, "cetta")
    from hiverecord import projections
    bad = [k for k, (n, p) in trees.items()
           if got[k] != projections.board(redacted_state(expected_state(n, p), "none"))]
    assert not bad, f"{bad[0]}:\n{got[bad[0]]}"


TRICKY = ['back\\slash', 'a literal \\n and \\\\ pair', 'tab\there', 'new\nline', 'cr\rhere', 'say "hi"',
          'paren ) ( ; semi', 'émoji 🐝 and ü', '  leading spaces', 'x' * 80, "apos ' x", 'ctl\x01x']


@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_board_with_tricky_titles(tmp_path, engine):
    """Titles that stress string writing and engine output: equal to `hive board` of the
    same state with its text normalized (SPEC-atoms 8.4)."""
    need(engine)
    from hiverecord import projections

    from hiveatoms.agree import normalized
    from hiveatoms.build import Source
    state = expected_state("1-hive/reassign-restart", 26)
    open_tasks = sorted(t for t, v in state["tasks"].items() if v["status"] != "done")
    trees, want = {}, {}
    for i, title in enumerate(TRICKY):
        s = json.loads(json.dumps(state))
        for t in open_tasks:
            s["tasks"][t]["title"] = title + t
        for g in s.get("goals", {}).values():
            g["title"] = "goal " + title
        build(Source(s, {"from": "test"}), tmp_path / f"t{i}", level="all")
        trees[f"t{i}"] = (None, None)
        want[f"t{i}"] = projections.board(normalized(s))
    got = boards(tmp_path, trees, engine)
    bad = [k for k in trees if got[k] != want[k]]
    assert not bad, f"{bad}: {got[bad[0]]!r} != {want[bad[0]]!r}"
