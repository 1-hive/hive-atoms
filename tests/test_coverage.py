# SPDX-License-Identifier: GPL-3.0-or-later
"""atoms-map.json covers every field of the three profiles' policy trees and every
field of the fold state (plan D1 acceptance 4)."""

from __future__ import annotations

import json
from pathlib import Path

from hiveatoms.coverage import default_policy_root, log_gaps, stale_entries, uncovered
from hiveatoms.fixtures import fixture_path, fixtures, positions
from hiveatoms.mapping import AtomsMap, default_map_path

STATES = [fixture_path(n) / "expected" / f"state@{p}.json" for n in fixtures() for p in positions(n)]


def test_no_uncovered_field():
    assert uncovered(states=STATES) == []


def test_no_stale_entry():
    amap = AtomsMap()
    _, seen = log_gaps(amap, default_policy_root())
    assert stale_entries(amap, seen) == []


def test_a_gap_is_listed(tmp_path):
    raw = json.loads(default_map_path().read_text())
    raw["log"]["text"]["prose"].remove("task.noted.message")
    raw["state"]["types"]["int"].remove("task.revision")
    p = tmp_path / "atoms-map.json"
    p.write_text(json.dumps(raw))
    gaps = uncovered(states=STATES[:5], amap=AtomsMap(Path(p)))
    assert any(g.startswith("log task.noted.message") for g in gaps)
    assert any(g.startswith("state task.revision") for g in gaps)
