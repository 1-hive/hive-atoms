# SPDX-License-Identifier: GPL-3.0-or-later
"""The live record, read-only (plan D1 acceptance 1-5 on the live head and on past
positions). Opt in: HIVE_ATOMS_LIVE=1 with HIVE_URL, HIVE_ID and HIVE_KEY_FILE.
Only GET requests: /v1/health, /v1/state?at=, /v1/events?type=."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from conftest import agrees, image_ok, normalized

from hiveatoms.board import format_board, redacted_state, rows_of
from hiveatoms.build import LIB_FILE, STATE_FILE, build, client_from_env, from_live, read_back
from hiveatoms.coverage import state_gaps
from hiveatoms.engine import ENGINES, EngineError, evaluate_many
from hiveatoms.mapping import AtomsMap

pytestmark = pytest.mark.live
ENGINE_NAMES = ["cetta", "petta-1.0.4", "petta-1.1.0"]
STEP = int(os.environ.get("HIVE_ATOMS_LIVE_STEP", "250"))


@pytest.fixture(scope="module")
def client(live):
    return client_from_env()


@pytest.fixture(scope="module")
def head(client):
    return client.health()["head"]


@pytest.fixture(scope="module")
def trees(client, head, tmp_path_factory):
    """The live head and every STEP-th position before it, at text level all."""
    root = tmp_path_factory.mktemp("live")
    out = {}
    for pos in sorted({head, *range(STEP, head, STEP)}):
        src = from_live(at=pos, client=client)
        build(src, root / f"at{pos}", level="all")
        out[f"at{pos}"] = (pos, src.state)
    return root, out


def hive_board(pos: int) -> str:
    return subprocess.run([sys.executable, "-m", "hiverecord.cli", "board", "--at", str(pos)],
                          capture_output=True, text=True, check=True).stdout


def test_agreement(trees):
    root, ts = trees
    for key, (pos, state) in ts.items():
        assert read_back(root / key) == normalized(state), f"at {pos}"


def test_determinism(client, head, tmp_path):
    for pos in (head, head // 2):
        a, b = tmp_path / f"a{pos}", tmp_path / f"b{pos}"
        build(from_live(at=pos, client=client), a, level="all")
        build(from_live(at=pos, client=client), b, level="all")
        for f in ("manifest.json", STATE_FILE, LIB_FILE):
            assert (a / f).read_bytes() == (b / f).read_bytes(), f"{f} at {pos}"


@pytest.mark.engine
@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_board(trees, engine):
    if not image_ok(ENGINES[engine].image):
        pytest.skip(f"no image {ENGINES[engine].image}")
    root, ts = trees
    res = evaluate_many(root, sorted(ts), [STATE_FILE, LIB_FILE], "!(board)", engine)
    for key, (pos, _) in sorted(ts.items(), key=lambda kv: kv[1][0]):
        r = res[key]
        assert not isinstance(r, EngineError), str(r)
        got, want = format_board(rows_of(r)), hive_board(pos)
        assert got == want, f"{engine} at {pos}:\n{got}\n--- hive board:\n{want}"


def test_coverage(trees):
    _, ts = trees
    amap = AtomsMap()
    for pos, state in ts.values():
        assert state_gaps(amap, state, f"live@{pos}") == []


@pytest.mark.engine
def test_level_none(client, head, tmp_path):
    src = from_live(at=head, client=client)
    build(src, tmp_path / "t", level="none")
    assert '"' not in (tmp_path / "t" / STATE_FILE).read_text()
    assert agrees(read_back(tmp_path / "t"), src.state) == []
    if image_ok(ENGINES["cetta"].image):
        r = evaluate_many(tmp_path, ["t"], [STATE_FILE, LIB_FILE], "!(board)", "cetta")["t"]
        from hiverecord import projections
        assert format_board(rows_of(r)) == projections.board(redacted_state(src.state, "none"))
