#!/usr/bin/env python3
"""D4 comparison: score both arms against the goldens and write the report (docs/d4-comparison.md, the criterion).

    score.py --work DIR [--report FILE]

Reads DIR/goldens-P.json and DIR/answers-{control,atoms}.jsonl. Scoring, as registered: 1 if the answer equals the
golden, else 0; pairs and id lists compared as sets (Q5 in order); objects exactly (keys and counts); Q10 to 0.01;
ids with a task:/actor:/goal: prefix are read without it. A missing, unparsable or errored answer scores 0. The
verdict: a side wins if its total is at least MARGIN higher; otherwise no difference shown.
"""
import argparse
import json
from pathlib import Path

MARGIN = 6
ORDERED = {"Q5"}
SETS = {"Q1", "Q2", "Q3"}
TIED = {"Q7": "reviewers", "Q11": "tasks"}


def plain(x):
    if isinstance(x, str):
        for p in ("task:", "actor:", "goal:"):
            if x.startswith(p):
                return x[len(p):]
        return x
    if isinstance(x, list):
        return [plain(v) for v in x]
    if isinstance(x, dict):
        return {plain(k): plain(v) for k, v in x.items()}
    return x


def as_set(v):
    return {json.dumps(e, sort_keys=True) for e in v}


def correct(q: str, golden, answer) -> bool:
    if answer is None:
        return False
    a = plain(answer)
    try:
        if q == "Q10":
            return golden is None and a is None or (golden is not None and abs(float(a) - golden) < 0.005)
        if q in SETS:
            return isinstance(a, list) and len(a) == len(as_set(a)) and as_set(a) == as_set(golden)
        if q in ORDERED:
            return a == golden
        if q in TIED:
            k = TIED[q]
            return (isinstance(a, dict) and set(a) == {k, "n"} and sorted(a[k]) == sorted(golden[k])
                    and int(a["n"]) == golden["n"])
        return isinstance(a, dict) and {k: int(v) for k, v in a.items()} == golden
    except (TypeError, ValueError, KeyError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", required=True)
    ap.add_argument("--report")
    a = ap.parse_args()
    work = Path(a.work)
    rows = {}
    for arm in ("control", "atoms"):
        f = work / f"answers-{arm}.jsonl"
        for line in f.read_text().splitlines() if f.exists() else []:
            r = json.loads(line)
            rows.setdefault((arm, r["position"], r["question"]), r)      # the first answer only: one attempt
    goldens = {int(p.stem.split("-")[1]): json.loads(p.read_text()) for p in sorted(work.glob("goldens-*.json"))}
    total, table = {"control": 0, "atoms": 0}, []
    stats = {arm: {"tokens": [], "seconds": [], "calls": [], "errors": 0, "answers": 0} for arm in total}
    for P, g in goldens.items():
        for q in sorted(g, key=lambda k: int(k[1:])):
            line = [P, q]
            for arm in ("control", "atoms"):
                r = rows.get((arm, P, q))
                ok = bool(r) and correct(q, g[q], r.get("answer"))
                total[arm] += ok
                line.append(1 if ok else 0)
                if r:
                    s = stats[arm]
                    s["answers"] += 1
                    s["errors"] += bool(r.get("error"))
                    s["tokens"].append(r["tokens"]); s["seconds"].append(r["seconds"]); s["calls"].append(r["calls"])
            table.append(line)
    n = len(table)
    d = total["atoms"] - total["control"]
    verdict = ("atoms wins" if d >= MARGIN else "control wins" if -d >= MARGIN else "no difference shown")
    out = ["# D4 comparison: result", "",
           f"Score (of {n}): files (control) **{total['control']}**, atoms **{total['atoms']}**. "
           f"Margin needed: {MARGIN}. Verdict: **{verdict}**.", "",
           "| position | question | files | atoms |", "|---|---|---|---|"]
    out += [f"| {P} | {q} | {c} | {t} |" for P, q, c, t in table]
    out += ["", "Beside the score (not part of it):", "", "| | files | atoms |", "|---|---|---|"]

    def avg(v):
        return f"{sum(v) / len(v):,.0f}" if v else "-"
    for label, key in (("tokens per answer (mean)", "tokens"), ("seconds per answer (mean)", "seconds"),
                       ("tool calls per answer (mean)", "calls")):
        out.append(f"| {label} | {avg(stats['control'][key])} | {avg(stats['atoms'][key])} |")
    out.append(f"| answers recorded / with an error | {stats['control']['answers']} / {stats['control']['errors']} | "
               f"{stats['atoms']['answers']} / {stats['atoms']['errors']} |")
    text = "\n".join(out) + "\n"
    if a.report:
        Path(a.report).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
