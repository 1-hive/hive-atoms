# Ten worked query examples

Run from the hive-atoms checkout with `HIVE_ATOMS_TREE` pointing to a checked tree.
Ids below are invented; substitute ids from your record. Empty output means no
matches in the loaded snapshot. A missing required layer produces an error.

1. **What is open?** `uv run hive-atoms ask board` prints open goals and tasks with
   owner, review, block and escalation marks, in the same format as `hive board`.
2. **What happened to demo?** `uv run hive-atoms ask task-history demo` returns
   `(history 42 task.reported actor:worker)`, ordered by numeric position. Needs D2 log.
3. **Who reviewed whose work?** `uv run hive-atoms ask review-pairs --json` returns
   `["review-pair","task:demo",1,42,45,"model:gpt-demo","model:claude-demo","passed"]`:
   task, round, result position, review position, author model, reviewer model, verdict.
   Model is `unknown` when neither the event nor a prior routing decision names it.
4. **Were model families shared?** `uv run hive-atoms ask same-family-reviews`
   returns `(same-family task:demo 1 42 45 family:gpt model:gpt-demo model:gpt-review passed)`.
   The side mapping is hand-maintained; inspect `side.file` for its digest.
5. **How many first passes in December?**
   ```sh
   uv run hive-atoms ask first-pass-by 2026-12 --json | python3 -c 'import json,sys; rows=[json.loads(x) for x in sys.stdin]; print(sum(r[2] for r in rows), "passed /", len(rows), "first-reviewed tasks")'
   ```
   `False` means the first review of round 1 failed or needed information; later passes
   do not change it. Months belong to the first review, not task creation or closure.
6. **What ran on each route?** `uv run hive-atoms ask attempts-by-route` returns
   `(attempt-row route:demo att:demo.worker.1 task:demo standard closed 123)`:
   route, attempt id, task, tier, latest observed outcome, reported tokens.
   For richer cost dimensions use
   `uv run hive-atoms query '(match &self (attempt.cost.usd_micros $a $n) ($a $n))'`.
7. **Which routes lack a recent canary?** `uv run hive-atoms ask canary-lapsed`
   returns `(lapsed route:demo 42)` when a decision follows the last table pin but
   no canary for that route does. A failed canary still counts as a recorded canary;
   inspect `route.canary-status` separately. No table pin means no comparison baseline.
8. **Which assignments need attention?**
   `uv run hive-atoms ask stale-candidates 2026-12-18T15:00:00Z` returns
   `(stale task:demo actor:worker assigned 1797600000000000)`:
   task, owner, state and deadline in microseconds. Exactly at the deadline is not late.
   Only owned assigned/in_progress tasks with a recorded lease are candidates.
9. **Which approvals lack a recorded trigger?**
   `uv run hive-atoms ask unauthorised-approvals` returns
   `(unauthorised 42 goal.approved actor:operator external)`.
   `external` means an external cause exists without a cause event; `none` means neither.
   This checks goal approval/acceptance, proposal approval and exception grants. Needs D2 log.
10. **Did a passing result get accepted?** `uv run hive-atoms ask standing 42`
    returns its historical `result-standing` rows and one `result-standing-now` row.
    `accepted` names the task closure position; `superseded` names the next result.
    For the related cost question, `uv run hive-atoms ask goal-spend` returns
    `(goal-spent goal:example 123 0)`: reported tokens and USD micros from the fold.

For a direct join, use:

```sh
uv run hive-atoms query --layers state '(match &self (, (task.status $t in_review) (task.owner $t $o)) ($t $o))' --json
```

For a historical snapshot built by D2, add `--at 100`. With D3 alone, build a separate
snapshot using `build --from-export ... --at 100 --out /tmp/atoms-100`, then point
`--tree /tmp/atoms-100` at it.
