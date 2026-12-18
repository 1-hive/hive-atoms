# D0 engine test: result (2026-12-17)

Plan: `~/one-hive-docs/r3-plan-fable-2026-12-17.md` §2.1–2.3, §3 D0. Reproduce with `./run-all.sh` (about 2.5 h; raw results, logs and the full table go to the git-ignored `data/`, as `data/report.md`).

**Data.** 1-hive: `hive export` through the API, read-only (3,565 events, position 3,565). Proto-hive: the existing 2026-12-17 export on this host (10,852 events), not fetched. `project.py` writes facts at text level `all` for 1-hive and `none` for the proto-hive (§2.7). The sets are:
- **s5k**: a position prefix of 1-hive, 5,000 facts.
- **s40k**: the whole 1-hive log, 45,234 facts, 2.0 MB.
- **s130k**: the whole proto-hive log, 118,051 facts, 5.0 MB.
- **s1m**: the proto-hive log repeated 8.5 times with renumbered positions and suffixed ids, 999,992 facts, 46 MB.

Each cell is one cold process in a rootless container: the facts file and one query file are concatenated and loaded with `load_metta_file`. The five queries are a lookup, a 2-way join, a 3-way join, a negative (`collapse` = `()` plus `empty`) and a `collapse`; each answer is checked against values computed in Python. **Every answer from an engine that loaded its file is correct: 360 of 384 cells.** The other 24 are PeTTa 1.1.0 at 1M, which could not load the file. The host was shared, with a load average of about 25 on 32 cores, so PeTTa times vary by up to ±30 % between runs.

## Measured (ids as prefixed symbols, one predicate per field; seconds)

| Engine | 5k | 45k (1-hive) | 118k (proto-hive) | 1M | Peak RSS at 118k / 1M | Extra per query at 118k / 1M |
|---|---|---|---|---|---|---|
| PeTTa 1.0.4 | 0.4 | 3.5 | 9.5 | 81 | 1.2 / 14.5 GB | 3–4 / 3–24 |
| PeTTa 1.1.0 | 0.5 | 5.3 | 16.1 | **fails** (8 GB stack); 159 s with 32 GB | 2.2 / 17.4 GB | 0–6 / – |
| CeTTa (PeTTa dialect) | 0.01 | 0.09 | 0.31 | 3.4 | 30 / 119 MB | <0.1 / ≤1 |
| CeTTa `--lang he` | 0.01 | 0.06 | 0.12 | 1.7 | 40 / 243 MB | <0.1 / ≤0.8 |

Cold load of the other three variants (symbol ids with the generic shape, and string ids with either shape) is within noise of this row on every engine, with one exception. **String ids make some queries much slower:**
- The negative query at 1M: CeTTa 17 s, and with `--lang he` 33 s, against 3 s and 2.5 s with symbol ids.
- PeTTa 1.0.4, string ids with the generic shape, at 118k: 31 s against 13 s.

Symbol ids were never slower.

**Prefix slices of the 1M set on PeTTa** (median of 3 runs, in seconds; one run above 250k):

| Engine | 150k | 200k | 250k | 400k | 500k | 700k |
|---|---|---|---|---|---|---|
| PeTTa 1.0.4 | 20 | 18 | 60 | 40 | 163 | 71 |
| PeTTa 1.1.0 | 19 | 42 | 25 | 52 | 75 | 93 |

Above about 150k facts, PeTTa's load time is erratic and not monotonic in size. It repeats within each size, and peak memory jumps to 4–15 GB. CeTTa loads every slice in 0.3–2.3 s.

## Decisions

- **Id form: prefixed symbols** (`task:g1-1-pool`, `actor:worker.claude.1`, `pin:9f2c41d07a3e`).
  - `.`, `:`, `/` and `-`, digit-led tokens (`1-hive`, `9f2c…`), a leading uppercase letter, a leading `_` and `'` all load, match, compare with `==` and read back unchanged. This holds on all four runtimes (PeTTa 1.0.4 and 1.1.0, CeTTa in both dialects) with plain loading (`bench/probe.metta`).
  - Strings are kept only for text and paths.
