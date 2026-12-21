# hive-atoms

One Hive R3: the hive record as MeTTa atoms. D1–D2 build the record's folded **state layer** and append-only **log layer**; D3 adds the **derived**, **side** and query layers; D5 adds the hooks for R9 and R10 (`replay-feed`, the no-future-leak check, the `mem` layer convention). Together with a manifest and `lib/hive.metta`/`lib/queries.metta`, a MeTTa agent with no record key can inspect current state, history and named queries.

- **Spec:** [`SPEC-atoms.md`](SPEC-atoms.md) (normative draft, v1.2.0). Choices the plan left open, or where D0 changed it: [`DECISIONS.md`](DECISIONS.md).
- **Map:** [`atoms-map.json`](atoms-map.json): id fields by kind, text fields by class, for the `core`, `1-hive` and `proto-hive` profiles.
- **D0** (the engine test) is in [`d0/`](d0/RESULT.md), unchanged; its images are reused.

## Use

Needs `uv`, rootless Podman and a hive-record checkout at `../hive-record`.

```sh
uv sync --extra test
./images.sh                                    # CeTTa a9b3a81, PeTTa 1.0.4 and 1.1.0 (D0's Containerfiles)

# from an export, folded by hiverecord's engine
uv run hive-atoms build --from-export log.jsonl --policy ../hive-record/policy --out /tmp/atoms --text-level all
uv run hive-atoms build --from-export log.jsonl --policy ../hive-record/policy --out /tmp/atoms --text-level all --log

# from a gateway (reads only: GET /v1/state, /v1/events?type=, /v1/health)
HIVE_URL=http://127.0.0.1:8470 HIVE_ID=1-hive HIVE_KEY_FILE=~/.config/hive/atoms.key \
  uv run hive-atoms build --live --out /tmp/atoms --text-level all [--at P]

uv run hive-atoms board --tree /tmp/atoms [--engine cetta|petta|petta-1.0.4|petta-1.1.0]
uv run hive-atoms check --tree /tmp/atoms      # manifest metadata, MeTTa, and the JSONL feed
uv run hive-atoms read-state --tree /tmp/atoms # the fold state read back (JSON)
uv run hive-atoms coverage                     # fields atoms-map.json doesn't type
```

The text level defaults to `none` (no text at all; hashes and lengths only). 1-hive uses `all`; the proto-hive stays at `none` until Ben chooses.

Build an as-of cache (conventionally `at/<position>/`) from an export or the read-only gateway:

```bash
uv run hive-atoms at 24 --from-export log.jsonl --policy ../hive-record/policy --out /tmp/atoms/at/24 --text-level all
uv run hive-atoms at --basis-of 25 --from-export log.jsonl --policy ../hive-record/policy --out /tmp/atoms/at/basis-25
```

For a live projector, run `hive-atoms tail --tree /srv/atoms/1-hive` repeatedly. It appends event facts, seals each 1,000-position segment without rewriting it, refreshes state from the record's fold, writes `feed/events.jsonl`, and replaces the manifest last. A tree's hive, generation, text level and atom map are immutable: after a restore or configuration change, build a new tree and swap it in rather than mixing histories or relabelling sealed bytes. Readers can use:

```bash
uv run hive-atoms slice --tree /srv/atoms/1-hive --task r3-d2-log --after 3000 --out /tmp/task-log.metta
uv run hive-atoms follow --tree /srv/atoms/1-hive --types task.reported --from 3000
```

Slices default to the PeTTa-safe limit of 100,000 facts. `follow --once` prints the existing matching feed and exits; without it, `follow` waits for appended lines.

## D5: hooks for R9 (replay) and R10 (memory)

```sh
uv run hive-atoms replay-feed --tree /tmp/atoms --from 3000 --to 3100   # feed lines from the log layer
uv run hive-atoms mem --events tests/fixtures/mem/events.jsonl --files tests/fixtures/mem/files \
  --out /tmp/mem --text-level all                                       # fold a memory journal
uv run hive-atoms query --tree /tmp/mem --layers mem '(match &self (mem-standing-now $c $s $p) ($c $s $p))'
HIVE_ATOMS_LEAK_EXPORT=/private/export.jsonl uv run pytest -rs tests/test_no_future_leak.py
```

