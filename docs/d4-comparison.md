# D4 comparison: answering from the atoms vs. from the exported record (registration)

Status: **registered** 2026-12-22, before the first run. Andy (the proto-hive's manager) fixed the criterion, the model
and the atoms arm on 2026-12-22, and chose the control (files with tools, below) over the draft's pasted export. From
here this file changes only by a new commit that says why. The result is published whatever it shows (R3 plan 5.1;
a loss is a result).

## The question

Does an agent answer questions about the proto-hive's own record more correctly by reasoning over the hive-atoms tree
than by searching the exported record files?

## Arms

Both arms: ProtoMegaBot2's model, `anthropic/claude-opus-5-5` as its events record it (`ext.model`), called through
the bot's own OpenClaw gateway agent (`openclaw/iter-protomega2`, the hive's Claude subscription; no paid API), as the
bot (uid 11004 in its container, `d4/relay.py`), one fresh gateway session per call, with native tool calls and
`tool_choice` required (the gateway takes no call without tools; Iter calls it so). The same instructions
(`d4/run.py`, `COMMON`) apart from the tool's name and description; two tools, the arm's own (`what`, `args`, as the
bot's Iter tools take them) and `answer` (the final answer as JSON text, once); at most 8 calls of the arm's tool; each tool call 4 s and its output cut at 12000 characters (the bot's `hive_atoms`
limits); one attempt per question, no retry on a wrong answer.

- **(a) Control: files.** The record's export (`hive export`, operator's side) cut at P, as `record.jsonl`, with a
  `files` tool: `grep` (regular expression; matching lines with line numbers, each cut at 600 characters), `count`
  and `read` (up to 50 lines) (`d4/files_tool.py`). Each event's keys are put in the order position, type, task,
  actor, recorded_at, data, refs, the rest, signature last (`d4/cut_export.py`; content unchanged): with the export's
  sorted keys a cut line hid `type` and `task` behind the signature (found by the harness check below).
  *Changed from the draft:* the draft pasted the export into one call with no tools. The export is ~11 MB (~3M
  tokens), so the model would have seen only the newest ~5% of it and lost the history questions by construction.
- **(b) Atoms.** The as-of tree at P (`hive-atoms at P`, text level `none`, the bot's own level) and the bot's own
  `hive_atoms` tool file (hive-runtime v0.5.101) run as the bot in its container (`d4/atoms_call.py`): board, list,
  ask, query. Not the live bot (its loop and prompt): the model with only the tool, so the comparison is about the
  view, not the bot's other habits.

System prompts, frozen (`run.py --print-prompt`, at P1; the others differ only in P and its time):
control sha256 `0ab70bfcaa71d58bd3a9f373e8e4a9260a10f5b597770fd7c157d3d991b99189`, atoms sha256 `1385fec6c5eff75ebb610785a85e49c4f8f4432ff1395cdf59fcac8bcc982e78`.

## Positions and questions

Three frozen positions, multiples of 100, the last the newest on the day: **P1 = 10600** (2026-12-17T01:27:58Z),
**P2 = 11600** (2026-12-19T08:43:06Z), **P3 = 12600** (2026-12-22T05:50:07Z). "The 30 days" are the 30 days up to and
including P's time; "the 7 days" likewise. Twelve questions at each, all about ids, states, counts and verdicts (arm
(b) sees no free text), texts in `d4/goldens.py` (`QUESTIONS`):

| # | Question (as of P) | Answer form |
|---|---|---|
| Q1 | open tasks (not done or cancelled) and each one's status | list of [task, status] |
| Q2 | tasks in_review | list of task ids |
| Q3 | in_progress tasks and their owners | list of [task, owner] |
| Q4 | each active goal's number of open tasks (0 included) | {goal: n} |
| Q5 | task T1's review verdicts, in order. T1: of the tasks closed (done) in the 7 days, the one with the most reviews (ties: created first), named in the question | list of verdicts |
| Q6 | task.closed events in the 30 days, by the task's owner | {owner: n} |
| Q7 | the reviewer with the most review.recorded in the 30 days, and how many | {reviewers, n} |
| Q8 | task.blocked events in the 30 days, by actor | {actor: n} |
| Q9 | task.escalated events in the 30 days, by code | {code: n} |
| Q10 | of the tasks first reviewed in the 7 days, the fraction that passed that first review | number, 2 decimals |
| Q11 | the task with the most task.nudged events in the 30 days, and how many | {tasks, n} |
| Q12 | failed verdicts in the 30 days, by reviewer | {reviewer: n} |

*Changed from the draft:* Q8, Q9, Q11 and Q12 were replaced, and Q5 and Q10 given windows, because on this record
their draft forms had empty or constant answers (no task has a restart; no open escalation or unanswered block at
any P; Q5's and Q10's answers were the same at all three positions). Same-family reviews (draft Q12) need the
author's model, which result events mostly don't carry.

**Goldens** come from the record's own fold (hiverecord's `Engine`, as `hive fold`) and its events, not from the
atoms (`d4/goldens.py`), so the atoms arm can't be favoured by its own goldens. They are written to a private folder
on vm2 and published only as the score.

## Criterion

- **Score** per answer: 1 if it equals the golden, else 0 (`d4/score.py`): lists of pairs and ids compared as sets
  (Q5 in order), objects exactly (keys and counts), Q10 to 0.01; ids may carry a `task:`/`actor:`/`goal:` prefix.
  No partial credit. A refusal, an unparsable answer, a gateway error or no answer after the last call scores 0.
- **Runs:** each arm answers the 12 questions at the 3 positions once: 36 answers per arm.
- **Atoms wins** if its total is at least **6** higher than the control's (of 36). **Control wins** if its total is
  at least 6 higher. Otherwise: **no difference shown.** Each outcome is published as is.
- Reported beside the score, not part of it: tokens, wall time and tool calls per answer for each arm.

## Harness check (before registration)

One question outside the set ("the type of the event at P", at P3), once per arm, to check the plumbing: both arms
answered it right; the control needed 8 calls until its file's key order was fixed (above), then 1, as the atoms arm.
No question of the set was asked before registration.

## Run

On vm2, as root, in a private folder: `goldens.py`, then `run.py --arm control` and `run.py --arm atoms` (the arms
alternate by position), then `score.py`. The report is published to the operators (ids and counts only; publication
beyond them waits on Ben, R3 plan 6 Q6).
