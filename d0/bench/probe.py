#!/usr/bin/env python3
"""Do `.`, `:`, `/`, `-` (and other id-ish tokens) survive load and match? Every engine.

Runs bench/probe.metta (each line a fact or a query with a known answer) and
compares each engine's answers with EXPECTED. Also runs each string-escape case
on its own so a parse failure is pinned to one character.
Writes data/probe.json and prints a summary.
"""
import json, os, re, subprocess, tempfile

D0 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH = os.path.join(D0, 'bench')
ENGINES = {'petta-1.0.4': ('localhost/d0-petta:1.0.4', 'petta'),
           'petta-1.1.0': ('localhost/d0-petta:1.1.0', 'petta'),
           'cetta': ('localhost/d0-cetta:a9b3a81', 'cetta'),
           'cetta-he': ('localhost/d0-cetta:a9b3a81', 'cetta-he')}
LABELS = ['task:g1-1-pool', 'actor:worker.claude.1', 'pin:9f2c41d07a3e', 'path:a/b/c.md', 'sha256:<64 hex>',
          'model:claude-opus-5-5', 'via:claude-code:worker.claude.1', 'F1 (uppercase)', '"task:g1-1-pool" (string)',
          'string with \\" \\\\ \\n ) ; é', '9f2c41d07a3e (digit-led)', '1-hive (digit-led)', 'review.recorded.verdict (dotted head)',
          'read back actor:worker.claude.1', 'read back the escaped string', 'read back 1-hive', '== on a matched id',
          '== on two symbols', '== on two strings', '_under (underscore-led)', "a'b (apostrophe)"]
EXPECTED = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12', '13', 'actor:worker.claude.1',
            '"quote \\" backslash \\\\ newline\n paren ) ; semicolon é"', '1-hive', 'true', 'yes', 'yes', '14', '15']
ESCAPES = {'\\"': 'a \\" b', '\\\\': 'a \\\\ b', '\\n': 'a\\nb', ')': 'a ) b', ';': 'a ; b', '(': 'a ( b', 'é': 'a é b'}


def run(engine, d, fname):
    image, eng = ENGINES[engine]
    p = subprocess.run(['podman', 'run', '--rm', '--network=none', '-v', f'{BENCH}:/bench:ro', '-v', f'{d}:/p:ro', image,
                        '/bench/run1.sh', eng, '/bench/empty.metta', f'/p/{fname}'], capture_output=True, text=True, timeout=300)
    o = p.stdout
    rc = int(re.search(r'D0RC (\d+)', o).group(1))
    out = o.split('D0OUT\n', 1)[1].split('\nD0ERR', 1)[0]
    err = o.split('D0ERR\n', 1)[1].strip()
    return rc, out, err


def answers(out, engine):
    """Split engine output into one answer per query (PeTTa prints raw newlines inside strings)."""
    out = out.strip()
    if engine == 'cetta-he':           # HE prints [a, b]; strings keep \n escaped
        return [x[1:-1].replace('\\n', '\n') for x in out.split('\n')]
    lines, res, buf = out.split('\n'), [], None
    for l in lines:                     # rejoin a string that spans lines
        if buf is not None:
            buf += '\n' + l
            if l.endswith('"'):
                res.append(buf); buf = None
        elif l.startswith('"') and not (len(l) > 1 and l.endswith('"') and not l.endswith('\\"')):
            buf = l
        else:
            res.append(l)
    return res


def main():
    result = {}
    with tempfile.TemporaryDirectory() as d:
        os.chmod(d, 0o755)
        for name, s in ESCAPES.items():
            open(os.path.join(d, f'esc{len(result)}.metta'), 'w')
        for engine in ENGINES:
            rc, out, err = run(engine, BENCH, 'probe.metta')
            norm = lambda x: x.lower() if x in ('True', 'true') else x
            keep = list(range(len(EXPECTED)))
            if rc != 0:                 # retry without the escaped-string lines, so one parse error doesn't hide the rest
                src = open(os.path.join(BENCH, 'probe.metta')).read().splitlines()
                open(os.path.join(d, 'noesc.metta'), 'w').write('\n'.join(l for l in src if 'quote' not in l and '(probe 10 $x)' not in l) + '\n')
                rc2, out, err2 = run(engine, d, 'noesc.metta')
                keep = [i for i in keep if i not in (9, 14)]
                if rc2 != 0:
                    out = ''
            got = answers(out, engine) if out else []
            per = {LABELS[i]: False for i in range(len(EXPECTED))}
            for j, i in enumerate(keep):
                per[LABELS[i]] = j < len(got) and norm(got[j]) == EXPECTED[i]
            esc = {}
            for i, (name, s) in enumerate(ESCAPES.items()):
                fn = f'esc{i}.metta'
                open(os.path.join(d, fn), 'w').write(
                    f'(probe 1 "{s}")\n(probe 2 x)\n!(match &self (probe $n "{s}") $n)\n!(match &self (probe 2 $x) $x)\n')
                erc, eout, eerr = run(engine, d, fn)
                esc[name] = erc == 0 and eout.split() == ['1', 'x'] or eout.replace('[', '').replace(']', '').split() == ['1', 'x']
            result[engine] = {'rc': rc, 'all_ok': rc == 0 and all(per.values()), 'cases': per, 'string_escapes': esc,
                              'err': err[-300:]}
            bad = [k for k, v in per.items() if not v]
            print(f"{engine:12s} rc={rc} probe {'ALL OK' if not bad else 'FAIL: ' + ', '.join(bad)}; "
                  f"escapes failing: {[k for k, v in esc.items() if not v] or 'none'}")
    json.dump(result, open(os.path.join(D0, 'data', 'probe.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
