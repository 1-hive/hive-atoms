# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``mem`` layer convention (D5, SPEC-atoms 14.5): the local fixture of three
hand-written memory events (assert, supersede, retract) folds into one deterministic
``mem/claims.metta``; supersede and retract show in ``mem-standing``; the manifest
lists the layer and its source; the fold refuses moves the convention doesn't allow."""

from __future__ import annotations

import json
import shutil
from copy import deepcopy
from pathlib import Path

import pytest
from hiverecord.canonical import loads
from test_queries import ENGINES_TO_TEST, need

from hiveatoms.atoms import render
from hiveatoms.build import BuildError, build, build_mem_tree, check_tree, from_export
from hiveatoms.cli import main
from hiveatoms.fixtures import fixture_path, policy_dir
from hiveatoms.mem import MEM_FILE, MemError, claim_atoms, directory_resolver, fold
from hiveatoms.query import run_query

FIXTURE = Path(__file__).parent / "fixtures" / "mem"
EVENTS = FIXTURE / "events.jsonl"
FILES = FIXTURE / "files"


def events() -> list[dict]:
    return [loads(raw) for raw in EVENTS.read_bytes().splitlines() if raw.strip()]


def mem_tree(out: Path, level: str = "all", evs: list[dict] | None = None, files: Path = FILES) -> dict:
    return build_mem_tree(evs if evs is not None else events(), directory_resolver(files), out, level=level)


def tree_bytes(tree: Path) -> dict[str, bytes]:
    return {str(p.relative_to(tree)): p.read_bytes() for p in sorted(tree.rglob("*")) if p.is_file()}


def test_the_fixture_is_three_hand_written_events():
    assert [e["type"] for e in events()] == ["memory.asserted", "memory.superseded", "memory.retracted"]


@pytest.mark.parametrize("level", ["none", "labels", "all"])
def test_fixture_folds_deterministically_into_one_file(tmp_path, level):
    a, b = tmp_path / "a", tmp_path / "b"
    ma, mb = mem_tree(a, level), mem_tree(b, level)
    assert ma == mb and tree_bytes(a) == tree_bytes(b)
    assert sorted(tree_bytes(a)) == ["manifest.json", MEM_FILE]
    golden = FIXTURE / "expected" / f"claims-{'all' if level == 'all' else 'none'}.metta"
    assert (a / MEM_FILE).read_bytes() == golden.read_bytes()
    if level != "all":
        assert '"' not in (a / MEM_FILE).read_text("utf-8")      # SPEC 8.2: no string below `all`
    assert check_tree(a) == []


def test_manifest_lists_the_layer_and_its_source(tmp_path):
    m = mem_tree(tmp_path / "t")
    assert m["layers"]["mem"] == [MEM_FILE]
    assert m["sources"] == {MEM_FILE: "memory"}
    assert m["facts"] == {"mem": 17}
    assert all(m["layers"][x] == [] for x in ("state", "log", "derived", "side"))
    assert m["head"] == 3 and m["hive"] == "mem-fixture" and m["source"]["from"] == "memory-journal"
    assert m["spec"] == "1.2.0"


def test_supersede_and_retract_show_in_mem_standing(tmp_path):
    mem_tree(tmp_path / "t")
    lines = (tmp_path / "t" / MEM_FILE).read_text().splitlines()
    assert "(mem-standing claim:c1 asserted 1)" in lines
    assert "(mem-standing claim:c1 superseded 2)" in lines
    assert "(mem-standing-now claim:c1 superseded 2)" in lines
    assert "(mem-supersedes claim:c2 claim:c1)" in lines
    assert "(mem-standing claim:c2 asserted 2)" in lines
    assert "(mem-standing claim:c2 retracted 3)" in lines
    assert "(mem-standing-now claim:c2 retracted 3)" in lines
    assert "(mem-source claim:c2 2)" in lines
    assert all(line.startswith("(mem") for line in lines)


def test_cli_builds_the_same_tree(tmp_path, capsys):
    main(["mem", "--events", str(EVENTS), "--files", str(FILES), "--out", str(tmp_path / "cli"),
          "--text-level", "all"])
    mem_tree(tmp_path / "api")
    assert tree_bytes(tmp_path / "cli") == tree_bytes(tmp_path / "api")


@pytest.mark.parametrize("engine", ENGINES_TO_TEST)
def test_engines_read_claims_only_through_mem(tmp_path, engine):
    need(engine)
    tree = tmp_path / "t"
    mem_tree(tree)
    q = {"layers": ["mem"], "engine": engine, "timeout": 120}
    wrapped = run_query(tree, "(match &self (mem $c (task.status $t $s)) ($c $t $s))", **q)
    assert [render(r) for r in wrapped] == ["(claim:c1 task:t1 done)", "(claim:c2 task:t1 in_review)"]
    assert run_query(tree, "(match &self (task.status $t $s) ($t $s))", **q) == []
    now = run_query(tree, "(match &self (mem-standing-now $c $s $p) ($c $s $p))", **q)
    assert [render(r) for r in now] == ["(claim:c1 superseded 2)", "(claim:c2 retracted 3)"]
    strings = run_query(tree, "(match &self (mem $c (lesson $l)) $l)", **q)
    assert [render(r) for r in strings] == ['"split large results before review"']


