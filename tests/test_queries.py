# SPDX-License-Identifier: GPL-3.0-or-later
"""Every named query on every fixture snapshot, independently checked on each engine."""
import json

import pytest
from conftest import image_ok
from log_stub import add_log
from query_oracle import expected, us

from hiveatoms.board import format_board, rows_of
from hiveatoms.build import build, from_export
from hiveatoms.engine import ENGINES, evaluate, native_bin
from hiveatoms.fixtures import fixture_path, fixtures, policy_dir, positions
from hiveatoms.query import ask, to_json

ENGINES_TO_TEST = ['cetta', 'petta-1.0.4', 'petta-1.1.0']
CASES = [(n, p) for n in fixtures() for p in positions(n)]


def need(engine):
    if not native_bin(engine) and not image_ok(ENGINES[engine].image):
        pytest.skip(f'{engine} is not installed')


def canonical(rows):
    return sorted(json.dumps(row, sort_keys=True) for row in rows)


@pytest.mark.parametrize('engine', ENGINES_TO_TEST)
@pytest.mark.parametrize(('name', 'position'), CASES)
def test_named_queries(tmp_path, name, position, engine):
    need(engine)
    from hiverecord.projections import board
    src = from_export(str(fixture_path(name) / 'log.jsonl'), [str(policy_dir())], at=position)
    m = build(src, tmp_path, level='all')
    add_log(tmp_path, src.events)
    now = us(src.events[-1]['recorded_at']) + 10**12
    for (query, args), want in expected(src.events, src.state, now).items():
        got = [to_json(row) for row in ask(tmp_path, query, list(args), engine=engine)]
        assert canonical(got) == canonical(want), (name, position, query, args, got, want)
    got = evaluate(tmp_path, [*m['layers']['state'], *m['lib']], '!(board)', engine)
    assert format_board(rows_of(got)) == board(src.state)
