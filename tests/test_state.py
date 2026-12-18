# SPDX-License-Identifier: GPL-3.0-or-later
"""The state layer on every hive-record fixture position: agreement, goldens,
determinism and the text levels (SPEC-atoms 9, 10; plan D1 acceptance 2, 3, 5)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import agrees, expected_state, normalized

from hiveatoms.build import STATE_FILE, build, check_tree, from_export, read_back
from hiveatoms.fixtures import fixture_path, fixtures, policy_dir, positions

GOLDEN = Path(__file__).parent / "golden"
CASES = [(n, p) for n in fixtures() for p in positions(n)]
IDS = [f"{n}@{p}" for n, p in CASES]


def tree_at(tmp: Path, name: str, pos: int, level: str) -> Path:
    src = from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], at=pos)
    assert src.state == expected_state(name, pos)          # the record's own fold, unchanged
    out = tmp / f"{name.replace('/', '_')}@{pos}-{level}"
    build(src, out, level=level)
    return out


def test_every_fixture_position_is_covered():
    assert len(fixtures()) == 21 and len(CASES) == 51


@pytest.mark.parametrize(("name", "pos"), CASES, ids=IDS)
def test_agreement_and_golden(tmp_path, name, pos):
    tree = tree_at(tmp_path, name, pos, "all")
    assert check_tree(tree) == []
    assert read_back(tree) == normalized(expected_state(name, pos))
    golden = GOLDEN / name / f"atoms@{pos}"
    assert (tree / STATE_FILE).read_bytes() == (golden / STATE_FILE).read_bytes(), "run scripts/make-goldens.py"
    assert (tree / "manifest.json").read_bytes() == (golden / "manifest.json").read_bytes()


@pytest.mark.parametrize("level", ["none", "labels"])
@pytest.mark.parametrize(("name", "pos"), CASES, ids=IDS)
def test_withheld_levels_agree(tmp_path, name, pos, level):
    tree = tree_at(tmp_path, name, pos, level)
    assert agrees(read_back(tree), expected_state(name, pos)) == []
    text = (tree / STATE_FILE).read_text()
    if level == "none":
        assert '"' not in text           # no string at all: every text field is withheld


@pytest.mark.parametrize(("name", "pos"), CASES[::5], ids=IDS[::5])
def test_determinism(tmp_path, name, pos):
    a = tree_at(tmp_path / "a", name, pos, "all")
    b = tree_at(tmp_path / "b", name, pos, "all")
    for f in ("manifest.json", STATE_FILE, "lib/hive.metta"):
        assert (a / f).read_bytes() == (b / f).read_bytes()


def test_manifest(tmp_path):
    tree = tree_at(tmp_path, "1-hive/goal-happy-path", 24, "labels")
    m = json.loads((tree / "manifest.json").read_text())
    assert m["head"] == 24 and m["hive"] == "fixture" and m["profile"] == "1-hive"
    assert m["text_level"] == "labels" and m["spec"] == "1.0.0"
    assert m["layers"]["state"] == [STATE_FILE] and m["layers"]["mem"] == []
    assert m["source"]["from"] == "export" and m["source"]["events"] == 24
    assert m["facts"]["state"] == len((tree / STATE_FILE).read_text().splitlines())
