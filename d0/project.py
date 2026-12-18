#!/usr/bin/env python3
"""D0 throwaway projector: record export (JSONL) -> MeTTa fact files.

Writes, for each dataset, 2 id forms x 2 fact shapes:
  idform  sym : task:g1-1-pool          str : "task:g1-1-pool"
  shape   field: (review.recorded.verdict 3464 passed)
          gen  : (ev-d 3464 review.recorded.verdict passed)
The envelope facts (ev, ev-actor, ev-class, ev-at, ev-task, ev-goal, ev-basis,
ev-cause, ev-via, ev-ref, pin) are the same in both shapes.

Not schema-driven (that is D1/D2): field typing is a heuristic good enough to
exercise the engines. Text level: 1-hive "all" (strings), proto-hive "none"
(hash + length), as plan s2.7. Gateway refusals keep code/type/task/by only.

Also writes the queries (per idform/shape) and the expected answers, computed
here in Python from the same facts, to data/facts/<dataset>.expected.json.

Usage: project.py DATADIR   (reads DATADIR/1-hive.jsonl, DATADIR/proto-hive.jsonl)
"""
import hashlib, json, os, re, sys
from datetime import datetime

UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
ENUM = re.compile(r'^[a-z][a-z0-9_]*(-[a-z0-9_]+)*$')
DIGEST = re.compile(r'^(sha256|sha1|ed25519):[A-Za-z0-9_-]+$')
TS = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$')
# last key (or full path suffix) -> id kind
ID_KEYS = {'to': 'actor', 'reviewer': 'actor', 'actor_id': 'actor', 'by.id': 'actor',
           'task': 'task', 'goal': 'goal', 'project': 'project', 'route_id': 'route',
           'model': 'model', 'ext.model': 'model', 'pinned_model': 'model',
           'observed_models': 'model', 'attempt': 'att', 'proposal_id': 'proposal',
           'repository': 'repo', 'ext.repos': 'repo', 'pool': 'pool', 'harness': 'harness'}
TEXT_LEVEL = {'1-hive': 'all', 'proto-hive': 'none'}


def h12(s):
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def epoch(ts):
    return int(datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp())


