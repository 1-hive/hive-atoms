# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in 1-hive cross-check. Export and policy cache stay outside the repository.

HIVE_ATOMS_QUERY_EXPORT=/private/1-hive.jsonl pytest tests/test_query_export.py
HIVE_ATOMS_QUERY_REPORT=/private/check.json optionally saves aggregate evidence.
"""
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from log_builder import build_with_log
from query_oracle import expected, us
from test_queries import canonical, need

from hiveatoms.build import from_export
from hiveatoms.fixtures import record_dir
from hiveatoms.query import ask, to_json


def crosscheck(src, tree):
    build_with_log(src, tree, level='none')
    want = expected(src.events, src.state, us(src.events[-1]['recorded_at']))
    rows = {}
    for name in ('first-passes', 'attempts-by-route', 'goal-spend'):
        rows[name] = [to_json(r) for r in ask(tree, name, [])]
        assert canonical(rows[name]) == canonical(want[name, ()]), name
    rows['unauthorised-approvals'] = [to_json(r) for r in ask(tree, 'unauthorised-approvals', [])]
    assert canonical(rows['unauthorised-approvals']) == canonical(want['unauthorised-approvals', ()])
    task_ids = sorted({e['task'] for e in src.events if e.get('task')})
    for task in [*task_ids[:1], *task_ids[len(task_ids) // 2:len(task_ids) // 2 + 1], *task_ids[-1:]]:
        got = [to_json(r) for r in ask(tree, 'task-history', [task])]
        assert canonical(got) == canonical(want['task-history', (task,)]), task
    # Cost is independently added from the event extensions, then compared with
    # the fold and the query. No budget/projection state is reconstructed here.
    event_spend = defaultdict(lambda: [0, 0])
    for e in src.events:
        task = src.state.get('tasks', {}).get(e.get('task'), {})
        goal = task.get('goal')
        cost = e['data'].get('ext', {}).get('cost', {})
        if goal:
            event_spend[goal][0] += cost.get('tokens', 0)
            event_spend[goal][1] += cost.get('usd_micros', 0)
    spend = []
    for _, gid, tokens, dollars in rows['goal-spend']:
        source = event_spend[gid.removeprefix('goal:')]
        assert [tokens, dollars] == source, gid
        spend.append({'goal': gid, 'ours': [tokens, dollars], 'source': source, 'difference': [0, 0]})
    route_counts = Counter(r[1] for r in rows['attempts-by-route'])
    decision_counts = Counter('route:' + e['data']['route_id'] for e in src.events if e['type'] == 'route.decided')
    by_month = defaultdict(lambda: [0, 0])
    for _, _task, passed, month in rows['first-passes']:
        by_month[str(month)][0] += int(passed)
        by_month[str(month)][1] += 1
    source_months = defaultdict(lambda: [0, 0])
    for _, _task, passed, month in want['first-passes', ()]:
        source_months[str(month)][0] += int(passed)
        source_months[str(month)][1] += 1
    source_routes = Counter(r[1] for r in want['attempts-by-route', ()])
    raw_cost = Counter()
    for e in src.events:
        raw_cost[e['type']] += e['data'].get('ext', {}).get('cost', {}).get('tokens', 0)
    return {
        'head': src.state['hive']['head'], 'log_digest': src.info['log_digest'],
        'first_pass': {'ours': dict(by_month), 'source': dict(source_months), 'difference': 0},
        'attempts': {'ours': dict(sorted(route_counts.items())),
                     'source_unique': dict(sorted(source_routes.items())),
                     'decision_events': dict(sorted(decision_counts.items())),
                     'unique_attempts': len(rows['attempts-by-route']),
                     'decision_count': sum(decision_counts.values())},
        'spend': spend,
        'cost_tokens': {'routed_attempts': sum(r[-1] for r in rows['attempts-by-route']),
                        'all_event_extensions': sum(raw_cost.values()), 'by_event_type': dict(raw_cost)},
    }


def test_export_crosscheck(tmp_path):
    path = os.environ.get('HIVE_ATOMS_QUERY_EXPORT')
    if not path or not Path(path).is_file():
        pytest.skip('set HIVE_ATOMS_QUERY_EXPORT to a read-only 1-hive export outside git')
    need('cetta')
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps({'version': 1, 'repositories': {'hive-record': {
        'fetch_urls': ['https://github.com/1-hive/hive-record.git'], 'object_format': 'sha1',
        'allowed_ref_patterns': ['refs/heads/main', 'refs/tags/*'], 'local_path': str(record_dir())}}}))
    src = from_export(path, [], registry=str(registry), cache=str(tmp_path / 'cache'))
    report = crosscheck(src, tmp_path / 'tree')
    output = os.environ.get('HIVE_ATOMS_QUERY_REPORT')
    if output:
        dest = Path(output).resolve()
        assert not dest.is_relative_to(Path(__file__).resolve().parents[1]), 'keep export evidence outside git'
        dest.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
