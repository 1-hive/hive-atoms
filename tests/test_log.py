# SPDX-License-Identifier: GPL-3.0-or-later
"""The log layer on every hive-record fixture position: the prefix property, as-of
builds, the text-level test, determinism, and sealed-segment resume (SPEC-atoms 10.2,
13; plan D2 acceptance)."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from hiveatoms.build import BuildError, build_tree_from_export, check_tree, from_export, tail_once
from hiveatoms.fixtures import fixture_path, fixtures, last_position, policy_dir, positions
from hiveatoms.log import append_log, scan_log_tree
from hiveatoms.mapping import AtomsMap, Typer

CASES = [(n, p) for n in fixtures() for p in positions(n)]
IDS = [f"{n}@{p}" for n, p in CASES]


def log_bytes(tree: Path) -> bytes:
    m = json.loads((tree / "manifest.json").read_text())
    return b"".join((tree / f).read_bytes() for f in m["layers"]["log"])


def tree_at(tmp: Path, name: str, pos: int, level: str = "all") -> Path:
    out = tmp / f"{name.replace('/', '_')}@{pos}-{level}"
    build_tree_from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], out, at=pos, level=level)
    return out


def fake_live(name: str = "1-hive/goal-happy-path", *, generation: str = "gen-1",
              at: int | None = None):
    """A read-only client with one coherent state/event generation."""
    from hiverecord.canonical import loads

    at = at or last_position(name)
    src = from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], at=at)
    events = [loads(raw) for raw in (fixture_path(name) / "log.jsonl").read_bytes().splitlines()
              if raw.strip() and loads(raw)["position"] <= at]

    class FakeClient:
        def __init__(self):
            self.generation = generation

        def state(self, requested_at=None):
            assert requested_at is None
            return deepcopy(src.state)

        def all_events(self, after=0, **filters):
            for event in events:
                if event["position"] <= after:
                    continue
                if any(event.get(key) != value for key, value in filters.items()):
                    continue
                yield deepcopy(event)

    return FakeClient()


def tree_files(tree: Path) -> dict[str, bytes]:
    return {str(p.relative_to(tree)): p.read_bytes() for p in tree.rglob("*") if p.is_file()}


def test_every_fixture_position_is_covered():
    assert len(fixtures()) == 21 and len(CASES) == 51


@pytest.mark.parametrize(("name", "pos"), CASES, ids=IDS)
def test_as_of_matches_a_fresh_build_at_that_position(tmp_path, name, pos):
    """Every fixture position is deterministic and has the requested prefix/state."""
    a = tree_at(tmp_path / "a", name, pos)
    b = tree_at(tmp_path / "b", name, pos)
    ma = json.loads((a / "manifest.json").read_text())
    mb = json.loads((b / "manifest.json").read_text())
    assert ma["head"] == pos
    for f in [*ma["layers"]["log"], "state/head.metta", "manifest.json"]:
        assert (a / f).read_bytes() == (b / f).read_bytes()
    assert ma["layers"]["log"] == mb["layers"]["log"]


@pytest.mark.parametrize(("name", "pos"), CASES[::5], ids=IDS[::5])
def test_as_of_matches_export_physically_cut_at_ten_positions(tmp_path, name, pos):
    """Plan D2 acceptance: ten as-of builds equal fresh builds from JSONL exports
    physically truncated at the same position, manifest included."""
    full = fixture_path(name) / "log.jsonl"
    cut = tmp_path / "cut.jsonl"
    cut.write_bytes(b"\n".join(full.read_bytes().splitlines()[:pos]) + b"\n")
    a, b = tmp_path / "as-of", tmp_path / "cut-tree"
    build_tree_from_export(str(full), [str(policy_dir())], a, at=pos, level="all")
    build_tree_from_export(str(cut), [str(policy_dir())], b, level="all")
    ma = json.loads((a / "manifest.json").read_text())
    for f in [*ma["layers"]["log"], "state/head.metta", "manifest.json", "feed/events.jsonl"]:
        assert (a / f).read_bytes() == (b / f).read_bytes()


@pytest.mark.parametrize("name", fixtures())
def test_prefix_property(tmp_path, name):
    """SPEC 10.2: the log layer at p is a byte prefix of the log layer at q, p < q, at
    every position (order item 7), not just the ones with an expected state snapshot."""
    poss = list(range(1, last_position(name) + 1))
    trees = [tree_at(tmp_path, name, p) for p in poss]
    blobs = [log_bytes(t) for t in trees]
    for i in range(len(poss) - 1):
        assert blobs[i + 1].startswith(blobs[i]), f"{name}: log at {poss[i]} is not a prefix of {poss[i + 1]}"


@pytest.mark.parametrize(("name", "pos"), CASES, ids=IDS)
def test_text_level_none_holds_no_string(tmp_path, name, pos):
    tree = tree_at(tmp_path, name, pos, level="none")
    m = json.loads((tree / "manifest.json").read_text())
    for f in m["layers"]["log"]:
        assert '"' not in (tree / f).read_text("utf-8")


@pytest.mark.parametrize(("name", "pos"), CASES[::5], ids=IDS[::5])
def test_determinism(tmp_path, name, pos):
    a = tree_at(tmp_path / "a", name, pos)
    b = tree_at(tmp_path / "b", name, pos)
    ma = json.loads((a / "manifest.json").read_text())
    for f in [*ma["layers"]["log"], "manifest.json", "state/head.metta"]:
        assert (a / f).read_bytes() == (b / f).read_bytes()


def test_manifest_log_layer(tmp_path):
    tree = tree_at(tmp_path, "1-hive/goal-happy-path", 24)
    m = json.loads((tree / "manifest.json").read_text())
    assert m["layers"]["log"] == ["log/open.metta"]
    assert m["facts"]["log"] == sum(1 for ln in (tree / "log/open.metta").read_text().splitlines() if ln.strip())
    feed = (tree / "feed/events.jsonl").read_text().splitlines()
    assert len(feed) == 24
    assert json.loads(feed[-1])["position"] == 24


def test_rebuilding_same_output_does_not_duplicate_feed(tmp_path):
    out = tree_at(tmp_path, "1-hive/goal-happy-path", 24)
    before = (out / "feed/events.jsonl").read_bytes()
    build_tree_from_export(str(fixture_path("1-hive/goal-happy-path") / "log.jsonl"),
                           [str(policy_dir())], out, at=24, level="all")
    assert (out / "feed/events.jsonl").read_bytes() == before


def test_idle_incremental_update_keeps_feed_in_manifest(tmp_path):
    """An incremental update with no new events (an idle ``tail_once``) must not drop
    ``feed/events.jsonl`` from ``manifest.files``: the file is still on disk and SPEC
    5.3 gives every tree file an entry, so a rebuild-from-scratch digest check and
    ``hive-atoms check`` must still be able to verify it."""
    from hiveatoms.build import build, from_export

    name = "1-hive/goal-happy-path"
    out = tree_at(tmp_path, name, last_position(name))
    m = json.loads((out / "manifest.json").read_text())
    assert "feed/events.jsonl" in m["files"]
    feed_before = (out / "feed/events.jsonl").read_bytes()

    resume = scan_log_tree(out)
    log_result = append_log(out, [], lambda ev: None, "all", resume=resume)
    assert log_result["feed"] == []  # no new events: the idle path this guards
    src = from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], at=last_position(name))
    build(src, out, level="all", log=log_result)

    m2 = json.loads((out / "manifest.json").read_text())
    assert "feed/events.jsonl" in m2["files"]
    assert (out / "feed/events.jsonl").read_bytes() == feed_before
    assert m2["files"]["feed/events.jsonl"] == m["files"]["feed/events.jsonl"]


def test_tail_rejects_text_level_change_without_relabelling_plaintext(tmp_path):
    """A text level is a whole-tree property: tail must never claim ``none`` while
    retaining sealed/open bytes written at ``all`` (SPEC 8.2)."""
    out = tmp_path / "tree"
    client = fake_live()
    tail_once(out, level="all", client=client)
    before = tree_files(out)
    assert b'"' in before["log/open.metta"]

    with pytest.raises(BuildError, match=r"cannot change.*text level"):
        tail_once(out, level="none", client=client)

    assert tree_files(out) == before
    assert json.loads((out / "manifest.json").read_text())["text_level"] == "all"


def test_tail_rejects_generation_change_before_combining_histories(tmp_path):
    """A restore may have a lower head; its state must never be combined with the
    prior generation's later log (plan 2.3 STALE_GENERATION rule)."""
    out = tmp_path / "tree"
    tail_once(out, level="all", client=fake_live(generation="gen-old"))
    before = tree_files(out)

    with pytest.raises(BuildError, match="record generation changed"):
        tail_once(out, client=fake_live(generation="gen-new", at=17))

    assert tree_files(out) == before
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["generation"] == "gen-old"
    assert manifest["head"] == last_position("1-hive/goal-happy-path")


