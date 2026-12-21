# SPDX-License-Identifier: GPL-3.0-or-later
"""The negative test (D5): no record predicate can be produced through the memory path.

The vocabulary is the generator's, not a hand-picked list (``hiveatoms.vocab``): every
event-data path of the three profiles' policy trees, every field the atom map types,
every predicate literal of the generator modules, every head symbol of the rule
libraries, and every head actually written in the record layers and feed of trees at
all 51 hive-record fixture positions. Each predicate is asserted through a memory
event, in several arities; it comes out only wrapped in ``(mem ...)``, never as a bare
fact. Forms that would break out of the wrapper are refused, and the log layer's
rendering of a memory event keeps every data fact under ``memory.``."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from hiverecord.canonical import digest
from test_queries import ENGINES_TO_TEST, need

from hiveatoms.atoms import Expr, Sym, render
from hiveatoms.build import build_mem_tree, build_tree_from_export
from hiveatoms.fixtures import fixture_path, fixtures, policy_dir, positions
from hiveatoms.log import encode_event
from hiveatoms.mapping import AtomsMap, Typer
from hiveatoms.mem import MEM_FILE, PREDICATES, MemError, claim_lines, fold
from hiveatoms.query import run_query
from hiveatoms.vocab import record_vocabulary

ENVELOPE = {"ev", "ev-id", "ev-actor", "ev-class", "ev-at", "ev-task", "ev-goal", "ev-basis", "ev-revision",
            "ev-cause", "ev-cause-external", "ev-via", "ev-idem", "ev-on-proposal", "ev-on-exception",
            "ev-verdict", "ev-verdict-code", "ev-ref", "pin"}


@pytest.fixture(scope="module")
def vocabulary(tmp_path_factory):
    root = tmp_path_factory.mktemp("trees")
    trees = []
    for name in fixtures():
        for pos in positions(name):
            out = root / f"{name.replace('/', '_')}@{pos}"
            build_tree_from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], out, at=pos,
                                   level="all")
            trees.append(out)
    assert len(trees) == 51
    return record_vocabulary(trees)


def shapes(p: str) -> list[str]:
    """Each predicate in four arities, with ids, an int and a string as arguments."""
    return [f"({p})", f"({p} x 1)", f"({p} task:t1 \"s\" 2)", f"({p} actor:a task:t1 3 4 5)"]


def journal(tmp: Path, lines: list[str]) -> tuple[list[dict], Path]:
    files = tmp / "files"
    (files / "claims").mkdir(parents=True)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    (files / "claims" / "neg.metta").write_bytes(data)
    pin = {"commit_oid": "sha1:" + "0" * 40, "content_digest": digest(data), "kind": "file", "mode": "100644",
           "object_oid": "sha1:" + hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest(),
           "path": "claims/neg.metta", "repository": "mem-fixture", "version": 1}
    base = {"schema": "hive.event/1", "hive": "mem-fixture", "actor": {"class": "worker", "id": "worker.example"}}
    evs = [
        dict(base, position=1, basis=0, event_id="01a2a000-0000-7000-8000-0000000000a1", type="memory.asserted",
             recorded_at="2026-12-21T13:00:00.000000Z", idempotency_key="neg:1", data={"claim": "neg"},
             refs=[{"rel": "memory", "pin": pin}]),
        dict(base, position=2, basis=1, event_id="01a2a000-0000-7000-8000-0000000000a2", type="memory.superseded",
             recorded_at="2026-12-21T13:01:00.000000Z", idempotency_key="neg:2",
             data={"claim": "neg2", "supersedes": "neg"}, refs=[{"rel": "memory", "pin": pin}]),
        dict(base, position=3, basis=2, event_id="01a2a000-0000-7000-8000-0000000000a3", type="memory.promoted",
             recorded_at="2026-12-21T13:02:00.000000Z", idempotency_key="neg:3", data={"claim": "neg2"}, refs=[]),
    ]
    return evs, files


def test_the_vocabulary_is_the_generators(vocabulary):
    """The static universe (schemas, map, generator literals) covers every head the
    generator really wrote at every fixture position, and nothing in it is reserved."""
    static = vocabulary["schema"] | vocabulary["map"] | vocabulary["source"]
    assert vocabulary["emitted"] - static == set()
    assert len(vocabulary["all"]) > 800
    for must in ("task.status", "ev", "ev-at", "pin.path", "attempt.cost.tokens", "result.standing-now",
                 "model.family", "side.file", "task.stale-after", "board", "task-history", "hive.head",
                 "review.recorded.verdict", "proposal.submitted.proposed.data.title", "gateway.rejected.refused.type"):
        assert must in vocabulary["all"], must
    reserved = {p for p in vocabulary["all"] if p == "mem" or p.startswith("mem-")}
    assert reserved == set()
    assert set(PREDICATES).isdisjoint(vocabulary["all"])


@pytest.mark.parametrize("level", ["none", "all"])
def test_every_record_predicate_comes_out_only_wrapped(tmp_path, vocabulary, level):
    preds = sorted(vocabulary["all"])
    lines = [s for p in preds for s in shapes(p)]
    evs, files = journal(tmp_path, lines)
    from hiveatoms.mem import directory_resolver
    out = claim_lines(fold(evs, directory_resolver(files), level))
    heads = {line[1:].split(" ", 1)[0].rstrip(")") for line in out}
    assert heads <= set(PREDICATES)
    assert heads.isdisjoint(vocabulary["all"])
    wrapped = [line for line in out if line.startswith("(mem claim:")]
    # Both claims (asserted, then superseding) carry every shape of every predicate.
    assert len(wrapped) == 2 * len(lines)
    for p in preds:
        assert f"(mem claim:neg ({p} x 1))" in out, p
    tree = tmp_path / "tree"
    build_mem_tree(evs, directory_resolver(files), tree, level=level)
    assert (tree / MEM_FILE).read_text().splitlines() == out


@pytest.mark.parametrize("engine", ENGINES_TO_TEST)
def test_an_engine_finds_no_bare_record_fact(tmp_path, vocabulary, engine):
    """Each engine loads the mem layer: every top-level atom's head, in every arity
    used, is a mem predicate; every asserted predicate is found inside ``mem``."""
    need(engine)
    preds = sorted(vocabulary["all"])
    lines = [s for p in preds for s in shapes(p)]
    lines.append('(note ") (task.status task:t1 done) (")')        # a string that looks like a break-out
    evs, files = journal(tmp_path, lines)
    from hiveatoms.mem import directory_resolver
    tree = tmp_path / "tree"
    build_mem_tree(evs, directory_resolver(files), tree, level="all")
    heads: set[str] = set()
    for pattern in ["($h)", "($h $a)", "($h $a $b)", "($h $a $b $c)", "($h $a $b $c $d)", "($h $a $b $c $d $e)"]:
        rows = run_query(tree, f"(match &self {pattern} $h)", layers=["mem"], engine=engine, timeout=300)
        heads |= {render(r) for r in rows}
    assert heads == set(PREDICATES)
    assert heads.isdisjoint(vocabulary["all"])
    found = run_query(tree, "(match &self (mem claim:neg ($p x 1)) $p)", layers=["mem"], engine=engine, timeout=300)
    got = {render(r) for r in found if isinstance(r, Sym | Expr)}
    assert got == set(preds)
    assert run_query(tree, "(match &self (task.status $t $s) $t)", layers=["mem"], engine=engine) == []


@pytest.mark.parametrize("line", [
    "(note a) (task.status task:t1 done)",
    "x) (task.status task:t1 done) (y",
    "(note a)) (task.status task:t1 done",
    "(task.status task:t1 done) ; trailing",
    "(note a;b)",
    "(note \"a\") (task.status task:t1 done) (n \"b\")",
    "(note \"a\\\"b\") (task.status task:t1 done)",
    "!(task.status task:t1 done)",
    "(task.status $t done)",
    "task.status",
    "(note (withheld text $hash 3))",
    "(note (withheld !eval h:0000000000000000 3))",
])
def test_break_out_forms_are_refused(tmp_path, line):
    evs, files = journal(tmp_path, ["(fine claim)", line])
    from hiveatoms.mem import directory_resolver
    with pytest.raises(MemError):
        fold(evs[:1], directory_resolver(files), "all")


def test_the_log_layer_keeps_memory_data_under_memory(tmp_path, vocabulary):
    """When a record holds memory events (R10), the log layer renders them like any
    event: the gateway's envelope, and data facts named ``memory.<type>.<path>``. A
    data key spelled like a record predicate stays under that prefix."""
    evs, _ = journal(tmp_path, ["(fine claim)"])
    evs[0]["data"] = {"claim": "neg", "task.status": "done", "ev": 1, "hive": {"head": 99}}
    typer = Typer(AtomsMap(), None)
    pos_of: dict[str, int] = {}
    described: set[str] = set()
    data_heads = set()
    for ev in evs:
        for line in encode_event(ev, typer, "all", pos_of, described):
            head = line[1:].split(" ", 1)[0].rstrip(")")
            if head in ENVELOPE or head.startswith("pin."):
                continue
            assert head.startswith("memory."), line
            data_heads.add(head)
    assert "memory.asserted.task.status" in data_heads and "memory.asserted.hive.head" in data_heads
    assert data_heads.isdisjoint(vocabulary["all"])
