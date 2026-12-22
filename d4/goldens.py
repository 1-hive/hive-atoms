#!/usr/bin/env python3
"""D4 comparison: the golden answers, from the record's own fold (hiverecord's Engine), not from the atoms.

    goldens.py EXPORT.jsonl --registry REGISTRY.json --out DIR [--at P ...]

EXPORT is `hive export` of the proto-hive (operator's side). Writes DIR/goldens-P.json for each P (default: the
registered positions) and DIR/questions-P.json (the question texts, with T1 filled in). The definitions are those of
docs/d4-comparison.md; each function below is one question.
"""
import argparse
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

POSITIONS = (10600, 11600, 12600)              # registered: docs/d4-comparison.md
OPEN_NOT = ("done", "cancelled")
WINDOW = timedelta(days=30)                    # "the same 30 days": Q6, Q7, Q8, Q9, Q11, Q12
WEEK = timedelta(days=7)                       # Q5 (T1), Q10

QUESTIONS = {
    "Q1": "Which tasks are open (status neither done nor cancelled), and what is each one's status? "
          "Answer a JSON list of [task_id, status] pairs.",
    "Q2": "Which tasks have status in_review? Answer a JSON list of task ids.",
    "Q3": "Which tasks have status in_progress, and who owns each? Answer a JSON list of [task_id, owner_actor_id] pairs.",
    "Q4": "For each goal whose status is active: how many open tasks (status neither done nor cancelled) belong to it? "
          "Answer a JSON object {goal_id: n}, including active goals with 0.",
    "Q5": "Task {T1}: what verdicts did its reviews (review.recorded events) get, in order? "
          "Answer a JSON list of verdicts, e.g. [\"failed\", \"passed\"].",
    "Q6": "In the 30 days up to and including the time of position P, how many task.closed events were there for tasks "
          "owned by each actor (the task's owner as of P; \"none\" if it has none)? Answer a JSON object {owner: n}.",
    "Q7": "In the same 30 days, which reviewer recorded the most reviews (review.recorded events), and how many? "
          "Answer {\"reviewers\": [actor ids, more than one only if tied], \"n\": count}.",
    "Q8": "In the same 30 days, how many task.blocked events did each actor emit? Answer a JSON object {actor: n}.",
    "Q9": "In the same 30 days, how many task.escalated events were there with each escalation code? "
          "Answer a JSON object {code: n}.",
    "Q10": "Of the tasks whose first review (their first review.recorded event) was recorded in the 7 days up to and "
           "including the time of position P, what fraction passed that first review? Answer a number rounded to 2 "
           "decimals, e.g. 0.42.",
    "Q11": "In the same 30 days, which task had the most task.nudged events, and how many? "
           "Answer {\"tasks\": [task ids, more than one only if tied], \"n\": count}.",
    "Q12": "In the same 30 days, how many failed verdicts did each reviewer record? "
           "Answer a JSON object {reviewer: n}, only reviewers with at least one.",
}


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def actor(ev) -> str:
    a = ev.get("actor")
    return a.get("id") if isinstance(a, dict) else a


def engine_for(registry: str):
    from hivepin import Config, Registry
    from hiverecord.engine import Engine
    from hiverecord.pins import PolicyResolver
    config = Config.load()
    return Engine(PolicyResolver(dirs=[], registry=Registry.load(Path(registry)), config=config,
                                 cache_dir=config.cache_dir / "hiverecord"))


