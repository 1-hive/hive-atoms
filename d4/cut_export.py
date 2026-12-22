#!/usr/bin/env python3
"""D4 arm (a)'s file: the export cut at P, each event with the same content, its keys in the order
position, type, task, actor, recorded_at, data, refs, then the rest (signature last), compact JSON.

    cut_export.py EXPORT.jsonl OUTDIR P [P ...]

Why the order: the files tool shows each line cut at 600 characters, and with sorted keys type and task come after
the signature, so a cut line hid them (harness check, 2026-12-22, before registration).
"""
import json
import sys
from pathlib import Path

FIRST = ("position", "type", "task", "actor", "recorded_at", "data", "refs")
export, out, *ps = sys.argv[1:]
ps = sorted(int(p) for p in ps)
events = [json.loads(l) for l in Path(export).read_text().splitlines() if l.strip()]
for P in ps:
    with open(Path(out) / f"record-{P}.jsonl", "w") as f:
        for e in events:
            if e["position"] <= P:
                rest = sorted(k for k in e if k not in FIRST and k != "signature")
                o = {k: e[k] for k in (*FIRST, *rest, "signature") if k in e}
                f.write(json.dumps(o, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(P, sum(1 for e in events if e["position"] <= P))
