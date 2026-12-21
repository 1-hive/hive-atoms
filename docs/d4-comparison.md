# D4 comparison: answering from the atoms vs. from exported files (registration, DRAFT)

Status: **draft, not registered.** It is registered when Andy (the proto-hive's manager) fixes the criterion below and
this file is committed with `Status: registered` before the first run. After that it changes only by a new commit that
says why, and the result is published whatever it shows (R3 plan 5.1; a loss is a result).

## The question

Does an agent answer questions about the proto-hive's own record more correctly by reasoning over the hive-atoms tree
than an LLM reading the exported record files?

## Arms

- **(a) Control: files.** One model call per question. The prompt (`d4/prompt-control.txt`, frozen here by sha256 at
  registration) holds the question and the record's export up to the frozen position, as JSONL (`hive export`), with no
  tools. If the export doesn't fit the model's context, the newest events that fit are given and the prompt says so.
- **(b) Atoms: ProtoMegaBot2's model with the `hive_atoms` tool.** The same model, the same question text, the as-of
  tree at the frozen position (`hive-atoms at P`, text level `none`), and the tool's four actions (board, list, ask,
  query), up to 8 tool calls per question, no other tools.

Both arms use the same model id (the one ProtoMegaBot2's calls are recorded with, `ext.model`, on the day of the run),
temperature as the gateway serves it, one attempt per question, no retries on a wrong answer.

## Questions

All about ids, states, counts, positions and times: arm (b) sees no free text (text level `none`), so no question asks
for a title, reason or message. All are asked as of one frozen record position `P` (chosen at registration: the head
on the day, rounded down to a multiple of 100). Each has one golden answer computed **from the record's own tools**
(`hive board --at P`, `hive history`, the gateway's `/v1/state?at=P`), not from the atoms, so the atoms arm can't be
favoured by its own goldens.

| # | Question (as of position P) | Answer form | Golden from |
|---|---|---|---|
| Q1 | Which tasks are open, and in which state? | set of (task, state) | `hive board --at P` |
| Q2 | Which tasks are waiting for a review (in_review)? | set of task ids | `/v1/state?at=P` |
| Q3 | Who owns each in-progress task? | set of (task, actor) | `/v1/state?at=P` |
| Q4 | Which goals are active, and how many open tasks does each have? | set of (goal, n) | `/v1/state?at=P` |
| Q5 | For task T1 (chosen at registration: the closed task with the most review rounds), how many review rounds did it take, and which verdict did each round get? | list of verdicts | `hive history T1` |
| Q6 | How many tasks did each worker close in the 30 days before P? | map actor → n | events, by hand script |
| Q7 | Which reviewer recorded the most reviews in those 30 days, and how many? | (actor, n) | events |
| Q8 | Which open tasks have an unanswered question (blocked), and since which position? | set of (task, position) | `/v1/state?at=P` + events |
| Q9 | Which tasks were escalated, with which code? | set of (task, code) | `/v1/state?at=P` |
| Q10 | What fraction of the tasks first reviewed in month M passed their first review? | fraction, 2 decimals | events |
| Q11 | Which task has had the most restarts (attempts)? | task id (ties: set) | events |
| Q12 | Which reviews had an author and reviewer of the same model family? | set of (task, round) | events + `ext.model` |

## Criterion (to be fixed by Andy)

Proposed:

- **Score** per question: 1 if the answer equals the golden (sets compared as sets; counts exact; the fraction to
  0.01), else 0. Partial credit: none. A question an arm refuses or times out on scores 0.
- **Runs:** each arm answers all 12 questions 3 times (3 frozen positions P1 < P2 < P3, each a multiple of 100, the last
  the newest), 36 answers per arm.
- **Atoms wins** if its total is at least 6 higher than the control's (out of 36). **Control wins** if its total is at
  least 6 higher. Otherwise: **no difference shown.** Each outcome is published as is.
- Reported beside the score, not part of it: tokens per answer for each arm, wall time, and for arm (b) the tool calls.

## Run

- `d4/goldens.py` computes the goldens from the record for P1..P3 (operator's side, read-only). Committed with the
  registration; the goldens themselves are written to a private folder and published only as counts and ids.
- `d4/run_control.py` and `d4/run_atoms.py` run the arms; each writes one JSON line per answer.
- `d4/score.py` scores and writes the report.
- Publication: ids and counts only (the proto-hive's text level is `none`; whether ids may be published is Ben's call,
  R3 plan 6 Q6; until he answers, the report goes to Andy and the operators only).

## Open for Andy

1. The criterion above: the margin (6 of 36), the three positions, no partial credit.
2. The model: ProtoMegaBot2's model for both arms (proposed), or a fixed one.
3. Whether arm (b) runs inside the live bot (its real loop and prompt) or as the same model with only the tool
   (proposed: the latter, so the comparison is about the view, not the bot's other habits).