def answers(state: dict, events: list[dict]) -> tuple[dict, str]:
    """The twelve goldens as of the last event in `events` (state = the fold there). Returns (goldens, T1)."""
    tasks, goals = state["tasks"], state["goals"]
    P = events[-1]
    t_end = ts(P["recorded_at"])
    t_start = t_end - WINDOW
    in_w = [e for e in events if t_start < ts(e["recorded_at"]) <= t_end]
    open_ = {i: t for i, t in tasks.items() if t["status"] not in OPEN_NOT}
    reviews = [e for e in events if e["type"] == "review.recorded"]
    by_task: dict[str, list[dict]] = {}
    for e in reviews:
        by_task.setdefault(e["task"], []).append(e)
    created = {e["task"]: e["position"] for e in events if e["type"] == "task.created"}
    closed = {e["task"]: e["position"] for e in events
              if e["type"] == "task.closed" and t_end - WEEK < ts(e["recorded_at"]) <= t_end}
    done = [i for i in closed if tasks.get(i, {}).get("status") == "done" and i in by_task]
    t1 = min(done, key=lambda i: (-len(by_task[i]), created.get(i, 0)))   # most reviews; ties: created first

    g = {}
    g["Q1"] = sorted([i, t["status"]] for i, t in open_.items())
    g["Q2"] = sorted(i for i, t in tasks.items() if t["status"] == "in_review")
    g["Q3"] = sorted([i, t.get("owner")] for i, t in tasks.items() if t["status"] == "in_progress")
    g["Q4"] = {gid: sum(1 for t in open_.values() if t.get("goal") == gid)
               for gid, x in sorted(goals.items()) if x["status"] == "active"}
    g["Q5"] = [e["data"].get("verdict") for e in by_task[t1]]
    q6: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "task.closed":
            o = (tasks.get(e["task"]) or {}).get("owner") or "none"
            q6[o] = q6.get(o, 0) + 1
    g["Q6"] = dict(sorted(q6.items()))
    q7: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "review.recorded":
            q7[actor(e)] = q7.get(actor(e), 0) + 1
    n7 = max(q7.values()) if q7 else 0
    g["Q7"] = {"reviewers": sorted(a for a, n in q7.items() if n == n7), "n": n7}
    q8: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "task.blocked":
            q8[actor(e)] = q8.get(actor(e), 0) + 1
    g["Q8"] = dict(sorted(q8.items()))
    q9: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "task.escalated":
            c = e["data"].get("code") or "none"
            q9[c] = q9.get(c, 0) + 1
    g["Q9"] = dict(sorted(q9.items()))
    firsts = [v[0] for v in by_task.values() if t_end - WEEK < ts(v[0]["recorded_at"]) <= t_end]
    g["Q10"] = round(sum(1 for e in firsts if e["data"].get("verdict") == "passed") / len(firsts), 2) if firsts else None
    q11: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "task.nudged" and e.get("task"):
            q11[e["task"]] = q11.get(e["task"], 0) + 1
    n11 = max(q11.values()) if q11 else 0
    g["Q11"] = {"tasks": sorted(t for t, n in q11.items() if n == n11), "n": n11}
    q12: dict[str, int] = {}
    for e in in_w:
        if e["type"] == "review.recorded" and e["data"].get("verdict") == "failed":
            q12[actor(e)] = q12.get(actor(e), 0) + 1
    g["Q12"] = dict(sorted(q12.items()))
    return g, t1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("export")
    ap.add_argument("--registry", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--at", type=int, action="append")
    a = ap.parse_args()
    want = sorted(a.at or POSITIONS)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)
    from hiverecord.canonical import loads
    eng = engine_for(a.registry)
    events: list[dict] = []
    left = list(want)
    for raw in Path(a.export).read_bytes().splitlines():
        if not raw.strip():
            continue
        ev = loads(raw)
        if ev["position"] > left[-1]:
            break
        eng.apply(ev)
        events.append(json.loads(raw))
        if ev["position"] == left[0]:
            g, t1 = answers(copy.deepcopy(eng.state), events)
            p = left.pop(0)
            (out / f"goldens-{p}.json").write_text(json.dumps(g, indent=1) + "\n")
            qs = {k: v.replace("{T1}", t1) for k, v in QUESTIONS.items()}
            (out / f"questions-{p}.json").write_text(json.dumps({"position": p, "time": ev["recorded_at"],
                                                                 "questions": qs}, indent=1) + "\n")
            print(f"P={p} ({ev['recorded_at']}): T1={t1}; "
                  + ", ".join(f"{k}:{len(v) if isinstance(v, (list, dict)) else v}" for k, v in g.items()))
            if not left:
                break
    if left:
        print(f"positions not in the export: {left}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
