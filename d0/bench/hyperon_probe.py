#!/usr/bin/env python3
"""Hyperon Experimental (pip hyperon 0.2.10): does `match` fail past ~1,000 atoms? (issue #1076)

Runs inside localhost/d0-hyperon:0.2.10. Each case is a child process, so a
Rust panic or a segfault is recorded instead of killing the probe.
  A) the issue's minimal repro: N distinct (object oI) atoms, then match.
  B) the first N real facts of a fact file, then (ev $p task.reported) and
     (ev-task $p T): answers checked against a Python count of the same lines.
usage: hyperon_probe.py FACTFILE
"""
import json, re, subprocess, sys

CHILD = r'''
import sys, json, re
from hyperon import MeTTa
mode, n, path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
m = MeTTa()
if mode == "A":
    for i in range(n):
        m.run(f"(object o{i})")
    r = m.run("!(match &self (object $o) $o)")
    print(json.dumps({"got": len(r[0])}))
else:
    lines = open(path).read().splitlines()[:n]
    m.run("\n".join(lines))
    r1 = m.run("!(match &self (ev $p task.reported) $p)")
    t = next((l.split()[2][:-1] for l in lines if l.startswith("(ev-task ")), "task:none")
    r2 = m.run(f"!(match &self (ev-task $p {t}) $p)")
    print(json.dumps({"got": len(r1[0]), "got_t": len(r2[0]), "t": t}))
'''


def case(mode, n, path):
    p = subprocess.run([sys.executable, '-c', CHILD, mode, str(n), path], capture_output=True, text=True, timeout=900)
    last = (p.stdout.strip().splitlines() or [''])[-1]
    try:
        out = json.loads(last)
    except ValueError:
        out = {}
    err = p.stderr.strip().splitlines()
    return p.returncode, out, (err[-1] if err else '')


def main():
    path = sys.argv[1]
    lines = open(path).read().splitlines()
    res = []
    for n in (1000, 1023, 1024, 1025, 2000):
        rc, out, err = case('A', n, path)
        res.append({'case': 'A-object', 'n': n, 'rc': rc, 'expected': n, **out, 'ok': rc == 0 and out.get('got') == n, 'err': err[-200:]})
        print(json.dumps(res[-1]), flush=True)
    for n in (500, 1000, 2000, 2500, 3000, 3500, 4000, 5000, 45234):
        sub = lines[:n]
        exp = sum(1 for l in sub if re.fullmatch(r'\(ev \d+ task\.reported\)', l))
        t = next((l.split()[2][:-1] for l in sub if l.startswith('(ev-task ')), 'task:none')
        exp_t = sum(1 for l in sub if l.startswith('(ev-task ') and l.split()[2][:-1] == t)
        keys = set()
        for l in sub:
            keys.update(re.findall(r'"(?:[^"\\]|\\.)*"|[^\s()]+', l))
        rc, out, err = case('B', n, path)
        res.append({'case': 'B-real', 'n': n, 'distinct_tokens': len(keys), 'rc': rc, 'expected': exp, 'expected_t': exp_t, **out,
                    'ok': rc == 0 and out.get('got') == exp and out.get('got_t') == exp_t, 'err': err[-200:]})
        print(json.dumps(res[-1]), flush=True)
    print('D0JSON ' + json.dumps(res))


if __name__ == '__main__':
    main()
