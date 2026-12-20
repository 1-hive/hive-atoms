# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent query expectations from event JSON and hiverecord's fold.

No imports from the derived writer or query library. Counters and scans here are
analytics, not another fold: task state, ownership and spend come from hiverecord.
"""
from collections import defaultdict
from datetime import datetime


def us(value):
    return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() * 1_000_000)


def model(event, events, role):
    explicit = event['data'].get('ext', {}).get('model')
    if explicit:
        return 'model:' + explicit
    candidates = [e for e in events if e['type'] == 'route.decided'
                  and e['data'].get('task') == event.get('task')
                  and e['position'] <= event['position']
                  and e['data'].get('attempt', '').rsplit('.', 2)[-2:-1] == [role]]
    return 'model:' + candidates[-1]['data']['model'] if candidates else 'unknown'


def family(model_name):
    # Independent implementation of the documented side-source mapping.
    m = model_name.removeprefix('model:')
    for f, prefixes in [('claude', ('claude-', 'anthropic/claude-')),
                        ('gpt', ('gpt-', 'openai/gpt-', 'codex-', 'openai/codex-', 'o3', 'o4')),
                        ('gemini', ('gemini-', 'google/gemini-')),
                        ('deepseek', ('deepseek-', 'deepseek/')), ('qwen', ('qwen',)),
                        ('kimi', ('kimi-', 'moonshotai/kimi-')), ('glm', ('glm-', 'z-ai/glm-', 'zai/glm-'))]:
        if m.startswith(prefixes):
            return 'family:' + f
    return None


def expected(events, state, now):
    """Map (query name, arguments tuple) to JSON-shaped rows (order immaterial)."""
    out = defaultdict(list)
    simple = ['review-pairs', 'same-family-reviews', 'first-passes', 'attempts-by-route',
              'canary-lapsed', 'unauthorised-approvals', 'goal-spend']
    for name in simple:
        out[name, ()] = []
    for tid in state.get('tasks', {}):
        out['task-history', (tid,)] = [['history', e['position'], e['type'], 'actor:' + e['actor']['id']]
                                     for e in events if e.get('task') == tid]
    # Probe an absent id and month as well as populated ones.
    out['task-history', ('absent-task',)] = []
    out['first-pass-by', ('1900-01',)] = []
    out['standing', ('0',)] = []
    results = [e for e in events if e['type'] == 'task.result_posted']
    for r in results:
        siblings = [x for x in results if x.get('task') == r.get('task')]
        n = siblings.index(r) + 1
        rp, tid = r['position'], 'task:' + r['task']
        reviews = [e for e in events if e['type'] == 'review.recorded'
                   and e['data']['result_event'] == r['event_id']]
        superseder = siblings[n]['position'] if n < len(siblings) else float('inf')
        standings = [('reported', rp)]
        for v in reviews:
            am, rm = model(r, events, 'worker'), model(v, events, 'review')
            verdict, vp = v['data']['verdict'], v['position']
            out['review-pairs', ()].append(['review-pair', tid, n, rp, vp, am, rm, verdict])
            if family(am) and family(am) == family(rm):
                out['same-family-reviews', ()].append(['same-family', tid, n, rp, vp, family(am), am, rm, verdict])
            standings.append(('reviewed-passed' if verdict == 'passed' else 'reviewed-failed', vp))
        if superseder != float('inf'):
            standings.append(('superseded', superseder))
        standings.extend(('accepted', e['position']) for e in events if e['type'] == 'task.closed'
                         and e.get('task') == r['task'] and rp < e['position'] < superseder)
        out['standing', (str(rp),)] = [['result-standing', rp, s, p] for s, p in standings]
        latest = max(standings, key=lambda x: x[1])
        out['standing', (str(rp),)].append(['result-standing-now', rp, *latest])
        if n == 1 and reviews:
            v = reviews[0]
            month = v['recorded_at'][:7]
            passed = v['data']['verdict'] == 'passed'
            out['first-pass-by', (month,)].append(['first-pass', tid, passed])
            out['first-passes', ()].append(['first-pass', tid, passed, int(month.replace('-', ''))])
    decisions = [e for e in events if e['type'] == 'route.decided']
    groups = defaultdict(list)
    for e in decisions:
        groups[e['data']['attempt']].append(e)
    for aid, ds in groups.items():
        d, start = ds[-1]['data'], ds[0]['position']
        parts = aid.rsplit('.', 2)
        role = parts[-2] if len(parts) == 3 and parts[0] == d['task'] and parts[-1].isdigit() else 'unknown'
        ends = [g[0]['position'] for other, g in groups.items() if other != aid
                and g[0]['data']['task'] == d['task'] and other.rsplit('.', 2)[-2:-1] == [role]
                and g[0]['position'] > start]
        end = min(ends, default=float('inf'))
        span = [e for e in events if e.get('task') == d['task'] and start <= e['position'] < end]
        outcomes = {'review.recorded': lambda e: e['data']['verdict'], 'task.cancelled': lambda e: 'cancelled'}
        if role == 'worker':
            outcomes.update({k: (lambda e, val=v: val) for k, v in {
                'task.result_posted': 'result', 'task.closed': 'closed', 'task.restarted': 'restarted',
                'task.reassigned': 'reassigned', 'task.released': 'released', 'task.declined': 'declined'}.items()})
        if role not in ('worker', 'review'):
            outcomes = {}
        marks = [outcomes[e['type']](e) for e in span if e['type'] in outcomes]
        cost_types = {'worker': ('task.reported', 'task.result_posted', 'task.blocked'),
                      'review': ('review.recorded',)}.get(role, ())
        tokens = sum(e['data'].get('ext', {}).get('cost', {}).get('tokens', 0) for e in span
                     if e['type'] in cost_types)
        if 'route_id' in d and 'tier' in d:
            out['attempts-by-route', ()].append(['attempt-row', 'route:' + d['route_id'], 'att:' + aid,
                'task:' + d['task'], d['tier'], marks[-1] if marks else 'none', tokens])
    pins = [e['position'] for e in events if e['type'] == 'route.table_pinned']
    if pins:
        for route in {e['data']['route_id'] for e in decisions}:
            last = max(e['position'] for e in decisions if e['data']['route_id'] == route)
            if last > pins[-1] and not any(e['type'] == 'route.canary_recorded'
                    and e['data']['route_id'] == route and e['position'] > pins[-1] for e in events):
                out['canary-lapsed', ()].append(['lapsed', 'route:' + route, last])
    out['stale-candidates', (str(now),)] = []
    for tid, t in state.get('tasks', {}).items():
        field = {'assigned': 'accept_within_seconds', 'in_progress': 'checkin_every_seconds'}.get(t['status'])
        interval = (t.get('ext', {}).get('lease') or {}).get(field)
        if t.get('owner') and interval is not None:
            anchor = t.get('assigned_at') if t['status'] == 'assigned' else t['last_activity']['at']
            deadline = us(anchor) + interval * 1_000_000
            if now > deadline:
                out['stale-candidates', (str(now),)].append(['stale', 'task:' + tid, 'actor:' + t['owner'], t['status'], deadline])
    for e in events:
        if e['type'] in ('goal.approved', 'goal.accepted', 'proposal.approved', 'exception.granted') and not e.get('cause', {}).get('event'):
            out['unauthorised-approvals', ()].append(['unauthorised', e['position'], e['type'], 'actor:' + e['actor']['id'],
                                                   'external' if e.get('cause', {}).get('external') else 'none'])
    out['goal-spend', ()] = [['goal-spent', 'goal:' + gid, g['spent']['tokens'], g['spent']['usd_micros']]
                           for gid, g in state.get('goals', {}).items()]
    return dict(out)
