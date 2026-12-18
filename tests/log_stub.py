# SPDX-License-Identifier: GPL-3.0-or-later
"""Only the SPEC §13 envelope needed by D3 tests; replace with D2's log builder.
This is not a production log projector and never copies event text.
"""
import json

from hiverecord.canonical import digest

from hiveatoms.atoms import Sym, fact


def add_log(tree, events):
    lines = []
    positions = {e['event_id']: e['position'] for e in events}
    for e in events:
        p = e['position']
        lines.extend([fact('ev', p, Sym(e['type'])), fact('ev-actor', p, Sym('actor:' + e['actor']['id']))])
        for key in ('task', 'goal'):
            if e.get(key):
                lines.append(fact('ev-' + key, p, Sym(key + ':' + e[key])))
        cause = e.get('cause', {})
        if cause.get('event'):
            lines.append(fact('ev-cause', p, positions.get(cause['event'], Sym('event:' + cause['event']))))
        if cause.get('external'):
            lines.append(fact('ev-cause-external', p, Sym('redacted-test-external')))
    data = ''.join(x + '\n' for x in lines).encode()
    (tree / 'log').mkdir(exist_ok=True)
    (tree / 'log/test.metta').write_bytes(data)
    m = json.loads((tree / 'manifest.json').read_text())
    m['layers']['log'] = ['log/test.metta']
    m['files']['log/test.metta'] = {'bytes': len(data), 'digest': digest(data), 'lines': len(lines)}
    m['facts']['log'] = len(lines)
    (tree / 'manifest.json').write_text(json.dumps(m))
