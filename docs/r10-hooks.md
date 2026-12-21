# What R10 (writable shared memory) gets from R3

One page for whoever builds R10. R3's deliverable D5 fixes the convention and the fold; it builds no memory writer, and nothing writes a `memory.*` event anywhere.

## What exists

- **A layer.** `mem/claims.metta`, beside the record layers, with its own manifest entry (`layers.mem`) and source line (`sources: {"mem/claims.metta": "memory"}`). SPEC §14.6.
- **One log.** The reserved family `memory.asserted`, `memory.superseded`, `memory.promoted`, `memory.retracted`. Asserting and superseding pin a committed `.metta` file (ref `rel: memory`). The layer is a fold of those events by the same projector (`hiveatoms.mem.fold`), so shared memory stays a projection of the record plus pinned files, with one writer.
- **Wrapped atoms.** Every agent-supplied atom is written only as `(mem claim:<id> <atom>)`, with `mem-source` (the asserting position), `mem-pin`, `mem-supersedes`, `mem-standing` (each transition and its position) and `mem-standing-now`. Shared ids (`task:`, `actor:`, `pin:`, positions) are the record layers' own.
- **Proofs.** The local fixture (`tests/fixtures/mem/`: assert, supersede, retract) folds into one deterministic file at every level, with supersede and retract in `mem-standing` (`tests/test_mem.py`). The negative test asserts every predicate the generator can write (912: policy schemas, atom map, generator literals, library heads, and every head written at all 51 fixture positions) in four arities, and finds none as a bare fact, in Python and in CeTTa; break-out forms (two forms on a line, unbalanced, `;`, `!`, variables, also inside a nested withheld form) are refused; a memory event's own data stays under `memory.` in the log layer (`tests/test_mem_negative.py`).

## How to use it

```sh
uv run hive-atoms mem --events journal.jsonl --files claims-checkout/ --out /tmp/mem --text-level all
uv run hive-atoms query --tree /tmp/mem --layers mem '(match &self (, (mem $c (task.status $t $s)) (mem-standing-now $c asserted $p)) ($c $t $s))'
```

In code, `build(source, out, mem_resolve=resolver)` adds the layer to a record tree once the record holds memory events; `resolver(pin) -> bytes` is hivepin for a real record (`directory_resolver` checks `content_digest` and `object_oid` for a local checkout).

## What R3 deliberately does not give

- **The record side.** hive-record's fold refuses event types its policy lacks, so R10 starts with an amendment that adds the `memory.` family (schemas and legality rules: who may assert, supersede, promote, retract). Until then the projector enforces only the convention's own moves and refuses the rest.
- **A writer:** no command or service emits memory events or commits claim files.
- **The claim-integrity pass.** Its first two rules (no authority inflation, no destructive overwrite) hold by construction here; the third (independent support, through `mem-source` and pins) is R10's.
- **A promotion-gated view, retrieval or ranking.** Ben's `petta-memory` fits this shape; evaluating it is R10's first task.
