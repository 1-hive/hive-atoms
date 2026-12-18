#!/usr/bin/env python3
"""D0 bench driver: every engine x set x idform x shape x query, in rootless Podman.

Each run is one cold process: facts file + one query file, concatenated.
q0 is a trivial query: its time is the cold load. q1..q5 times are reported
as (run time - median q0 time) for the same cell. Answers are checked against
data/facts/<set>.expected.json (computed in Python by project.py).

usage: bench.py [--engines a,b] [--sets s5k,s40k] [--reps N] [--reps-1m N] [--out FILE]
"""
import argparse, json, os, re, statistics, subprocess, sys, time

D0 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTS = os.path.join(D0, 'data', 'facts')
BENCH = os.path.join(D0, 'bench')
IMAGES = {
    'petta-1.0.4': ('localhost/d0-petta:1.0.4', 'petta'),
    'petta-1.1.0': ('localhost/d0-petta:1.1.0', 'petta'),
    'cetta': ('localhost/d0-cetta:a9b3a81', 'cetta'),
    'cetta-he': ('localhost/d0-cetta:a9b3a81', 'cetta-he'),
}
SETS = ['s5k', 's40k', 's130k', 's1m']
VARIANTS = ['sym-field', 'sym-gen', 'str-field', 'str-gen']
QUERIES = ['q0', 'q1', 'q2', 'q3', 'q4', 'q5']
INT = re.compile(r'(?<![\w:.\-"])-?\d+(?![\w:.\-"])')
TASK = re.compile(r'task:[A-Za-z0-9._\-]+')


STACK = '8g'      # PeTTa's run.sh default; --stack overrides


def run(engine, facts, query, timeout):
    image, eng = IMAGES[engine]
    cmd = ['podman', 'run', '--rm', '--network=none', '--memory=40g', '-e', f'D0_TIMEOUT={timeout}', '-e', f'D0_STACK={STACK}',
           '-v', f'{FACTS}:/facts:ro', '-v', f'{BENCH}:/bench:ro', image,
           '/bench/run1.sh', eng, f'/facts/{facts}', f'/facts/{query}']
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 120)
    o = p.stdout
    rc = int(re.search(r'D0RC (\d+)', o).group(1)) if 'D0RC' in o else -1
    m = re.search(r'D0TIME ([\d.]+) (\d+)', o)
    wall, rss = (float(m.group(1)), int(m.group(2))) if m else (None, None)
    out = o.split('D0OUT\n', 1)[-1].split('\nD0ERR', 1)[0] if 'D0OUT' in o else ''
    err = o.split('D0ERR\n', 1)[-1] if 'D0ERR' in o else p.stderr
    return {'rc': rc, 'wall': wall, 'rss_kb': rss, 'out': out, 'err': err.strip()[-1500:]}


def check(q, out, exp):
    if q == 'q0':
        return 'hive.initialized' in out
    if q == 'q4':
        got = sorted(t for t in TASK.findall(out))
        return got == exp['q4']
    got = sorted(int(x) for x in INT.findall(out))
    return got == exp[q]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--engines', default=','.join(IMAGES))
    ap.add_argument('--sets', default=','.join(SETS))
    ap.add_argument('--variants', default=','.join(VARIANTS))
    ap.add_argument('--queries', default=','.join(QUERIES))
    ap.add_argument('--reps', type=int, default=3)
    ap.add_argument('--reps-1m', type=int, default=1)
    ap.add_argument('--timeout', type=int, default=600)
    ap.add_argument('--out', default=os.path.join(D0, 'data', 'results.json'))
    ap.add_argument('--stack', default='8g', help='PeTTa --stack_limit (run.sh uses 8g)')
    ap.add_argument('--tag', default='', help='suffix for result keys, e.g. -stack32g')
    a = ap.parse_args()
    global STACK
    STACK = a.stack
    res = json.load(open(a.out)) if os.path.exists(a.out) else {}
    for s in a.sets.split(','):
        ep = os.path.join(FACTS, f'{s}.expected.json')
        exp = json.load(open(ep)) if os.path.exists(ep) else {}
        for engine in a.engines.split(','):
            for v in a.variants.split(','):
                for q in a.queries.split(','):
                    key = f'{engine}{a.tag}|{s}|{v}|{q}'
                    reps = a.reps_1m if s == 's1m' else a.reps
                    runs = []
                    for i in range(reps):
                        r = run(engine, f'{s}-{v}.metta', f'{s}-{v}.q/{q}.metta', a.timeout)
                        r['ok'] = r['rc'] == 0 and check(q, r['out'], exp)
                        runs.append(r)
                        if r['rc'] != 0 or r['wall'] is None:
                            break      # a failure repeats; don't spend time on it
                    walls = [r['wall'] for r in runs if r['wall'] is not None]
                    rec = {'wall': statistics.median(walls) if walls else None,
                           'walls': walls,
                           'rss_kb': max((r['rss_kb'] or 0) for r in runs),
                           'rc': runs[-1]['rc'], 'ok': all(r['ok'] for r in runs),
                           'out_head': runs[-1]['out'][:300], 'err': runs[-1]['err'][-600:]}
                    res[key] = rec
                    print(f"{key:45s} rc={rec['rc']} ok={rec['ok']} wall={rec['wall']} rss={rec['rss_kb']//1024 if rec['rss_kb'] else None}MB"
                          + ('' if rec['ok'] else f"  ERR: {rec['err'][-200:]!r} OUT: {rec['out_head'][:120]!r}"), flush=True)
                    json.dump(res, open(a.out, 'w'), indent=1, sort_keys=True)


if __name__ == '__main__':
    main()