`replay-feed` re-emits the log layer as `feed/events.jsonl` lines, deterministic at
every text level. An as-of tree at p holds no position, time, id, text or derived
value from after p (SPEC §10.4; `hiveatoms.leak`). The `mem` layer (SPEC §14.6) wraps
every agent-asserted atom as `(mem <claim> <atom>)`; no record predicate can come out
of it bare. No record can hold `memory.*` events before R10's amendment, so the fixture
is a local journal. What R9 and R10 get, and what R3 does not give them:
[`docs/r9-hooks.md`](docs/r9-hooks.md), [`docs/r10-hooks.md`](docs/r10-hooks.md).

## Test

`./ci.sh` runs ruff, the state layer against all 51 hive-record fixture positions (agreement, goldens, text levels, determinism), coverage, the board on CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0, D3's queries, D5's replay-feed, no-future-leak, `mem` and negative tests, the real exports in `d0/data/` when present, and the read-only seat demo on a scratch record (`scripts/seat-demo.py`). `HIVE_ATOMS_LEAK_EXPORT=/private/export.jsonl` adds the leak test on that export (20 spread positions, level `none` unless `HIVE_ATOMS_LEAK_LEVELS` says otherwise). `HIVE_ATOMS_LIVE=1` with `HIVE_URL`, `HIVE_ID` and `HIVE_KEY_FILE` adds the live record, read-only.

Goldens: `uv run python scripts/make-goldens.py` rewrites `tests/golden/<fixture>/atoms@<pos>/`.

## D3 queries

The build also writes derived attempts, result rounds/standings, first-pass outcomes,
route freshness, durations and lease deadlines, with a source-tagged model-family
side layer. All state comes from hive-record's own fold. SPEC §14 defines each metric.

```sh
uv run hive-atoms ask --list
uv run hive-atoms ask --tree /tmp/atoms first-pass-by 2026-12 --json
uv run hive-atoms ask --tree /tmp/atoms review-pairs
uv run hive-atoms ask --tree /tmp/atoms attempts-by-route
uv run hive-atoms ask --tree /tmp/atoms goal-spend
uv run hive-atoms query --tree /tmp/atoms --layers state '(match &self (task.status $t in_review) $t)'
```

`HIVE_ATOMS_TREE` supplies the default tree. `query`/`ask` use CeTTa by default,
accept the same `--engine` choices as `board`, and have a 20-second default timeout.
Rows are sorted by the caller; `--json` prints one JSON value per line.
`first-pass-by` includes True and False (first review of the first result, by review
month); unreviewed tasks have no row. Attempts count unique router attempt ids, not
repeat decisions. Spend means reported cost, not inferred missing usage.

`task-history` and `unauthorised-approvals` need the log layer: build with `--log`, or
with `hive-atoms tail`/`at`, which always write it. Tests exercise the same production
builder (`tests/log_builder.py`), not a stand-in. `--at P` selects a prebuilt `at/P/`
tree or a tree already at P. `query --task T` / `--goal G` filter only explicit log
links; state and derived facts remain the full snapshot. Missing required layers are
errors.

The [agent skill](skills/hive-atoms/SKILL.md) explains the vocabulary, privacy levels,
and [ten worked examples](skills/hive-atoms/references/examples.md). It is packaged
with the library; deployment through hive-skills and runtime mounts is a separate
integration step. The tree is a copy as of its head; only the record changes reality.

D3's fixture and edge tests are included in `./ci.sh`. In an agent container with
native CeTTa and no PeTTa images, use `HIVE_ATOMS_LOCAL_ONLY=1 ./ci.sh`; unavailable
engines skip, and image builds / the scratch seat are omitted. The operator's full
`./ci.sh` checks PeTTa 1.0.4 and 1.1.0 before merging.

For the read-only real-record cross-check, keep the export **outside the repository**:

```sh
HIVE_ATOMS_QUERY_EXPORT=/private/1-hive.jsonl uv run pytest -rs tests/test_query_export.py
```

This compares first-pass rows to result/review events, unique attempts to routing
decisions, and goal spend to the fold and sums of cost extensions. Optional
`HIVE_ATOMS_QUERY_REPORT=/private/check.json` writes aggregate evidence outside git.
