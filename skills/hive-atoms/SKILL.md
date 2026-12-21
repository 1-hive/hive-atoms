---
name: hive-atoms
description: Read a hive record through a MeTTa atom tree. Build a snapshot, show the board, and answer questions about task history, reviews, routing attempts and goal spend with the query CLI.
license: GPL-3.0-or-later
---

# Read the hive through atoms

The tree is a **copy as of `hive.head` / `manifest.head`**, not a live authority.
Check that position before answering a time-sensitive question. To change a task,
approve a goal or post a review, use the record with your own authorized identity;
editing atoms never changes the record.

Use an existing read-only tree when provided (`HIVE_ATOMS_TREE`, or `--tree DIR`).
Reading it needs no record key. Only the builder needs an export or credentials
for read-only gateway calls. Keep exports and trees outside code repositories.

## Build and inspect

From the hive-atoms checkout (hive-record is installed from `../hive-record`):

```sh
uv run hive-atoms build --from-export /private/log.jsonl --policy ../hive-record/policy --out /tmp/atoms --text-level none --log
export HIVE_ATOMS_TREE=/tmp/atoms
uv run hive-atoms check --tree /tmp/atoms
uv run hive-atoms query '(match &self (hive.head $p) $p)'
uv run hive-atoms board
uv run hive-atoms ask --list
```

Pass `--policy` repeatedly for policy changes, or `--registry FILE --cache /private/cache`
to resolve the export's pinned policies offline. With already authorized gateway
credentials (`HIVE_URL`, `HIVE_ID`, `HIVE_KEY_FILE`), `build --live --out /tmp/atoms`
reads the gateway. `--log` writes the log layer that `task-history` and
`unauthorised-approvals` need (always on for `tail` and `at`). `build --at P`, or
`hive-atoms at P`, folds a prefix through hive-record's own engine.

`query` takes one MeTTa expression in **single shell quotes** (protect `$variables`).
The CLI wraps it in `collapse` and prints sorted rows; do not add `collapse` unless
you want a nested list. `--json` prints one JSON value per row, with real booleans.
`ask NAME ARGS` selects the layers its named query needs. `ask board` prints the board.
CeTTa is the default; `--engine petta`, `petta-1.0.4` or `petta-1.1.0` selects a
consumer engine. Queries have a 20-second limit, adjustable with `--timeout`.

## Vocabulary

- Ids are symbols: `task:demo`, `goal:example`, `actor:worker`, `model:gpt-demo`.
  `null` is an explicit empty value. A missing fact is different from `null`.
- `state/` holds the record's folded fields: `(task.status task:demo in_review)`,
  `(task.owner task:demo actor:worker)`, `(goal.spent.tokens goal:example 123)`.
- `log/` holds event facts keyed by integer position: `(ev 42 review.recorded)`,
  `(ev-task 42 task:demo)`, `(ev-actor 42 actor:reviewer)`.
- `derived/` holds attempts, result rounds and standings, first-pass outcomes,
  lease deadlines and durations. Positions establish order; times are integer
  **microseconds** since epoch. `task.seconds-to-close` alone uses whole seconds.
- `side/` is non-authoritative metadata: model-family mappings have a source tag
  and digest. Unknown models do not imply independence or a different family.
- Use only `match`, conjunction `(, ...)`, `let`/`let*`, `if`, `==`, integer
  comparisons, `collapse`, `empty`, and non-recursive rules. Count, sum and sort
  returned rows in the caller; engine enumeration order has no meaning.

## Named questions and interpretation

`task-history TASK`; `review-pairs`; `same-family-reviews`; `first-pass-by YYYY-MM`;
`attempts-by-route`; `canary-lapsed`; `stale-candidates NOW`; `unauthorised-approvals`;
`standing RESULT_POSITION`; `goal-spend`. `first-passes` gives all months at once.
See [examples.md](references/examples.md) for ten worked commands and row shapes.

`first-pass-by` includes **True and False** rows: first review of the first result,
grouped by that review's UTC month; count True rows for passes and all rows for the
denominator. Unreviewed tasks have no row. A later passing revision does not change
first-pass status. `standing` distinguishes reported, reviewed and closed/accepted.
`attempts-by-route` has one row per router attempt id, using its latest decision;
repeat decisions are not extra attempts. Costs are reported event costs within each
attempt span, not estimates of unreported usage. `goal-spend` reads the fold directly.

`stale-candidates` is advisory: NOW is `now`, RFC 3339, or epoch microseconds.
`unauthorised-approvals` means **missing a cause-event link**, not a legal verdict.
An external reference alone does not supply an event link; a link alone does not
prove operator authority. Model family and canary checks are also evidence, not
permission to change the record.

## Text and history availability

`--text-level none` (default) withholds all record text; `labels` shows titles and
pin paths; `all` also shows prose and external references. Withheld values look like
`(withheld text h:0123456789abcdef 14)`: hash and original character count, not text.
Hashes are unkeyed and guessable for short labels. Respect the source's privacy
policy; proto-hive stays at `none` until its owner chooses otherwise.

The build always writes state and derived facts; the log layer needs `--log`, or
`hive-atoms tail`/`at`, which always write it. `task-history` and
`unauthorised-approvals` need that log layer; missing layers are errors, not empty
answers. `query --task T` / `--goal G` slices **only log events**; state and derived
facts still describe the full snapshot. `query --at P` and `ask --at P` select a
prebuilt `at/P/` tree, or the supplied tree if its head is P.

## Replay and memory (the R9 and R10 hooks)

`replay-feed --from A --to B` prints the feed for positions A..B from the tree's log
layer, one JSON line per event (`{facts, position, task, type}`), exactly as
`feed/events.jsonl` holds it, at the tree's text level. Use it to see what an actor
could have seen after a position; pair it with the as-of tree `at A-1` as the
starting view. An as-of tree holds nothing from after its position (tested).

The `mem` layer, when present (`--layers mem`), holds agent-asserted claims, never
record facts: every claim atom is wrapped, `(mem claim:c1 (task.status task:t1 done))`,
with `mem-source` (the asserting position), `mem-pin`, `mem-supersedes`,
`mem-standing` and `mem-standing-now` (`asserted`, `superseded`, `promoted`,
`retracted`). A wrapped atom is someone's claim, not the record: answer record
questions from `state/` and `log/`, and say so when you cite a claim. No record
holds memory events yet (R10).