def test_tail_rejects_same_generation_head_rollback(tmp_path):
    out = tmp_path / "tree"
    tail_once(out, level="all", client=fake_live(generation="gen-1"))
    before = tree_files(out)
    with pytest.raises(BuildError, match="live head 17 is behind"):
        tail_once(out, client=fake_live(generation="gen-1", at=17))
    assert tree_files(out) == before


def test_resume_requires_the_first_new_event_to_be_next(tmp_path):
    from hiveatoms.log import LogTree

    resume = LogTree([], b"", 4, {}, set())
    with pytest.raises(ValueError, match="events out of order: 6 after 4"):
        append_log(tmp_path, [{"position": 6}], lambda event: None, "none", resume=resume)


def test_check_accepts_jsonl_feed_and_checks_manifest_counts(tmp_path):
    tree = tree_at(tmp_path, "1-hive/goal-happy-path", 24)
    assert check_tree(tree) == []

    manifest_path = tree / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["feed/events.jsonl"]["bytes"] += 1
    manifest["files"]["feed/events.jsonl"]["lines"] += 1
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    problems = check_tree(tree)
    assert "feed/events.jsonl: byte count differs from the manifest" in problems
    assert "feed/events.jsonl: line count differs from the manifest" in problems


def test_segments_seal_at_a_thousand_and_are_never_rewritten(tmp_path):
    amap = AtomsMap()
    typer = Typer(amap, None)

    def mkev(p: int) -> dict:
        return {
            "schema": "hive.event/1", "hive": "h", "position": p,
            "event_id": f"0000000{p:04d}-0000-7000-8000-000000000000",
            "recorded_at": "2026-01-01T00:00:00.000000Z",
            "actor": {"id": "gateway", "class": "gateway"}, "type": "task.noted",
            "basis": p - 1, "idempotency_key": f"gw:{p}", "refs": [],
            "data": {"message": f"hello {p}"}, "task": "t1",
        }

    out = tmp_path / "tree"
    res = append_log(out, [mkev(p) for p in range(1, 1501)], lambda ev: typer, "labels")
    for name, data in res["files"].items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    assert sorted(p.name for p in (out / "log").iterdir()) == ["000001-001000.metta", "open.metta"]
    sealed_before = (out / "log/000001-001000.metta").read_bytes()

    resume = scan_log_tree(out)
    assert resume.through == 1500 and resume.sealed == ["log/000001-001000.metta"]
    res2 = append_log(out, [mkev(p) for p in range(1501, 1600)], lambda ev: typer, "labels", resume=resume)
    assert "log/000001-001000.metta" not in res2["files"]  # never rewritten
    for name, data in res2["files"].items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    assert (out / "log/000001-001000.metta").read_bytes() == sealed_before
    assert res2["head"] == 1599
    assert res2["facts"] > res["facts"]


