# SPDX-License-Identifier: GPL-3.0-or-later
"""``hive-atoms replay-feed`` (D5, plan 2.5/2.9): deterministic at every text level,
equal to the log layer's events from a position on, equal to ``feed/events.jsonl``,
and equal to the same replay on an as-of tree."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hiveatoms.build import build as build_state_only
from hiveatoms.build import build_tree_from_export, check_tree, from_export
from hiveatoms.cli import main
from hiveatoms.fixtures import fixture_path, fixtures, last_position, policy_dir, positions
from hiveatoms.replay import ReplayError, replay_lines

LEVELS = ("none", "labels", "all")
CASES = [(n, p) for n in fixtures() for p in positions(n)]


def tree_of(tmp: Path, name: str, level: str, at: int | None = None) -> Path:
    out = tmp / f"{name.replace('/', '_')}-{level}-{at}"
    if not (out / "manifest.json").is_file():
        build_tree_from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], out, at=at, level=level)
    return out


def log_of(tree: Path) -> list[str]:
    m = json.loads((tree / "manifest.json").read_text())
    return [line for f in m["layers"]["log"] for line in (tree / f).read_text("utf-8").splitlines()]


def cli_out(capsys, *argv: str) -> bytes:
    main(list(argv))
    return capsys.readouterr().out.encode("utf-8")


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name", fixtures())
def test_byte_identical_across_two_runs_and_two_builds(tmp_path, capsys, name, level):
    """Two runs on one tree, and runs on two independent builds of the same export,
    give the same bytes, at each text level."""
    a = tree_of(tmp_path / "a", name, level)
    b = tree_of(tmp_path / "b", name, level)
    runs = [cli_out(capsys, "replay-feed", "--tree", str(t)) for t in (a, a, b)]
    assert runs[0] and runs[0] == runs[1] == runs[2]
    mid = str(max(1, last_position(name) // 2))
    assert cli_out(capsys, "replay-feed", "--tree", str(a), "--from", mid) == \
        cli_out(capsys, "replay-feed", "--tree", str(b), "--from", mid)


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name", fixtures())
def test_equals_the_log_layer_and_the_feed_from_every_position(tmp_path, name, level):
    """For every position p: the facts replayed from p, concatenated, are exactly the
    log layer's lines from p's ``ev`` line to the end; the entries are exactly the
    feed file's lines with position >= p."""
    tree = tree_of(tmp_path, name, level)
    log = log_of(tree)
    feed = (tree / "feed" / "events.jsonl").read_text("utf-8").splitlines()
    head = last_position(name)
    assert len(feed) == head
    for p in range(1, head + 1):
        lines = list(replay_lines(tree, from_pos=p))
        assert lines == feed[p - 1:]
        facts = [f for line in lines for f in json.loads(line)["facts"]]
        start = log.index(next(x for x in log if x.startswith(f"(ev {p} ")))
        assert facts == log[start:], f"{name}@{p}"
        assert [json.loads(line)["position"] for line in lines] == list(range(p, head + 1))


@pytest.mark.parametrize(("name", "pos"), CASES, ids=[f"{n}@{p}" for n, p in CASES])
def test_a_window_equals_the_same_window_of_an_as_of_tree(tmp_path, name, pos):
    """replay-feed --from A --to B on the head tree equals replay-feed --from A on the
    as-of tree at B: what a shadow sees from history doesn't depend on later events."""
    head_tree = tree_of(tmp_path, name, "all")
    at_tree = tree_of(tmp_path, name, "all", at=pos)
    for a in sorted({1, max(1, pos // 2), pos}):
        assert list(replay_lines(head_tree, from_pos=a, to_pos=pos)) == list(replay_lines(at_tree, from_pos=a))


def test_filters_and_pacing_do_not_change_the_bytes(tmp_path):
    name = "1-hive/goal-happy-path"
    tree = tree_of(tmp_path, name, "all")
    every = list(replay_lines(tree))
    waits: list[float] = []
    paced = list(replay_lines(tree, pace=1000.0, sleep=waits.append))
    assert paced == every
    assert waits and all(w >= 0 for w in waits)
    entries = [json.loads(line) for line in every]
    at = {e["position"]: int(next(f for f in e["facts"] if f.startswith("(ev-at ")).split()[2][:-1])
          for e in entries}
    want = [(at[p + 1] - at[p]) / 1e6 / 1000.0 for p in range(1, len(entries)) if at[p + 1] > at[p]]
    assert waits == pytest.approx(want)
    task = next(e["task"] for e in entries if e["task"])
    by_task = list(replay_lines(tree, tasks=[task]))
    assert by_task == [line for line, e in zip(every, entries, strict=True) if e["task"] == task]
    by_type = list(replay_lines(tree, types=["task.created"]))
    assert by_type == [line for line, e in zip(every, entries, strict=True) if e["type"] == "task.created"]


def test_refusals(tmp_path):
    name = "core/happy-path"
    tree = tree_of(tmp_path, name, "none")
    head = last_position(name)
    with pytest.raises(ReplayError, match="ends at position"):
        list(replay_lines(tree, to_pos=head + 1))
    with pytest.raises(ReplayError, match="--pace"):
        list(replay_lines(tree, pace=0))
    assert list(replay_lines(tree, from_pos=head + 1)) == []
    # A tree without a log layer has nothing to replay.
    bare = tmp_path / "state-only"
    build_state_only(from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())]), bare)
    with pytest.raises(ReplayError, match="no log layer"):
        list(replay_lines(bare))
    # A log file that no longer matches its manifest digest is refused, not replayed.
    m = json.loads((tree / "manifest.json").read_text())
    f = tree / m["layers"]["log"][-1]
    f.write_bytes(f.read_bytes() + b"(ev 999 task.created)\n")
    assert check_tree(tree)
    with pytest.raises(ReplayError, match="digest"):
        list(replay_lines(tree))
