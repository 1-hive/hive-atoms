# SPDX-License-Identifier: GPL-3.0-or-later
"""Real exports on this host (d0/data/, git-ignored; skipped elsewhere): the 1-hive log
at level all and the proto-hive log at level none only (its private-text rule). Their
policy trees are materialized offline from the hive-record checkout's history through a
private hivepin registry and cache. Trees go to pytest's temporary directory only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import agrees, image_ok, normalized

from hiveatoms.board import format_board, redacted_state, rows_of
from hiveatoms.build import LIB_FILE, STATE_FILE, build, from_export, read_back
from hiveatoms.coverage import state_gaps
from hiveatoms.engine import ENGINES, evaluate_many
from hiveatoms.fixtures import record_dir
from hiveatoms.mapping import AtomsMap

DATA = Path(__file__).resolve().parents[1] / "d0" / "data"
CASES = [("1-hive", "all"), ("proto-hive", "none")]


@pytest.fixture(scope="module")
def registry(tmp_path_factory):
    d = tmp_path_factory.mktemp("registry")
    (d / "registry.json").write_text(json.dumps({"version": 1, "repositories": {"hive-record": {
        "fetch_urls": ["https://github.com/1-hive/hive-record.git"], "object_format": "sha1",
        "allowed_ref_patterns": ["refs/heads/main", "refs/tags/*"], "local_path": str(record_dir())}}}))
    return d


@pytest.mark.parametrize(("hive", "level"), CASES)
def test_export(tmp_path, registry, hive, level):
    log = DATA / f"{hive}.jsonl"
    if not log.is_file():
        pytest.skip(f"no {log} on this host")
    src = from_export(str(log), [], registry=str(registry / "registry.json"), cache=str(registry / "cache"))
    tree = tmp_path / hive
    m = build(src, tree, level=level)
    assert len(m["policies_seen"]) >= 4
    assert state_gaps(AtomsMap(), src.state, hive) == []
    back = read_back(tree)
    if level == "all":
        assert back == normalized(src.state)
    else:
        assert '"' not in (tree / STATE_FILE).read_text()
        assert agrees(back, src.state) == []
    for engine in ("cetta", "petta-1.0.4"):
        if not image_ok(ENGINES[engine].image):
            continue
        r = evaluate_many(tmp_path, [hive], [STATE_FILE, LIB_FILE], "!(board)", engine)[hive]
        from hiverecord import projections
        assert format_board(rows_of(r)) == projections.board(redacted_state(src.state, level)), engine