def test_event_typed_data_resolves_prior_event_id_to_position():
    from hiveatoms.log import encode_event

    class EventTyper:
        def log(self, event_type, path):
            return "event" if path == "result_event" else None

    prior = "01a05cd7-2a00-7d82-b082-532b629f6fbe"
    ev = {
        "position": 2, "type": "review.recorded", "event_id": "01a05cd8-1460-7e3e-8297-4bcd6baa9455",
        "actor": {"id": "rv", "class": "reviewer"}, "recorded_at": "2026-09-01T12:01:00.000000Z",
        "basis": 1, "idempotency_key": "rv:2", "data": {"result_event": prior}, "refs": [],
    }
    lines = encode_event(ev, EventTyper(), "none", {prior: 1}, set())
    assert "(review.recorded.result_event 2 1)" in lines
    assert not any(f"event:{prior}" in line for line in lines)


def test_incremental_manifest_keeps_sealed_file_metadata(tmp_path):
    from hiveatoms.log import LogTree

    out = tmp_path / "tree"
    out.mkdir()
    sealed = b"(ev 1 task.created)\n"
    (out / "log").mkdir()
    (out / "log/000001-001000.metta").write_bytes(sealed)
    resume = LogTree(["log/000001-001000.metta"], b"", 1000, {}, set())
    result = append_log(out, [], lambda ev: None, "none", resume=resume)
    assert result["facts"] == 1


