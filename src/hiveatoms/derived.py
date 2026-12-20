# SPDX-License-Identifier: GPL-3.0-or-later
"""The derived layer and the side layer (SPEC-atoms.md section 14).

What MeTTa's portable subset can't compute (counting, ordering, "the last", sums), the
writer computes here and writes as facts. The inputs are the log (the events up to the
head) and the record's own fold state at the head; nothing here re-folds the record: the
state's fields (status, owner, lease, spend) are read from the fold, never recomputed.

One file per derivation, each from one source:

- ``derived/attempts.metta`` (log): the router's attempts, from ``route.decided``, with
  what happened in each attempt's span and what it cost.
- ``derived/results.metta`` (log): results by round, their standing, the reviews of each,
  and first-pass per task.
- ``derived/routes.metta`` (log): the last table pin, each route's last decision and
  last canary.
- ``derived/durations.metta`` (log): ``task.seconds-to-close``.
- ``derived/leases.metta`` (state): when each owned task goes stale.
- ``side/model-families.metta`` (``side/model-families.json``): model -> family, every
  fact tagged with its source.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from hiverecord.canonical import digest, dumps

from .atoms import Atom, Sym, fact, time_to_int
from .mapping import data_dir
from .state import encode_scalar

ATTEMPTS, RESULTS, ROUTES, DURATIONS, LEASES = (
    "derived/attempts.metta", "derived/results.metta", "derived/routes.metta",
    "derived/durations.metta", "derived/leases.metta")
FAMILIES = "side/model-families.metta"
# Load order, and where each file comes from (the manifest's ``sources``).
DERIVED_FILES = (ATTEMPTS, RESULTS, ROUTES, DURATIONS, LEASES)
SOURCES = {ATTEMPTS: "log", RESULTS: "log", ROUTES: "log", DURATIONS: "log", LEASES: "state",
           FAMILIES: "side/model-families.json"}

# The router's attempt ids: <task>.<role>.<n> (hive-route).
ATTEMPT_ID = re.compile(r"^(?P<task>.+)\.(?P<role>[a-z]+)\.(?P<n>[0-9]+)$")
WORKER, REVIEW = "worker", "review"
# What ends or marks an attempt, by role: the last of these in its span is its outcome.
WORKER_OUTCOMES = {"task.result_posted": "result", "task.closed": "closed", "task.restarted": "restarted",
                   "task.reassigned": "reassigned", "task.released": "released", "task.declined": "declined",
                   "task.cancelled": "cancelled", "review.recorded": None}
REVIEW_OUTCOMES = {"review.recorded": None, "task.cancelled": "cancelled"}
# Events whose ext.cost belongs to an attempt of each role.
COST_TYPES = {WORKER: ("task.reported", "task.result_posted", "task.blocked"), REVIEW: ("review.recorded",)}
COST_DIMS = ("tokens", "usd_micros", "wall_clock_seconds", "api.tokens", "api.usd_micros")
# A lease's interval by status: an assigned task must be accepted, an active one checked in.
LEASE_FIELD = {"assigned": "accept_within_seconds", "in_progress": "checkin_every_seconds"}
UNKNOWN = Sym("unknown")
US = 1_000_000


class DerivedError(ValueError):
    pass


def month_of(time_str: str) -> int | None:
    """``2026-12-18T…Z`` -> 202612."""
    m = re.match(r"^([0-9]{4})-([0-9]{2})-", time_str or "")
    return int(m.group(1)) * 100 + int(m.group(2)) if m else None


def micros(ev: dict) -> int | None:
    return time_to_int(ev.get("recorded_at", ""))


@dataclass
class Attempt:
    id: str
    task: str
    role: str
    n: int
    first: int                      # position of its first decision: the start of its span
    decision: dict                  # its latest decision event
    decisions: int = 1
    end: int | None = None          # the next attempt's first decision (same task and role)
    events: list = field(default_factory=list)


class Deriver:
    def __init__(self, events: list[dict], state: dict, level: str, families: dict | None = None) -> None:
        self.events = events
        self.state = state
        self.level = level
        self.families = families if families is not None else load_families()
        self.pos_of = {e["event_id"]: e["position"] for e in events}
        self.models: set[str] = set()
        self.attempts = self._attempts()

    # ------------------------------------------------------------------ values
    def v(self, value, typ: str) -> Atom:
        return encode_scalar(value, typ, self.level)

    def model(self, name) -> Atom:
        if not isinstance(name, str) or not name:
            return UNKNOWN
        self.models.add(name)
        return self.v(name, "id:model")

    # ------------------------------------------------------------------ attempts
    def _attempts(self) -> list[Attempt]:
        by_id: dict[str, Attempt] = {}
        ordinal: dict[str, int] = defaultdict(int)
        for e in self.events:
            if e["type"] != "route.decided":
                continue
            d = e["data"]
            aid, task = d.get("attempt"), d.get("task")
            if not isinstance(aid, str) or not isinstance(task, str):
                continue
            if aid in by_id:
                a = by_id[aid]
                a.decision, a.decisions = e, a.decisions + 1
                continue
            m = ATTEMPT_ID.match(aid)
            if m and m["task"] == task:
                role, n = m["role"], int(m["n"])
            else:
                role, n = "unknown", ordinal[task]
            ordinal[task] += 1
            by_id[aid] = Attempt(aid, task, role, n, e["position"], e)
        attempts = sorted(by_id.values(), key=lambda a: a.first)
        last: dict[tuple[str, str], Attempt] = {}
        for a in attempts:
            prev = last.get((a.task, a.role))
            if prev is not None:
                prev.end = a.first
            last[(a.task, a.role)] = a
        spans = defaultdict(list)
        for a in attempts:
            spans[a.task].append(a)
        for e in self.events:
            for a in spans.get(e.get("task"), ()):
                if a.first <= e["position"] and (a.end is None or e["position"] < a.end):
                    a.events.append(e)
        return attempts

    def attempt_at(self, task: str, role: str, pos: int) -> Attempt | None:
        """The attempt of ``role`` on ``task`` whose span holds ``pos``."""
        for a in self.attempts:
            if a.task == task and a.role == role and a.first <= pos and (a.end is None or pos < a.end):
                return a
        return None

    def attempt_lines(self) -> list[str]:
        out = []
        for a in self.attempts:
            att = self.v(a.id, "id:att")
            d = a.decision["data"]
            out.append(fact("attempt", att, self.v(a.task, "id:task"), a.n))
            out.append(fact("attempt.role", att, self.v(a.role, "symbol")))
            out.append(fact("attempt.decided", att, a.decision["position"]))
            out.append(fact("attempt.decisions", att, a.decisions))
            for key, pred, typ in (("route_id", "attempt.route", "id:route"), ("tier", "attempt.tier", "enum"),
                                   ("computed_tier", "attempt.computed-tier", "enum"),
                                   ("pool", "attempt.pool", "id:pool"), ("mode", "attempt.mode", "enum"),
                                   ("harness", "attempt.harness", "id:harness"), ("effort", "attempt.effort", "enum"),
                                   ("runtime", "attempt.runtime", "id:runtime")):
                if isinstance(d.get(key), str):
                    out.append(fact(pred, att, self.v(d[key], typ)))
            out.append(fact("attempt.model", att, self.model(d.get("model"))))
            facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
            for k in sorted(facts):
                if k == "estimated" and isinstance(facts[k], list):
                    for x in facts[k]:
                        if isinstance(x, str):
                            out.append(fact("attempt.estimated", att, self.v(x, "symbol")))
                elif isinstance(facts[k], str):
                    out.append(fact("attempt.fact", att, self.v(k, "symbol"), self.v(facts[k], "enum")))
            outcome, opos = self.outcome(a)
            out.append(fact("attempt.outcome", att, Sym(outcome), opos))
            for dim, n in self.cost(a).items():
                out.append(fact(f"attempt.cost.{dim}", att, n))
        return out

    def outcome(self, a: Attempt) -> tuple[str, int]:
        table = WORKER_OUTCOMES if a.role == WORKER else REVIEW_OUTCOMES if a.role == REVIEW else {}
        result = ("none", a.first)
        for e in a.events:
            if e["type"] in table:
                name = table[e["type"]] or e["data"].get("verdict")
                if isinstance(name, str) and re.match(r"^[a-z_]+$", name):
                    result = (name, e["position"])
        return result

    def cost(self, a: Attempt) -> dict[str, int]:
        sums: dict[str, int] = {"tokens": 0}
        for e in a.events:
            if e["type"] not in COST_TYPES.get(a.role, ()):
                continue
            cost = ((e["data"].get("ext") or {}).get("cost")) or {}
            for dim in COST_DIMS:
                v = cost
                for part in dim.split("."):
                    v = v.get(part) if isinstance(v, dict) else None
                if isinstance(v, int) and not isinstance(v, bool):
                    sums[dim] = sums.get(dim, 0) + v
        return {k: sums[k] for k in COST_DIMS if k in sums}

    # ------------------------------------------------------------------ results
    def result_lines(self) -> list[str]:
        results: dict[str, list[dict]] = defaultdict(list)
        reviews: dict[int, list[dict]] = defaultdict(list)
        closes: dict[str, list[dict]] = defaultdict(list)
        for e in self.events:
            t = e.get("task")
            if e["type"] == "task.result_posted" and isinstance(t, str):
                results[t].append(e)
            elif e["type"] == "review.recorded":
                r = self.pos_of.get(e["data"].get("result_event"))
                if r is not None:
                    reviews[r].append(e)
            elif e["type"] == "task.closed" and isinstance(t, str):
                closes[t].append(e)
        lines, first_pass = [], []
        for t in sorted(results):
            rs = results[t]
            task = self.v(t, "id:task")
            for i, r in enumerate(rs):
                rp = r["position"]
                nxt = rs[i + 1]["position"] if i + 1 < len(rs) else None
                lines.append(fact("result.round", rp, task, i + 1))
                lines.append(fact("result.author", rp, self.v(r["actor"]["id"], "id:actor")))
                lines.append(fact("result.author-model", rp, self.author_model(r)))
                standing = [("reported", rp)]
                for v in reviews.get(rp, []):
                    standing.append(("reviewed-passed" if v["data"].get("verdict") == "passed" else "reviewed-failed",
                                     v["position"]))
                if nxt is not None:
                    standing.append(("superseded", nxt))
                standing += [("accepted", c["position"]) for c in closes.get(t, [])
                             if c["position"] > rp and (nxt is None or c["position"] < nxt)]
                standing.sort(key=lambda s: s[1])
                for s, p in standing:
                    lines.append(fact("result.standing", rp, Sym(s), p))
                lines.append(fact("result.standing-now", rp, Sym(standing[-1][0]), standing[-1][1]))
                for v in reviews.get(rp, []):
                    vp = v["position"]
                    lines.append(fact("review.result", vp, rp))
                    lines.append(fact("review.verdict", vp, self.v(v["data"].get("verdict"), "enum")))
                    lines.append(fact("review.reviewer", vp, self.v(v["actor"]["id"], "id:actor")))
                    lines.append(fact("review.reviewer-model", vp, self.reviewer_model(v)))
            first_reviews = reviews.get(rs[0]["position"], [])
            if first_reviews:
                v = first_reviews[0]
                passed = v["data"].get("verdict") == "passed"
                first_pass.append(fact("result.first-pass", task, Sym("True" if passed else "False")))
                first_pass.append(fact("result.first-pass.review", task, v["position"]))
                month = month_of(v.get("recorded_at", ""))
                if month is not None:
                    first_pass.append(fact("result.first-pass.month", task, month))
        return lines + first_pass

    def author_model(self, r: dict) -> Atom:
        """The model the result says wrote it (A7 ``ext.model``), else the model its
        worker attempt was routed to, else ``unknown``."""
        m = ((r["data"].get("ext") or {}).get("model"))
        if not isinstance(m, str):
            a = self.attempt_at(r["task"], WORKER, r["position"])
            m = self.decision_model(a, r["position"])
        return self.model(m)

    def reviewer_model(self, v: dict) -> Atom:
        m = ((v["data"].get("ext") or {}).get("model"))
        if not isinstance(m, str):
            a = self.attempt_at(v["task"], REVIEW, v["position"]) if isinstance(v.get("task"), str) else None
            m = self.decision_model(a, v["position"])
        return self.model(m)

    def decision_model(self, attempt: Attempt | None, position: int):
        if attempt is None:
            return None
        decisions = [e for e in self.events if e["type"] == "route.decided"
                     and e["data"].get("attempt") == attempt.id and e["position"] <= position]
        return decisions[-1]["data"].get("model") if decisions else None

    # ------------------------------------------------------------------ routes
    def route_lines(self) -> list[str]:
        pins = [e["position"] for e in self.events if e["type"] == "route.table_pinned"]
        last_decided: dict[str, int] = {}
        decided_count: dict[str, int] = defaultdict(int)
        last_canary: dict[str, dict] = {}
        for e in self.events:
            r = e["data"].get("route_id") if isinstance(e.get("data"), dict) else None
            if not isinstance(r, str):
                continue
            if e["type"] == "route.decided":
                last_decided[r] = e["position"]
                decided_count[r] += 1
            elif e["type"] == "route.canary_recorded":
                last_canary[r] = e
        out = [fact("route.table-pin-last", pins[-1])] if pins else []
        for r in sorted(last_decided):
            out.append(fact("route.decided-last", self.v(r, "id:route"), last_decided[r]))
            out.append(fact("route.decided-count", self.v(r, "id:route"), decided_count[r]))
        for r in sorted(last_canary):
            e = last_canary[r]
            out.append(fact("route.canary-last", self.v(r, "id:route"), e["position"]))
            if isinstance(e["data"].get("status"), str):
                out.append(fact("route.canary-status", self.v(r, "id:route"), self.v(e["data"]["status"], "enum")))
        return out

    # ------------------------------------------------------------------ durations
    def duration_lines(self) -> list[str]:
        created: dict[str, dict] = {}
        closed: dict[str, dict] = {}
        for e in self.events:
            t = e.get("task")
            if not isinstance(t, str):
                continue
            if e["type"] == "task.created":
                created.setdefault(t, e)
            elif e["type"] == "task.closed":
                closed[t] = e
        out = []
        for t in sorted(closed):
            a, b = micros(created.get(t, {})), micros(closed[t])
            if a is not None and b is not None:
                out.append(fact("task.seconds-to-close", self.v(t, "id:task"), (b - a) // US))
        return out

    # ------------------------------------------------------------------ leases (from the state)
    def lease_lines(self) -> list[str]:
        out = []
        for tid in sorted(self.state.get("tasks") or {}):
            t = self.state["tasks"][tid]
            fld = LEASE_FIELD.get(t.get("status"))
            lease = ((t.get("ext") or {}).get("lease")) or {}
            anchor = t.get("assigned_at") if t.get("status") == "assigned" else (t.get("last_activity") or {}).get("at")
            since = time_to_int(anchor or "")
            if fld and t.get("owner") and isinstance(lease.get(fld), int) and since is not None:
                out.append(fact("task.stale-after", self.v(tid, "id:task"), since + lease[fld] * US))
        return out

    # ------------------------------------------------------------------ side
    def family_lines(self) -> list[str]:
        src = Sym("side:model-families")
        out = [fact("side.file", src, Sym(self.families["digest"]))]
        for m in sorted(self.models):
            fam = family_of(m, self.families)
            atom = self.v(m, "id:model")
            if fam and isinstance(atom, Sym):
                out.append(fact("model.family", atom, self.v(fam, "id:family"), src))
        return out

    def files(self) -> dict[str, list[str]]:
        out = {ATTEMPTS: self.attempt_lines(), RESULTS: self.result_lines(), ROUTES: self.route_lines(),
               DURATIONS: self.duration_lines(), LEASES: self.lease_lines()}
        out[FAMILIES] = self.family_lines()     # last: the models the others named
        return out


# --------------------------------------------------------------------------- families
def families_path() -> Path:
    return data_dir() / "side" / "model-families.json"


def load_families(path: Path | None = None) -> dict:
    p = path or families_path()
    raw = json.loads(p.read_bytes())
    if raw.get("schema") != "hive-atoms.side.model-families/1":
        raise DerivedError(f"{p}: not a hive-atoms.side.model-families/1 file")
    return {"rules": raw["families"], "digest": digest(dumps(raw))}


def family_of(model: str, families: dict) -> str | None:
    """The first family one of whose prefixes the model name starts with."""
    for rule in families["rules"]:
        if any(model.startswith(p) for p in rule["prefixes"]):
            return rule["family"]
    return None


def derive(events: list[dict], state: dict, level: str, families: dict | None = None) -> dict[str, list[str]]:
    """Every derived and side file's lines, from the events up to the state's head."""
    head = (state.get("hive") or {}).get("head", 0)
    end = events[-1]["position"] if events else 0
    if end != head:
        raise DerivedError(f"the events end at {end}, the state is at {head}")
    return Deriver(events, state, level, families).files()
