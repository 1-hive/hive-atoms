# SPDX-License-Identifier: GPL-3.0-or-later
"""Made-up records exercise non-empty answers and temporal boundaries absent in fixtures."""
import json
import subprocess
import sys

import pytest
from log_builder import build_with_log
from test_queries import ENGINES_TO_TEST, need

from hiveatoms.atoms import parse_all
from hiveatoms.build import Source, build, check_tree
from hiveatoms.derived import DerivedError, derive
from hiveatoms.query import QueryError, ask, named_expr, run_query, to_json


def sample():
    events = []

    def ev(typ, data=None, task='demo', **extra):
        p = len(events) + 1
        events.append({'event_id': f'event-{p}', 'position': p, 'type': typ, 'data': data or {},
                       'recorded_at': f'2026-01-01T00:00:{p:02d}.000000Z',
                       'actor': {'id': 'demo-actor', 'class': 'worker'}, 'task': task, **extra})
        return events[-1]

    def decision(attempt, route, model):
        ev('route.decided', {'task': 'demo', 'attempt': attempt, 'route_id': route, 'tier': 'standard', 'model': model}, task=None)

    ev('task.created')                                               # 1
    ev('route.table_pinned', task=None)                              # 2
    decision('demo.worker.1', 'alpha', 'gpt-demo')                    # 3
    ev('task.reported', {'ext': {'cost': {'tokens': 7}}})             # 4
    ev('task.result_posted', {'ext': {'cost': {'tokens': 3}}})         # 5
    decision('demo.worker.1', 'beta', 'claude-demo')                  # 6 repeated decision, same attempt
    decision('demo.review.1', 'judge', 'gpt-review')                  # 7
    ev('review.recorded', {'result_event': 'event-5', 'verdict': 'failed', 'ext': {'cost': {'tokens': 2}}})  # 8
    ev('task.restarted')                                            # 9
    decision('demo.worker.2', 'alpha', 'claude-demo')                 # 10
    ev('task.result_posted', {'ext': {'cost': {'tokens': 11}}})        # 11
    decision('demo.review.2', 'judge', 'claude-review')               # 12
    ev('review.recorded', {'result_event': 'event-11', 'verdict': 'passed', 'ext': {'cost': {'tokens': 5}}}) # 13
    ev('task.closed')                                               # 14
    ev('route.canary_recorded', {'route_id': 'alpha', 'status': 'passed'}, task=None) # 15
    ev('goal.approved', task=None)                                  # 16
    ev('goal.approved', task=None, cause={'external': 'test:opaque'}) # 17
    ev('goal.approved', task=None, cause={'event': 'event-16'})       # 18
    return events, {'hive': {'head': len(events)}, 'tasks': {}, 'goals': {}}


@pytest.mark.parametrize('engine', ENGINES_TO_TEST)
def test_temporal_queries(tmp_path, engine):
    need(engine)
    events, state = sample()
    build_with_log(Source(state, {'from': 'test'}, events=events), tmp_path)
    assert check_tree(tmp_path) == []
    def rows(name, *args):
        return [to_json(x) for x in ask(tmp_path, name, list(args), engine=engine)]
    assert rows('review-pairs') == [
        ['review-pair', 'task:demo', 1, 5, 8, 'model:gpt-demo', 'model:gpt-review', 'failed'],
        ['review-pair', 'task:demo', 2, 11, 13, 'model:claude-demo', 'model:claude-review', 'passed']]
    assert len(rows('same-family-reviews')) == 2
    assert rows('first-pass-by', '2026-01') == [['first-pass', 'task:demo', False]]
    assert rows('attempts-by-route') == [
        ['attempt-row', 'route:alpha', 'att:demo.worker.2', 'task:demo', 'standard', 'closed', 11],
        ['attempt-row', 'route:beta', 'att:demo.worker.1', 'task:demo', 'standard', 'restarted', 10],
        ['attempt-row', 'route:judge', 'att:demo.review.1', 'task:demo', 'standard', 'failed', 2],
        ['attempt-row', 'route:judge', 'att:demo.review.2', 'task:demo', 'standard', 'passed', 5]]
    assert rows('canary-lapsed') == [['lapsed', 'route:beta', 6], ['lapsed', 'route:judge', 12]]
    assert rows('unauthorised-approvals') == [
        ['unauthorised', 16, 'goal.approved', 'actor:demo-actor', 'none'],
        ['unauthorised', 17, 'goal.approved', 'actor:demo-actor', 'external']]
    assert ['result-standing', 5, 'superseded', 11] in rows('standing', '5')
    assert ['result-standing-now', 11, 'accepted', 14] in rows('standing', '11')
    facts = parse_all((tmp_path / 'derived/durations.metta').read_text())
    assert [to_json(f) for f in facts] == [['task.seconds-to-close', 'task:demo', 13]]
    # An as-of tree must not see the later changed model or later review.
    prefix_state = {**state, 'hive': {'head': 5}}
    past = tmp_path / 'at/5'
    build(Source(prefix_state, {'from': 'test'}, events=events[:5]), past)
    assert ask(tmp_path, 'review-pairs', [], at=5, engine=engine) == []
    with pytest.raises(QueryError, match='no as-of tree'):
        ask(tmp_path, 'review-pairs', [], at=4, engine=engine)


