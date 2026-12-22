# D4 comparison: result

Score (of 36): files (control) **19**, atoms **36**. Margin needed: 6. Verdict: **atoms wins**.

| position | question | files | atoms |
|---|---|---|---|
| 10600 | Q1 | 0 | 1 |
| 10600 | Q2 | 1 | 1 |
| 10600 | Q3 | 0 | 1 |
| 10600 | Q4 | 0 | 1 |
| 10600 | Q5 | 1 | 1 |
| 10600 | Q6 | 0 | 1 |
| 10600 | Q7 | 1 | 1 |
| 10600 | Q8 | 1 | 1 |
| 10600 | Q9 | 1 | 1 |
| 10600 | Q10 | 1 | 1 |
| 10600 | Q11 | 0 | 1 |
| 10600 | Q12 | 1 | 1 |
| 11600 | Q1 | 1 | 1 |
| 11600 | Q2 | 1 | 1 |
| 11600 | Q3 | 0 | 1 |
| 11600 | Q4 | 1 | 1 |
| 11600 | Q5 | 1 | 1 |
| 11600 | Q6 | 0 | 1 |
| 11600 | Q7 | 1 | 1 |
| 11600 | Q8 | 0 | 1 |
| 11600 | Q9 | 1 | 1 |
| 11600 | Q10 | 0 | 1 |
| 11600 | Q11 | 0 | 1 |
| 11600 | Q12 | 0 | 1 |
| 12600 | Q1 | 0 | 1 |
| 12600 | Q2 | 1 | 1 |
| 12600 | Q3 | 0 | 1 |
| 12600 | Q4 | 0 | 1 |
| 12600 | Q5 | 1 | 1 |
| 12600 | Q6 | 0 | 1 |
| 12600 | Q7 | 1 | 1 |
| 12600 | Q8 | 1 | 1 |
| 12600 | Q9 | 1 | 1 |
| 12600 | Q10 | 0 | 1 |
| 12600 | Q11 | 0 | 1 |
| 12600 | Q12 | 1 | 1 |

Beside the score (not part of it):

| | files | atoms |
|---|---|---|
| tokens per answer (mean) | 87,918 | 43,159 |
| seconds per answer (mean) | 103 | 61 |
| tool calls per answer (mean) | 7 | 4 |
| answers recorded / with an error | 36 / 1 | 36 / 0 |

## Notes (after the run)

- Run 2026-12-22 on vm2, code 8ad2d2a (the registration commit), one attempt per answer, the arms alternating by
  position. The one error: control, P1 Q4: after its 8 calls the model replied without a tool call, which the
  gateway refuses (502, `tool_choice=required was not satisfied`); scored 0 as registered.
- How the atoms arm answered: 111 MeTTa queries of its own, 32 `list` and 10 `board` calls over the 36 questions.
- Where the control lost: questions about the state at P (Q1, Q3, Q4: open tasks, their owners, each goal's open
  tasks), which it must fold from events itself, and counts over hundreds of events (Q6, Q11, and Q8, Q10 at some
  positions), where 8 grep/count calls weren't enough. It scored on questions answerable with one or two patterns
  (Q2, Q5, Q7, Q9, Q12 mostly).
- Reading: with the same model, budget and limits, the atoms tree let the agent answer every question exactly, at
  about half the tokens and time per answer. This is one hive, one model, 12 questions of ids and counts at text
  level `none`; it says nothing yet about questions that need text.
- The data, with ids (Andy, the proto-hive's manager, allowed publishing ids and counts on 2026-12-22): `d4/data/`:
  the questions and goldens at each position, and every answer of both arms with its score, tokens, time and the
  tool calls it made (grep patterns, MeTTa queries). The tools' outputs are left out: the control's are raw record
  lines, with free text. `python3 d4/score.py --work d4/data` reproduces the score.
