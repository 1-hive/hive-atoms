#!/usr/bin/env python3
"""Tables for RESULT.md from data/results.json, data/probe.json, data/hyperon.out."""
import json, os

D0 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = json.load(open(os.path.join(D0, 'data', 'results.json')))
META = json.load(open(os.path.join(D0, 'data', 'facts', 'meta.json')))
ENGINES = ['petta-1.0.4', 'petta-1.1.0', 'cetta', 'cetta-he']
SETS = ['s5k', 's40k', 's130k', 's1m']
VARIANTS = ['sym-field', 'sym-gen', 'str-field', 'str-gen']
QS = ['q1', 'q2', 'q3', 'q4', 'q5']


def cell(e, s, v, q):
    return R.get(f'{e}|{s}|{v}|{q}')


def fmt_load(r):
    if r is None:
        return 'n/m'
    if r['rc'] != 0 or r['wall'] is None:
        return 'timeout' if r['rc'] == 124 else f"fail rc={r['rc']}"
    return f"{r['wall']:.1f}s" + ('' if r['ok'] else ' WRONG')


def fmt_q(r, base):
    if r is None:
        return 'n/m'
    if r['rc'] != 0 or r['wall'] is None:
        return 'timeout' if r['rc'] == 124 else f"fail rc={r['rc']}"
    d = r['wall'] - base if base is not None else r['wall']
    t = '<0.1' if d < 0.1 else f'{d:.1f}'
    return t + ('' if r['ok'] else ' WRONG')


def label(s):
    return f"{s} ({META[s]['facts']:,} facts, {META[s]['bytes']['sym-field'] / 1e6:.1f} MB)"


print('### Cold load + five queries, ids as prefixed symbols, one predicate per field (sym-field)\n')
print('Load = wall time of one cold process that loads the file and answers a trivial query (median of 3; 1 at 1M). '
      'Query columns = extra wall time over that load, in seconds. Peak RSS is the largest seen in the cell.\n')
print('| Engine | Set | Load | Peak RSS | lookup | 2-join | 3-join | negative | collapse | answers |')
print('|---|---|---|---|---|---|---|---|---|---|')
for s in SETS:
    for e in ENGINES:
        q0 = cell(e, s, 'sym-field', 'q0')
        if q0 is None:
            continue
        base = q0['wall'] if q0 and q0['rc'] == 0 else None
        rs = [cell(e, s, 'sym-field', q) for q in QS]
        rss = max([x['rss_kb'] or 0 for x in [q0] + [r for r in rs if r]]) // 1024
        oks = sum(1 for r in [q0] + rs if r and r['ok'])
        print(f"| {e} | {s} | {fmt_load(q0)} | {rss} MB | " + ' | '.join(fmt_q(r, base) for r in rs) + f' | {oks}/6 |')

print('\n### Cold load by id form and fact shape (seconds; all four answers-checked)\n')
print('| Engine | Set | ' + ' | '.join(VARIANTS) + ' |')
print('|---|---|' + '---|' * len(VARIANTS))
for s in SETS:
    for e in ENGINES:
        row = [cell(e, s, v, 'q0') for v in VARIANTS]
        if all(x is None for x in row):
            continue
        print(f'| {e} | {s} | ' + ' | '.join(fmt_load(x) for x in row) + ' |')

print('\n### Correctness over all variants (cells with every answer equal to the Python value)\n')
print('| Engine | ' + ' | '.join(SETS) + ' |')
print('|---|' + '---|' * len(SETS))
for e in ENGINES:
    cols = []
    for s in SETS:
        cs = [cell(e, s, v, q) for v in VARIANTS for q in ['q0'] + QS]
        cs = [c for c in cs if c is not None]
        cols.append(f"{sum(c['ok'] for c in cs)}/{len(cs)}" if cs else 'n/m')
    print(f'| {e} | ' + ' | '.join(cols) + ' |')

print('\n### Sets\n')
for s in SETS:
    m = META[s]
    print(f"- {label(s)}: {m['events']:,} events; answer sizes {m['counts']}")

p = os.path.join(D0, 'data', 'probe.json')
if os.path.exists(p):
    P = json.load(open(p))
    print('\n### Symbol and string probe\n')
    for e, r in P.items():
        bad = [k for k, v in r['cases'].items() if not v]
        esc = [k for k, v in r['string_escapes'].items() if not v]
        print(f"- {e}: {'all ' + str(len(r['cases'])) + ' cases pass' if not bad else 'fails: ' + ', '.join(bad)}"
              f"; string escapes failing: {', '.join(esc) or 'none'}")
h = os.path.join(D0, 'data', 'hyperon.out')
if os.path.exists(h):
    print('\n### Hyperon Experimental 0.2.10\n')
    for l in open(h):
        if l.startswith('{'):
            r = json.loads(l)
            print(f"- {r['case']} n={r['n']}" + (f" (distinct tokens {r['distinct_tokens']})" if 'distinct_tokens' in r else '')
                  + f": {'ok' if r['ok'] else 'FAIL rc=' + str(r['rc']) + ' ' + r['err']}")

sl = [(k, v) for k, v in R.items() if k.split('|')[1].startswith('p') or '-stack' in k]
if sl:
    print('\n### Prefix slices of the 1M set, sym-field, cold load (PeTTa: 3 runs at 150k–250k, 1 run above; CeTTa: 1 run)\n')
    print('| Engine | Slice | Load (median) | Peak RSS | runs (s) |')
    print('|---|---|---|---|---|')
    order = {'p150k': -2, 'p200k': -1, 'p250k': 0, 'p400k': 1, 'p500k': 2, 'p700k': 3, 's1m': 4}
    for k, v in sorted(sl, key=lambda kv: (kv[0].split('|')[0], order.get(kv[0].split('|')[1], 9))):
        e, s, _, q = k.split('|')
        print(f"| {e} | {s} | {fmt_load(v)} | {(v['rss_kb'] or 0) // 1024} MB | {', '.join(str(w) for w in v['walls'])} |")