def test_slicing_by_task_and_position(tmp_path):
    """Slicing by task or goal keeps only the positions that belong to it -- an
    event's data facts travel with its envelope, not just its ``ev-task``/``ev-goal``
    lines -- a pin is kept only when a kept event's ``ev-ref`` still cites it, and the
    cap bounds every fact kept, pins included, not only the positioned facts."""
    from hiveatoms.log import _pin_id_of, _position_of, slice_lines

    name = "1-hive/goal-happy-path"
    tree = tree_at(tmp_path, name, last_position(name))
    m = json.loads((tree / "manifest.json").read_text())
    lines = []
    for f in m["layers"]["log"]:
        lines += (tree / f).read_text("utf-8").splitlines()

    # t1 and rt1 are real tasks of this fixture (task.created at 13 and 18); their
    # positions are 13-17, 20, 22, 26 (t1) and 18-19, 21, 23-25 (rt1).
    by_task = slice_lines(lines, task="t1")
    want_t1 = {13, 14, 15, 16, 17, 20, 22, 26}
    kept_positions = {_position_of(ln) for ln in by_task if _position_of(ln) is not None}
    assert kept_positions == want_t1, f"slice by task kept {kept_positions}, want {want_t1}"
    # task t1's kept events (16, 17, 20, 22 report/result/review/review refs) cite pins;
    # every kept pin fact must describe one of those, and none of some other task's.
    kept_pin_ids = {_pin_id_of(ln) for ln in by_task if _pin_id_of(ln) is not None}
    all_pin_ids = {_pin_id_of(ln) for ln in lines if _pin_id_of(ln) is not None}
    assert kept_pin_ids and kept_pin_ids < all_pin_ids

    by_goal = slice_lines(lines, goal="g1")
    want_g1 = {11, 12, 13, 18, 27, 28}
    kept_positions = {_position_of(ln) for ln in by_goal if _position_of(ln) is not None}
    assert kept_positions == want_g1, f"slice by goal kept {kept_positions}, want {want_g1}"

    by_task_and_goal = slice_lines(lines, task="t1", goal="g1")
    kept_positions = {_position_of(ln) for ln in by_task_and_goal if _position_of(ln) is not None}
    assert kept_positions == want_t1 & want_g1 == {13}

    ranged = slice_lines(lines, after=5, before=10)
    positions_kept = {_position_of(ln) for ln in ranged if _position_of(ln) is not None}
    assert positions_kept and min(positions_kept) > 5 and max(positions_kept) <= 10

    n_total = len(slice_lines(lines))  # every positioned fact, plus every cited pin fact
    assert n_total == len(lines)  # an unfiltered slice keeps everything: no pin is uncited
    full = slice_lines(lines, cap=n_total)
    assert len(full) == n_total
    with pytest.raises(ValueError):
        slice_lines(lines, cap=n_total - 1)


def test_slicing_keeps_pins_cited_from_event_data(tmp_path):
    """A pin can be cited from typed event data (SPEC 7.5), not only an envelope
    ``ev-ref``; a range slice that keeps such a fact must still describe the pin."""
    from hiveatoms.log import slice_lines

    name = "1-hive/proposals"
    tree = tree_at(tmp_path, name, last_position(name))
    m = json.loads((tree / "manifest.json").read_text())
    lines = []
    for f in m["layers"]["log"]:
        lines += (tree / f).read_text("utf-8").splitlines()

    ranged = slice_lines(lines, after=16, before=17)
    data_lines = [ln for ln in ranged if "proposal.submitted.proposed.refs.pin" in ln]
    assert data_lines, "position 17's pin-citing data fact should be in range"
    pin_id = data_lines[0].split()[-1].rstrip(")")
    assert any(ln.startswith(f"(pin {pin_id})") for ln in ranged), \
        "the cited pin's description must travel with the data fact that cites it"
