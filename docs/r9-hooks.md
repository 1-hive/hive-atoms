# What R9 (replay and shadow trials) gets from R3

One page for whoever builds R9. R3's deliverable D5 gives R9 tested hooks; it builds no replay engine.

## What exists

| Hook | Where | Tested by |
|---|---|---|
| **The view at a position.** `hive-atoms at <p>` and `at --basis-of <position>` build a full tree (state, log, derived, side, feed, manifest) as the record stood at p, or at an event's `basis`: what its actor could have seen. | `build.py`, SPEC §10, plan §2.3 | determinism, prefix and agreement on every fixture (`tests/test_log.py`, `test_state.py`) |
| **No future leak.** That tree holds no position, time, id, text or derived value that first appears after p, in any file. | `hiveatoms.leak`, SPEC §10.4 | every position of all 21 fixtures at levels `none` and `all`; 20 positions of 1-hive's record; any export by path (`HIVE_ATOMS_LEAK_EXPORT`) |
| **The inputs after a position.** `hive-atoms replay-feed --from A --to B` prints events A..B as feed lines (`{facts, position, task, type}`), exactly as `feed/events.jsonl` holds them, at the tree's text level. | `hiveatoms.replay`, SPEC §13.1 | byte-identical across runs and builds at three levels; equal to the log layer and the feed from every position; a window equals the same replay on the as-of tree (`tests/test_replay_feed.py`) |
| **The replay unit.** Attempts with route, model, outcome and cost (`derived/attempts.metta`); results, reviews and standings; `ev-cause` chains; every event's pins (`ev-ref`), including the order and restart context. | SPEC §13, §14 | D3's tests |
| **New event types appear on their own.** `trial.*` events (reserved for R9) are mapped generically into the log layer and the feed the day they exist. | SPEC §6.3 | coverage test |

## How to use it

```sh
# a shadow of the worker whose result is at position 3100, which acted on basis B
uv run hive-atoms at --basis-of 3100 --from-export /private/1-hive.jsonl --registry reg.json --out /private/shadow/start --text-level all
# the live role's inputs from there on, paced 60x faster than they happened
uv run hive-atoms replay-feed --tree /private/atoms/1-hive --from 3001 --to 3100 --tasks r3-d5-hooks --pace 60
```

Start the shadow on the as-of tree at A − 1 and feed it `replay-feed --from A`. A pin first described before A is in that starting tree, not repeated in the feed. Check your own as-of trees with `hiveatoms.leak.check_export_at(load_export(path, …), p, workdir, level)`: an empty `findings` list is a pass.

## What R3 deliberately does not give

- **Context capture (D17):** the prompt, files and tool results a live agent really saw. The atoms hold what the record holds.
- **A harness** to launch shadow arms, isolate them, or wake anyone on a feed line: `replay-feed` prints lines, nothing more.
- **Scoring** and comparison of arms, beyond D4's question-set format.
- **Live replay of a running record** with gateway semantics; a tree is a copy as of its head.

None of these changes the atoms: R9 builds them beside R3.