def mstr(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t') + '"'


class Val:
    """A typed value; rendered per id form."""
    __slots__ = ('k', 'v')

    def __init__(self, k, v):
        self.k, self.v = k, v      # k: int | sym | id | str

    def render(self, idform):
        if self.k == 'int':
            return str(self.v)
        if self.k == 'sym':
            return self.v
        if self.k == 'id':
            return self.v if idform == 'sym' else mstr(self.v)
        return mstr(self.v)

    def key(self):                 # canonical comparable value for expected answers
        return self.v


IDCHARS = re.compile(r'^[A-Za-z0-9._:/@+-]+$')


def I(kind, v):
    # an id must be one token: no space, paren, quote or ';' (which starts a comment)
    if not IDCHARS.match(v):
        raise ValueError(f'not an id: {kind}:{v!r}')
    return Val('id', f'{kind}:{v}')


def project(events, hive):
    """-> list of (position, [ (pred, [Val...]) ...]) in position order; pins dict."""
    level = TEXT_LEVEL[hive]
    pos_of = {e['event_id']: e['position'] for e in events}
    pins = {}
    out = []

    def text(pred, p, s, facts):
        if level == 'all':
            facts.append((pred, [Val('int', p), Val('str', s)]))
        else:
            facts.append((pred, [Val('int', p), Val('sym', 'h:' + h12(s))]))
            facts.append((pred + '.len', [Val('int', p), Val('int', len(s))]))

    def typed(path, v):
        if isinstance(v, bool):
            return Val('sym', 'True' if v else 'False')
        if isinstance(v, int):
            return Val('int', v)
        if UUID.match(v):
            return Val('int', pos_of[v]) if v in pos_of else I('event', v)
        last = path.split('.')[-1]
        two = '.'.join(path.split('.')[-2:])
        kind = ID_KEYS.get(two) or ID_KEYS.get(last)
        if kind and IDCHARS.match(v):
            return I(kind, v)          # an id-like field holding free text falls through to text
        if DIGEST.match(v):
            return Val('id', v)
        if TS.match(v):
            return Val('int', epoch(v))
        if ENUM.match(v) and len(v) <= 32:
            return Val('sym', v)
        return None                # text

    for e in events:
        p = e['position']
        t = e['type']
        F = []
        F.append(('ev', [Val('int', p), Val('sym', t)]))
        F.append(('ev-actor', [Val('int', p), I('actor', e['actor']['id'])]))
        F.append(('ev-class', [Val('int', p), Val('sym', e['actor']['class'])]))
        F.append(('ev-at', [Val('int', p), Val('int', epoch(e['recorded_at']))]))
        if e.get('task'):
            F.append(('ev-task', [Val('int', p), I('task', e['task'])]))
        if e.get('goal'):
            F.append(('ev-goal', [Val('int', p), I('goal', e['goal'])]))
        F.append(('ev-basis', [Val('int', p), Val('int', e['basis'])]))
        c = e.get('cause') or {}
        if 'event' in c and c['event'] in pos_of:
            F.append(('ev-cause', [Val('int', p), Val('int', pos_of[c['event']])]))
        if 'external' in c:
            x = c['external']
            if level == 'all':
                F.append(('ev-cause-ext', [Val('int', p), Val('str', x)]))
            else:
                F.append(('ev-cause-ext', [Val('int', p), Val('id', x.split(':')[0] + ':' + h12(x))]))
        if e.get('via'):
            F.append(('ev-via', [Val('int', p), I('via', e['via'])]))
        for r in e.get('refs', []):
            pin = r.get('pin') or {}
            pid = h12(json.dumps([pin.get('repository'), pin.get('commit_oid'), pin.get('path')]))
            F.append(('ev-ref', [Val('int', p), Val('sym', r['rel']), I('pin', pid)]))
            if pid not in pins:
                args = [I('pin', pid), I('repo', pin.get('repository', '')), Val('id', pin.get('commit_oid', ''))]
                if pin.get('path'):
                    args.append(Val('str', pin['path']))
                pins[pid] = (p, args)
        # data fields
        data = e['data']
        if t == 'gateway.rejected':
            data = {k: data[k] for k in ('code', 'by') if k in data}
            rf = e['data'].get('refused') or {}
            data['refused'] = {k: rf[k] for k in ('type', 'task') if k in rf}

        def walk(path, v):
            if isinstance(v, dict):
                for k in sorted(v):
                    walk(f'{path}.{k}' if path else k, v[k])
            elif isinstance(v, list):
                for x in v:
                    walk(path, x)
            elif v is None:
                return
            else:
                pred = f'{t}.{path}'
                tv = typed(path, v)
                if tv is None:
                    text(pred, p, v, F)
                else:
                    F.append((pred, [Val('int', p), tv]))
        walk('', data)
        out.append((p, F))
    # pins appear right after the event that first cites them, to keep files position-sorted
    pin_by_pos = {}
    for pid, (p, args) in pins.items():
        pin_by_pos.setdefault(p, []).append(('pin', args))
    out = [(p, F + pin_by_pos.get(p, [])) for p, F in out]
    return out


def render_fact(pred, args, idform, shape):
    if shape == 'gen' and '.' in pred and pred not in ('ev', 'pin'):
        # generic: (ev-d pos path value)
        return f'(ev-d {args[0].render(idform)} {pred} {" ".join(a.render(idform) for a in args[1:])})'
    return f'({pred} {" ".join(a.render(idform) for a in args)})'


# ---------------------------------------------------------------- datasets
def renumber(proj, k, off):
    """Copy k of a projected log: positions +k*off, every id gets suffix -rK."""
    if k == 0:
        return proj
    res = []
    for p, F in proj:
        G = []
        for pred, args in F:
            na = []
            for i, a in enumerate(args):
                if a.k == 'int' and (i == 0 and pred != 'pin' or pred in ('ev-basis', 'ev-cause') or pred.endswith('result_event')):
                    na.append(Val('int', a.v + k * off))
                elif a.k == 'id':
                    na.append(Val('id', f'{a.v}-r{k}'))
                else:
                    na.append(a)
            G.append((pred, na))
        res.append((p + k * off, G))
    return res


def flat(proj):
    return [(p, pred, args) for p, F in proj for pred, args in F]


def expected(facts):
    """Python reference answers for the five queries (values are canonical keys)."""
    ev = {}; task = {}; actor = {}; res_ev = {}; verdict = {}
    by_task = {}
    for p, pred, a in facts:
        if pred == 'ev': ev[a[0].v] = a[1].v
        elif pred == 'ev-task': task[a[0].v] = a[1].v; by_task.setdefault(a[1].v, []).append(a[0].v)
        elif pred == 'ev-actor': actor[a[0].v] = a[1].v
        elif pred == 'review.recorded.result_event': res_ev[a[0].v] = a[1].v
        elif pred == 'review.recorded.verdict': verdict[a[0].v] = a[1].v
    # T: task with most review.recorded; A: actor with most task.result_posted
    rc = {}
    for q, ty in ev.items():
        if ty == 'review.recorded' and q in task:
            n, m = rc.get(task[q], (0, 0))
            rc[task[q]] = (n + (verdict.get(q) == 'passed'), m + 1)
    T = max(sorted(rc), key=lambda k: rc[k])   # most passed reviews, then most reviews
    ac = {}
    for q, ty in ev.items():
        if ty == 'task.result_posted':
            ac[actor[q]] = ac.get(actor[q], 0) + 1
    A = max(sorted(ac), key=lambda k: ac[k])
    q1 = sorted(by_task[T])
    q2 = sorted(q for q in by_task[T] if verdict.get(q) == 'passed')
    q3 = sorted(q for q, ty in ev.items() if ty == 'review.recorded' and q in res_ev and actor.get(res_ev[q]) == A)
    closed = {task[q] for q, ty in ev.items() if ty == 'task.closed' and q in task}
    created = [task[q] for q, ty in ev.items() if ty == 'task.created' and q in task]
    q4 = sorted(t for t in created if t not in closed)
    q5 = sorted(q for q, ty in ev.items() if ty == 'task.reported')
    return {'T': T, 'A': A, 'facts': len(facts), 'events': len(ev),
            'q1': q1, 'q2': q2, 'q3': q3, 'q4': q4, 'q5': q5}


def queries(exp, idform, shape):
    r = lambda v: v if idform == 'sym' else mstr(v)
    T, A = r(exp['T']), r(exp['A'])
    verdict = '(review.recorded.verdict $p passed)' if shape == 'field' else '(ev-d $p review.recorded.verdict passed)'
    resev = '(review.recorded.result_event $p $r)' if shape == 'field' else '(ev-d $p review.recorded.result_event $r)'
    return {
        'q1': f'!(match &self (ev-task $p {T}) $p)',
        'q2': f'!(match &self (, (ev-task $p {T}) {verdict}) $p)',
        'q3': f'!(match &self (, (ev $p review.recorded) {resev} (ev-actor $r {A})) $p)',
        'q4': ('!(match &self (, (ev $p task.created) (ev-task $p $t)) '
               '(if (== (collapse (match &self (, (ev-task $q $t) (ev $q task.closed)) $q)) ()) $t (empty)))'),
        'q5': '!(collapse (match &self (ev $p task.reported) $p))',
        'q0': '!(match &self (ev 1 $t) $t)',
    }


def main():
    d = sys.argv[1]
    outdir = os.path.join(d, 'facts'); os.makedirs(outdir, exist_ok=True)
    logs = {}
    for hive in ('1-hive', 'proto-hive'):
        evs = [json.loads(l) for l in open(os.path.join(d, f'{hive}.jsonl'))]
        evs.sort(key=lambda e: e['position'])
        logs[hive] = project(evs, hive)
    one, proto = flat(logs['1-hive']), flat(logs['proto-hive'])
    # s5k: a position prefix of 1-hive (the slicing mechanism of s2.3) of about 5,000 facts
    cut = one[min(5000, len(one)) - 1][0]
    s5k = [f for f in one if f[0] <= cut]
    # s1m: proto-hive repeated with renumbered positions and suffixed ids, to >= 1,000,000
    off = 10 ** (len(str(logs['proto-hive'][-1][0])) + 0)
    big, k = [], 0
    while len(big) < 1_000_000:
        big += flat(renumber(logs['proto-hive'], k, off)); k += 1
    big = big[:1_000_000]
    # keep whole events only: drop the trailing partial event
    last = big[-1][0]
    big = [f for f in big if f[0] != last]
    sets = {'s5k': s5k, 's40k': one, 's130k': proto, 's1m': big}
    meta = {}
    for name, facts in sets.items():
        exp = expected(facts)
        meta[name] = {k: exp[k] for k in ('T', 'A', 'facts', 'events')}
        meta[name]['counts'] = {q: len(exp[q]) for q in ('q1', 'q2', 'q3', 'q4', 'q5')}
        json.dump(exp, open(os.path.join(outdir, f'{name}.expected.json'), 'w'))
        for idform in ('sym', 'str'):
            for shape in ('field', 'gen'):
                fn = os.path.join(outdir, f'{name}-{idform}-{shape}.metta')
                with open(fn, 'w') as fh:
                    for p, pred, args in facts:
                        fh.write(render_fact(pred, args, idform, shape) + '\n')
                qd = os.path.join(outdir, f'{name}-{idform}-{shape}.q')
                os.makedirs(qd, exist_ok=True)
                for q, txt in queries(exp, idform, shape).items():
                    open(os.path.join(qd, f'{q}.metta'), 'w').write(txt + '\n')
                meta[name].setdefault('bytes', {})[f'{idform}-{shape}'] = os.path.getsize(fn)
    json.dump(meta, open(os.path.join(outdir, 'meta.json'), 'w'), indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == '__main__':
    main()
