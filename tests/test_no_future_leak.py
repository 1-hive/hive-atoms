# SPDX-License-Identifier: GPL-3.0-or-later
"""The no-future-leak test (D5, plan 2.9, SPEC-atoms 10.4): an as-of tree at p (every
layer: state, log, derived, side, the feed and the manifest) holds no position, time,
id, text or derived value from after p.

- Every position of every hive-record fixture, at text levels ``none`` and ``all``.
- Opt in, any export by path (kept outside the repository), at 20 positions spread
  over its log::

    HIVE_ATOMS_LEAK_EXPORT=/private/1-hive.jsonl uv run pytest -rs tests/test_no_future_leak.py

  ``HIVE_ATOMS_LEAK_LEVELS`` (default ``none``; e.g. ``none,all`` for 1-hive, never
  ``all`` for the proto-hive), ``HIVE_ATOMS_LEAK_POSITIONS`` (a comma list instead of
  the spread) and ``HIVE_ATOMS_LEAK_REPORT=/private/leak.json`` (counts only, no
  record content) are optional. Pinned policies are materialized offline from the
  hive-record checkout, as ``test_query_export.py`` does.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from hiveatoms.fixtures import fixture_path, fixtures, last_position, policy_dir, record_dir
from hiveatoms.leak import (
    DERIVED_POSITION_ARGS,
    check_export_at,
    check_tree_at,
    future_of,
    load_export,
    spread,
)

CASES = [(n, p) for n in fixtures() for p in range(1, last_position(n))]


@pytest.fixture(scope="module")
def exports():
    cache: dict[str, object] = {}

    def get(name: str):
        if name not in cache:
            cache[name] = load_export(fixture_path(name) / "log.jsonl", [str(policy_dir())])
        return cache[name]
    return get


def test_every_position_is_covered():
    assert len(fixtures()) == 21 and len(CASES) == sum(last_position(n) - 1 for n in fixtures())
    assert len(CASES) > 400


@pytest.mark.parametrize("level", ["none", "all"])
@pytest.mark.parametrize(("name", "pos"), CASES, ids=[f"{n}@{p}" for n, p in CASES])
def test_no_future_leak_at_every_fixture_position(tmp_path, exports, name, pos, level):
    r = check_export_at(exports(name), pos, tmp_path, level)
    assert r["findings"] == []
    assert r["future"]["positions"] == last_position(name) - pos
    assert r["future"]["ids"] > 0 and r["future"]["times"] > 0     # there is a future to leak


# --------------------------------------------------------------------------- the check is not vacuous
def _tree(tmp_path, exports, name="1-hive/goal-happy-path", pos=12, level="all"):
    ex = exports(name)
    r = check_export_at(ex, pos, tmp_path, level)
    assert r["findings"] == []
    return ex, tmp_path / f"at-{pos}-{level}", future_of(ex.events, pos)


def _append(tree: Path, layer_file: str, line: str) -> None:
    p = tree / layer_file
    p.write_text(p.read_text() + line + "\n")


def test_each_kind_of_leak_is_caught(tmp_path, exports):
    """Plant one future value of each kind in a clean tree; the check names each."""
    ex, tree, fut = _tree(tmp_path, exports)
    later = [e for e in ex.events if e["position"] > fut.p]
    nxt = later[0]
    from hiveatoms.atoms import quote, time_to_int
    future_time = time_to_int(later[-1]["recorded_at"])
    future_text = next(t for t in sorted(fut.texts) if len(t) > 3)
    _append(tree, "state/head.metta", f"(task.last_activity.position task:t1 {nxt['position']})")
    _append(tree, "log/open.metta", f"(ev-cause {fut.p} {nxt['position']})")
    _append(tree, "log/open.metta", f"(ev-at {fut.p} {future_time})")
    _append(tree, "derived/results.metta", f"(result.standing-now 3 accepted {nxt['position']})")
    _append(tree, "derived/attempts.metta", f"(attempt.cost.tokens att:x {future_time})")
    _append(tree, "state/head.metta", f"(task.current_result.at task:t1 {future_time})")
    _append(tree, "log/open.metta", f"(ev-id {fut.p} event:{nxt['event_id']})")
    _append(tree, "derived/attempts.metta", f"(attempt.model att:x {sorted(fut.ids)[0]})")
    _append(tree, "state/head.metta", f"(task.title task:t1 {quote(future_text)})")
    _append(tree, "derived/routes.metta", "(route.new-thing route:r 1)")
    found = check_tree_at(tree, fut, ex.event_preds)
    kinds = {f.kind for f in found}
    assert kinds == {"position", "time", "id", "text", "unclassified"}
    assert sum(f.kind == "position" for f in found) >= 3
    assert sum(f.kind == "time" for f in found) >= 3


def test_a_withheld_future_hash_is_caught(tmp_path, exports):
    ex, tree, fut = _tree(tmp_path, exports, level="none")
    h = sorted(fut.hashes)[0]
    _append(tree, "state/head.metta", f"(goal.objective goal:g1 (withheld text {h} 9))")
    assert [f.kind for f in check_tree_at(tree, fut, ex.event_preds)] == ["text"]


def test_a_future_derived_value_is_caught_by_the_cut_build(tmp_path, exports):
    """A derived value from a later event, even one in no future set (a count), makes
    the as-of tree differ from the build of the export cut at p."""
    from hiveatoms.leak import compare_cut
    ex, tree, fut = _tree(tmp_path, exports)
    p = tree / "derived" / "attempts.metta"
    p.write_text(p.read_text() + "(attempt.decisions att:x 2)\n")
    found = compare_cut(tree, tmp_path / f"cut-{fut.p}-all")
    assert [f.where for f in found] == ["derived/attempts.metta"]


def test_future_feed_entries_are_caught(tmp_path, exports):
    ex, tree, fut = _tree(tmp_path, exports)
    feed = tree / "feed" / "events.jsonl"
    entry = {"position": fut.p + 1, "type": "task.created", "task": None, "facts": [f"(ev {fut.p + 1} task.created)"]}
    feed.write_text(feed.read_text() + json.dumps(entry) + "\n")
    assert {f.kind for f in check_tree_at(tree, fut, ex.event_preds)} == {"position"}


def test_every_derived_predicate_is_classified(tmp_path, exports):
    """The position table covers every derived and side predicate written on the
    fixtures (a new one fails the leak check until it is classified)."""
    from hiveatoms.build import build_tree_from_export
    seen = set()
    for name in fixtures():
        out = tmp_path / name.replace("/", "_")
        m = build_tree_from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], out, level="none")
        for f in m["layers"]["derived"] + m["layers"]["side"]:
            seen |= {line[1:].split(" ", 1)[0] for line in (out / f).read_text().splitlines()}
    assert seen <= set(DERIVED_POSITION_ARGS)
    assert len(seen) > 25


def test_spread_positions():
    assert spread(3736) == sorted(set(spread(3736))) and len(spread(3736)) == 20
    assert spread(3736)[0] == 1 and spread(3736)[-1] == 3735
    assert spread(5) == [1, 2, 3, 4]


# --------------------------------------------------------------------------- any export, opt in
def test_no_future_leak_on_an_export(tmp_path):
    path = os.environ.get("HIVE_ATOMS_LEAK_EXPORT")
    if not path or not Path(path).is_file():
        pytest.skip("set HIVE_ATOMS_LEAK_EXPORT to a read-only export kept outside git")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"version": 1, "repositories": {"hive-record": {
        "fetch_urls": ["https://github.com/1-hive/hive-record.git"], "object_format": "sha1",
        "allowed_ref_patterns": ["refs/heads/main", "refs/tags/*"], "local_path": str(record_dir())}}}))
    ex = load_export(path, [], registry=str(registry), cache=str(tmp_path / "cache"))
    n = ex.events[-1]["position"]
    raw = os.environ.get("HIVE_ATOMS_LEAK_POSITIONS")
    poss = [int(x) for x in raw.split(",")] if raw else spread(n, 20)
    levels = os.environ.get("HIVE_ATOMS_LEAK_LEVELS", "none").split(",")
    results = []
    for level in levels:
        for p in poss:
            work = tmp_path / f"w-{level}-{p}"
            work.mkdir()
            results.append(check_export_at(ex, p, work, level))
    report = {"export_head": n, "positions": poss, "levels": levels, "results": results,
              "passed": all(not r["findings"] for r in results)}
    output = os.environ.get("HIVE_ATOMS_LEAK_REPORT")
    if output:
        dest = Path(output).resolve()
        assert not dest.is_relative_to(Path(__file__).resolve().parents[1]), "keep export evidence outside git"
        dest.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    bad = [(r["position"], r["level"], r["findings"][:5]) for r in results if r["findings"]]
    assert not bad