def test_lease_boundaries_and_privacy(tmp_path):
    need('cetta')
    events, state = sample()
    state['tasks'] = {'pending': {'status': 'assigned', 'owner': 'w',
        'assigned_at': '2026-01-01T00:01:00.000000Z',
        'last_activity': {'at': '2026-01-01T00:00:00.000000Z'},
        'ext': {'lease': {'accept_within_seconds': 10}}}}
    build(Source(state, {'from': 'test'}, events=events), tmp_path)
    assert ask(tmp_path, 'stale-candidates', ['2026-01-01T00:01:10Z']) == []
    assert len(ask(tmp_path, 'stale-candidates', ['2026-01-01T00:01:10.000001Z'])) == 1
    # Invalid model/route identifiers are withheld, never exposed at level none.
    events[2]['data']['model'] = 'made up private model text'
    events[2]['data']['route_id'] = 'made up private route text'
    for lines in derive(events, state, 'none').values():
        assert '"' not in '\n'.join(lines)
        assert 'made up' not in '\n'.join(lines)
    a, b = tmp_path / 'a', tmp_path / 'b'
    for path in (a, b):
        build(Source(state, {'from': 'test'}, events=events), path)
    assert {str(p.relative_to(a)): p.read_bytes() for p in a.rglob('*') if p.is_file()} == {
        str(p.relative_to(b)): p.read_bytes() for p in b.rglob('*') if p.is_file()}


def test_query_cli_and_log_slice(tmp_path):
    need('cetta')
    events, state = sample()
    build(Source(state, {'from': 'test'}, events=events), tmp_path)
    with pytest.raises(QueryError, match='no log layer'):
        ask(tmp_path, 'task-history', ['demo'])
    build_with_log(Source(state, {'from': 'test'}, events=events), tmp_path)
    q = '(match &self (ev $p $t) (event $p $t))'
    sliced = run_query(tmp_path, q, task='demo', layers=['log'])
    assert len(sliced) == len([e for e in events if e.get('task') == 'demo'])
    assert run_query(tmp_path, q, goal='absent-goal', layers=['log']) == []
    assert run_query(tmp_path, q, at=len(events), layers=['log']) == run_query(tmp_path, q, layers=['log'])
    for invalid in ('', '(match', '(one) (two)'):
        with pytest.raises(QueryError):
            run_query(tmp_path, invalid)
    proc = subprocess.run([sys.executable, '-m', 'hiveatoms.cli', 'ask', 'first-pass-by', '2026-01',
                           '--tree', str(tmp_path), '--json'], capture_output=True, text=True, check=True)
    assert json.loads(proc.stdout) == ['first-pass', 'task:demo', False]
    proc = subprocess.run([sys.executable, '-m', 'hiveatoms.cli', 'query', q,
                          '--tree', str(tmp_path), '--layers', 'log', '--json'],
                          capture_output=True, text=True, check=True)
    assert len(proc.stdout.splitlines()) == len(events)
    for name, args in [('standing', ['-1']), ('first-pass-by', ['2026-13']), ('task-history', ['bad id']), ('unknown', [])]:
        with pytest.raises(QueryError):
            named_expr(name, args)


def test_derived_rejects_mismatched_prefix():
    events, state = sample()
    for prefix in ([], events[:-1]):
        with pytest.raises(DerivedError, match='the events end at'):
            derive(prefix, state, 'none')