# --------------------------------------------------------------------------- refusals
def _with(evs, i, **change):
    evs = deepcopy(evs)
    evs[i].update(change)
    return evs


@pytest.mark.parametrize(("case", "match"), [
    ("reassert", "already exists"),
    ("unknown", "unknown claim"),
    ("retract-twice", "already retracted"),
    ("supersede-superseded", "already superseded"),
    ("unknown-type", "not a memory event type"),
    ("no-pin", "exactly one 'memory' ref"),
    ("bad-claim-id", "not a claim id"),
    ("out-of-order", "out of order"),
])
def test_the_fold_refuses_moves_the_convention_does_not_allow(case, match):
    evs = events()
    resolve = directory_resolver(FILES)
    if case == "reassert":
        evs = [evs[0], _with(evs, 0, position=2)[0]]
    elif case == "unknown":
        evs = [_with(evs, 2, position=1)[2]]
    elif case == "retract-twice":
        evs = [*evs, _with(evs, 2, position=4)[2]]
    elif case == "supersede-superseded":
        evs = [*evs[:2], _with(evs, 1, position=3, data={"claim": "c3", "supersedes": "c1"})[1]]
    elif case == "unknown-type":
        evs = [_with(evs, 0, type="memory.forgotten")[0]]
    elif case == "no-pin":
        evs = [_with(evs, 0, refs=[])[0]]
    elif case == "bad-claim-id":
        evs = [_with(evs, 0, data={"claim": "C 1"})[0]]
    elif case == "out-of-order":
        evs = [_with(evs, 0, position=5)[0], evs[1]]
    with pytest.raises(MemError, match=match):
        fold(evs, resolve, "all")


def test_a_changed_pinned_file_is_refused(tmp_path):
    files = tmp_path / "files"
    shutil.copytree(FILES, files)
    p = files / "claims" / "c1.metta"
    p.write_bytes(p.read_bytes() + b"(observation task:t1 changed)\n")
    with pytest.raises(BuildError, match="content_digest"):
        mem_tree(tmp_path / "t", files=files)
    assert not (tmp_path / "t" / "manifest.json").exists()


def test_a_path_outside_the_files_directory_is_refused(tmp_path):
    evs = events()
    evs[0]["refs"][0]["pin"]["path"] = "../events.jsonl"
    with pytest.raises(MemError, match="not found"):
        fold(evs[:1], directory_resolver(FILES), "all")


# --------------------------------------------------------------------------- the record build
def test_record_trees_have_an_empty_mem_layer(tmp_path):
    src = from_export(str(fixture_path("core/happy-path") / "log.jsonl"), [str(policy_dir())])
    m = build(src, tmp_path / "t")
    assert m["layers"]["mem"] == [] and "mem" not in m["facts"]


def test_a_record_build_needs_a_resolver_and_memory_events_within_its_head(tmp_path):
    """No record holds memory.* events before R10's amendment (hive-record's fold
    refuses unknown types), so this is a synthetic source: the guards, not a fold."""
    src = from_export(str(fixture_path("core/happy-path") / "log.jsonl"), [str(policy_dir())])
    head = src.state["hive"]["head"]
    mem_ev = dict(events()[0], position=head)
    src.events = [*src.events[:-1], mem_ev]
    with pytest.raises(BuildError, match="give a resolver"):
        build(src, tmp_path / "a")
    src.events = [*src.events[:-1], dict(mem_ev, position=head + 1)]
    with pytest.raises(BuildError, match="after the state's head"):
        build(src, tmp_path / "b", mem_resolve=directory_resolver(FILES))


def test_claim_files_must_be_ground_expressions_one_per_line():
    ok = claim_atoms(b"(a b)\n\n(c \"d\" 1)\n", "all")
    assert len(ok) == 2
    for bad in [b"", b"(a b) (c d)\n", b"(a b\n", b"a b)\n", b"(a $x)\n", b"!(a)\n", b"(a !b)\n",
                b"(a b) ; note\n", b"(a b;c)\n", b"plain\n", b"42\n", b"\"text\"\n", b"(a \"b\\\"c\")\n",
                b"(withheld text h:0000000000000000 3)\n", b"\xff\n"]:
        with pytest.raises(MemError):
            claim_atoms(bad, "all")


def test_manifest_spec_matches_the_spec_document():
    spec = (Path(__file__).parents[1] / "SPEC-atoms.md").read_text()
    m = json.loads((FIXTURE.parent.parent / "golden" / "core" / "happy-path" / "atoms@14" / "manifest.json")
                   .read_text())
    assert f"Version **{m['spec']}**" in spec