- **Fact shape: one predicate per field**, as §2.2 has it. The generic `(ev-d …)` shape is no faster on any engine, its files are 2–5 % larger, and its rules read worse.
- **Engine pins** (bases pinned by digest in `images/*.Containerfile`):
  - PeTTa `v1.1.0` = `76ae601fadde375ee1198451c7502047e2634ef8`. Use it where text strings are loaded; `v1.0.4` = `7037f4c2ad378c52fc328004fe216d5118b674f0` is fine for symbol-only files.
  - CeTTa `a9b3a81186529fd99649e437809bdb6f58fce2fd`. It has no tags; VERSION reads 1.5.0-dev.
  - Bases: `swipl@sha256:6246ac3f…` (SWI-Prolog 11.1.2) and `gcc@sha256:ae5dd864…` (GCC 14.4).
- **30 seconds:**
  - **Yes, for both whole logs today, on every engine.**
    - 1-hive (45k facts): every run, load plus one query, took at most 10 s.
    - Proto-hive (118k facts): the slowest single run of load plus one query was 24.8 s on PeTTa 1.1.0, 14.4 s on 1.0.4, and 0.4 s on CeTTa.
  - **Not at a year's size on PeTTa.** For PeTTa, **cap a slice at 100,000 facts**: loads up to 150k measured 13–21 s, and the worst load plus query at 118k was 24.8 s, so 100k leaves room on a loaded host.
  - CeTTa needs no cap below 1M facts: load is at most 4.4 s.
- **Loading model:** cold load from files stays. No warm server is needed for CeTTa. For PeTTa, slicing as in §2.3 is sufficient, and a warm process is not justified yet.

**Hyperon Experimental 0.2.10 fails, as reported, and worse.** The issue's repro (N distinct `(object oI)` atoms) is correct at 1,023 atoms. At 1,024 the process **aborts** (Rust "non-unwinding panic", SIGABRT), which can't be caught from Python. On real facts it is correct at 2,500 facts (990 distinct tokens) and aborts from 3,000 (1,130 tokens), including on the whole 1-hive log. The limit is about 1,024 distinct symbols or numbers, not atoms (the `trie.rs` decode bug identified in #1076's comments).

## Surprises that should change the plan

1. **CeTTa loads 25–130× faster than PeTTa and uses 40–120× less memory.** It is correct in both dialects on every cell. Make CeTTa the CLI's default engine for `hive-atoms query`, and keep PeTTa as the consumer-compatibility engine in CI. That reverses the order in §2.1 for the CLI only; consumers still run PeTTa.
2. **PeTTa 1.0.4 (OmegaClaw's pin) cannot read a string containing an odd number of `\"`.** The whole file fails with a syntax error; an even count loads by accident.
   - The 1-hive log already has such text (one fact).
   - Rule for SPEC-atoms: strings never contain `\"`; the projector writes `"` as `'`. Otherwise level `labels` or `all` breaks OmegaClaw.
3. **PeTTa 1.1.0 cannot load 1M facts with `run.sh`'s fixed `--stack_limit=8g`.** It parses the whole file before adding anything, needs 17 GB, and loads 1.5–1.7× slower than 1.0.4 at 45k–118k facts.
4. **The proto-hive crosses PeTTa's 150k line in about 2–3 weeks** (≈15k facts a week). Slicing is needed in D2, not later.
5. **The projector must check every id token.** A `harness` value of free text containing `;` became an id. `;` starts a comment in every engine and silently swallowed the rest of the fact. CeTTa reported a "nesting limit" and PeTTa a missing `)`; a smaller file would have loaded wrong without an error.
   - `atoms-map.json` must not list `declaration.harness` as an id.
   - Ids must match `[A-Za-z0-9._:/@+-]+`, falling back to text.
   - CI should check one balanced form per line and no `;` outside strings.
6. **Negation needs `empty`.** The portable subset in §2.1 has no way to drop a result; `empty` works the same on all four runtimes. Add it to the subset.
