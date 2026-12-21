# Decisions (D1–D5)

Choices made while building D1–D5 where the plan (`r3-plan-fable-2026-12-17.md`) was silent or ambiguous, or where D0 (`d0/RESULT.md`) overrode it. Each is reflected in `SPEC-atoms.md`. **Bold** items are the ones Andy should look at.

## Taken from D0 (D0 wins over the plan)

1. Ids are prefixed symbols (`task:g1-1-pool`), one predicate per field.
2. CeTTa `a9b3a81` is the CLI's default engine; PeTTa 1.1.0 and 1.0.4 are the consumer-conformance engines. `--engine petta` means 1.1.0.
3. Strings never contain `\"`: `"` is written as `'`. I re-checked in D1 that no other escape for `"` (`"`, `\x22\`) reads the same on all three engines, so the rule stays lossy.
4. Every id token must match `[A-Za-z0-9._:/@+-]+`, else the value is text (class `prose`); `declaration.harness` is a label, not an id.
5. `empty` is in the portable subset; each line is one balanced form with no `;` outside strings (checked by `hive-atoms check` and at build time).
6. D0's container images and Containerfiles are reused (`images.sh` builds the three from `d0/images/`).

## The state encoding

7. **The state layer is lossless, so agreement can be exact.** Nulls are written (`(task.owner task:t1 null)`), as are empty objects and lists (`empty-map`, `empty-list`). List elements carry their index as an argument after the subject. "Has no value" is then either a `null` match or a negative test with `collapse`.
8. Each entity has an existence fact, `(task task:t1)`; its `id` field is not written (it is the subject). The hive's own facts have no subject (`(hive.head 3571)`), as in the plan's example.
9. **Times are integer microseconds since the epoch**, not seconds as in the plan's examples: seconds would lose the record's microseconds and break exact agreement. A time that doesn't round-trip stays text.
10. Event ids in the state are `event:<uuid>`: every one has a sibling `position` field already. The log layer (D2) resolves event ids to positions, as the plan says.
11. Pins are `pin:` + 16 hex digits of the SHA-256 of the pin's canonical JSON (the plan's example looked like a commit prefix, which would collide for two files of one commit). Each distinct pin is described once per layer, `(pin.<field> pin:X …)`.
12. A proposal's `proposed` request is typed by the map's `request` section, and its `data` by the log types of the proposed event type.

## Text and privacy

13. **Withheld text is one value, `(withheld <scheme> h:<16 hex> <length>)`**, in place of the text (D0 used two facts). The hash is over the original text, unkeyed; the length is in code points; `<scheme>` keeps a `cause.external` URI scheme (plan §2.7). **Unkeyed hashes of short titles can be guessed**: SPEC §16 asks whether Ben wants a keyed hash.
14. **Pin paths are a text class (`path`), withheld at level `none`**: proto-hive paths carry task names and dates. Agents can still follow a pin by object id. Shown at `labels` and `all`.
15. **The CLI's default text level is `none`**, so a tree built without a choice holds no text. 1-hive passes `--text-level all`.
16. The level-`none` test is stronger than the plan's: the state layer holds no string at all (not only none longer than an id).

## The map and typing

17. `atoms-map.json` has four parts: `entities` (collection → kind), `state` (the fold state has no schema, so the map types all of it), `request`, and `log` (only what the event schemas can't type, for all three profiles). Each part groups ids by kind, text by class, and other types.
18. Event data is typed by the map, then by the schema of the policy in force: the fold's own policy for `--from-export`; for `--live`, the hive-record checkout's tree unless `--policy` or `--registry` is given. In D1 this matters only for a proposal's proposed data. The manifest records the digest used (`typing_policy`).
19. The coverage test checks the policy trees of all three profiles (event data and entity collections) and every field of every fixture state, the live state and (locally) the proto-hive state. It also reports stale map entries; there are none.

## The board

20. `!(board)` returns one collapsed list of rows; MeTTa decides which goals and tasks are open and every mark. Ordering, padding, the 50-character title cut and stripping id prefixes are done by `hive-atoms board` in Python, because the portable subset has no ordering or string operations. A withheld title shows as `[h:<hash>/<length>]`.
21. Engine output is read as bytes (a carriage return in a title must survive) and parsed knowing strings hold no `"`: PeTTa 1.0.4 prints string contents raw; PeTTa 1.1.0 and CeTTa double backslashes.

## Packaging, goldens, seat

22. hive-record is a path dependency (`../hive-record`, editable), as hive-bridge and hive-runtime use it; the GitHub workflow checks hive-record v1.7.0 out beside this repository.
23. Goldens hold the manifest and the state layer at level `all` (fixtures hold no private text). The library is not copied into each; the manifest names its digest. They live here for now; hive-record's `fixtures/build.py` is unchanged.
24. `--registry` materializes pinned policy trees offline into a private cache (`~/.cache/hive-atoms`), never into the shared hivepin cache.
25. **The seat demo uses `hive scratch`** (hiverecord's `scratch.up`): a new Postgres container on tmpfs with its own random port and password and a label; it never connects to 1-hive's database (`1hive-pg`). It is removed by name (never `down --all`, which would also remove other scratch hives) and the demo checks it is gone. The demo runs the gateway in its own process on loopback, replays `1-hive/goal-happy-path` through the HTTP API (log byte-identical to the fixture), registers the projector as actor `atoms`, class `instrument`, with a fresh key (on the scratch record only), and checks every snapshot position on PeTTa 1.0.4 and 1.1.0.
26. Beyond the acceptance list: the board is also checked at every position of every fixture (662) on CeTTa, with titles built to stress strings on all three engines, and on the two real exports in `d0/data/` (proto-hive at level `none` only).

## D2: log layer

27. **The §13 `ev-*` names are final.** They distinguish envelope facts from `<event-type>.<data-path>` facts, remain readable, and use only the shared PeTTa/CeTTa grammar.
28. **Segments cover fixed position ranges, not a fixed number of facts.** `log/000001-001000.metta` seals after position 1000 and is never rewritten; `log/open.metta` holds the current range. The manifest is written last and continues to describe old sealed files during incremental tails.
29. **An as-of tree is a fresh deterministic build under the caller's output directory.** Operators use `at/<p>/` as that directory; the CLI accepts an explicit `--out` so cached and scratch layouts are both possible. State always comes from hive-record's own fold.
30. **Slices default to 100,000 facts.** This applies the D0 PeTTa safety cap even when a caller forgets to name one; callers may choose a smaller cap.
31. **Live event typing uses the policy resolved for the state build.** Offline exports use the policy in force at each event. Resolving every historical live policy pin would require materializing the registry; a live deployment should provide the pinned policy tree and rebuild after policy changes.
32. **Incremental tree identity is immutable.** `tail` refuses a different hive, record generation, text level or atom map, and refuses a live head behind the tree. A restore or configuration change is rebuilt into a new tree and swapped by the operator, as plan §2.3 requires; old sealed segments are never relabelled or combined with the new history.

## D3: queries and derived evidence

33. **Attempts are unique router attempt ids, not route decisions.** Repeat decisions
    use the latest route attributes, while the span starts at the first decision.
    Spans end at the next attempt of the same task and role. Outcome is the latest
    observed relevant event; costs sum reported extensions in that span. Legacy
    work without a route decision does not acquire a synthetic attempt. Unknown
    id shapes get an unknown role. See SPEC §14.1 for exact event/dimension rules.
34. **First pass means the first review of the first result.** The denominator is
    tasks whose first result has a review, month is that review's UTC month, and
    needs_information counts as False. `first-pass-by` returns True and False so
    callers can calculate a rate. `first-passes` is the all-month form.
35. **Accepted means task.closed.** A passed review is a separate standing. Every
    standing has its triggering position; `standing-now` is the latest one.
    These are log observations, not a second fold or a legality decision.
36. Event `ext.model` wins for author/reviewer attribution, then the routing decision
    in force at that event's position, then `unknown`. No actor-name guesses and no
    future decision leaking into past results. Model families are explicit side
    metadata, source-tagged and digested; they never establish authority.
37. `unauthorised-approvals` is a missing-cause audit, not a verdict. It checks
    goal approval/acceptance, proposal approval and exception grant. External-only
    links remain candidates. A cause event suppresses a row but proves no authority.
38. Canary freshness means any recorded canary after the last table pin, regardless
    of verdict; `route.canary-status` supplies the verdict. With no pin there is no
    baseline, hence no lapsed row. Lease candidates are owned assigned/in_progress
    tasks, using assigned_at/check-in activity respectively, and strict lateness.
39. `query` wraps one expression in collapse; Python orders and formats rows and
    handles counts/sums outside MeTTa. `ask` uses explicit required layers. Missing
    history produces an error. Log slicing leaves state/derived layers whole and
    does not infer goal membership from task state. As-of queries select complete
    prebuilt snapshots; D2 supplies their builder and production log facts.
40. The skill is shipped in `skills/hive-atoms/` and the wheel. Registering it through
    hive-skills and mounting trees in runtime task containers need their own allowed
    repository scope; this order permits changes only to hive-atoms. The report
    names those integration steps for the operator rather than modifying R4/runtime.
41. `HIVE_ATOMS_LOCAL_ONLY=1 ./ci.sh` runs installed engines without building images
    or starting a scratch seat. The default full CI remains unchanged in intent;
    the operator must run it with both PeTTa versions before merging. Native CeTTa
    now participates in the existing board tests as well as D3 tests.

## D5: hooks for R9 (replay) and R10 (memory)

42. **`replay-feed` reads the log layer, not `feed/events.jsonl`.** The log layer is the
    normative, digested part of the tree; each log file is checked against its manifest
    digest before a line is printed. The output is the feed's own JSON form, so the tests
    can require byte equality with the feed file and with the log layer. A tree has one
    text level; "at any text level" means at the level of whichever tree is replayed
    (the tests build all three). A pin first described before `--from` is not repeated:
    the shadow's starting view is the as-of tree at `--from` − 1, which has it.
43. `--pace X` divides the recorded time between events by X and only sleeps; it has
    no cap and never changes a byte. `--types`/`--tasks` filter as `follow` does.
44. **The leak check looks for five kinds, from the raw export.** "From after p" means
    *first appears* after p: a time, id or text that also occurs in some event at or
    before p is not future. Future sets come from the events' JSON (every string, time,
    envelope id, map-typed id, attempt id and pin), not from the encoder. Positions are
    checked in their slots, known by construction; derived and side predicates use a
    closed table (`hiveatoms.leak.DERIVED_POSITION_ARGS`), and an unclassified one fails.
    `task.stale-after` is a deadline computed forward from facts at or before p, so it
    may equal a later event's time by coincidence (the fixtures' round-minute times do);
    its time slot is exempt and it is covered by its inputs and by the cut build.
    Derived values in general are covered by comparing the as-of tree, every file, with
    the tree built from the export physically cut at p.
45. The leak test runs at **every** position 1..N−1 of every fixture (not only the 51
    snapshot positions), at levels `none` and `all`. On an export it is opt in
    (`HIVE_ATOMS_LEAK_EXPORT`), at 20 positions spread evenly over 1..N−1 (both ends
    included), at level `none` unless `HIVE_ATOMS_LEAK_LEVELS` says otherwise, so the
    proto-hive's text never reaches a tree. Pinned policies resolve offline from the
    hive-record checkout, as in `test_query_export.py`. The report it can write holds
    counts only.
46. **Claims are `claim:<id>`, a new kind**, not `mem:<id>`: the `mem` prefix stays the
    layer's predicate namespace (`mem`, `mem-…`), which no other layer or library uses.
    Claim ids follow the record's id pattern.
47. **The `memory.` family has four types**, the plan's four verbs: `asserted`,
    `superseded` (new `claim` plus `supersedes`), `promoted`, `retracted`. Asserting and
    superseding pin exactly one file (ref `rel: memory`); promoting and retracting pin
    none. Other data (a reason) stays in the log layer as `memory.<type>.<path>` facts.
48. Standings keep every transition with its position, plus `mem-standing-now`, as
    `result.standing` does. A superseded or retracted claim's atoms stay in the layer
    (the journal is append-only); readers filter by `mem-standing-now`.
49. **A claim file is parsed and re-rendered, never copied.** One ground expression per
    non-empty line; a variable, `!`, a `;` comment, a second form, a bare atom or a bad
    string refuses the whole file. Strings are class `prose`, withheld below `all`.
    Every parsed representation is checked, including the fields of a nested withheld
    form, which must be well formed (review 1, R1: `(withheld text $hash 3)` had slipped
    through as a parsed withheld value); the rendered fact is checked again, token by
    token, for `$` and `!`.
50. A move the convention doesn't allow (re-assert, supersede/promote/retract an
    unknown, superseded or retracted claim, an unknown `memory.` type, a changed pinned
    file) refuses the fold, and the build. R10's legality rules belong in the record's
    policy; until they exist the projector refuses rather than guesses.
51. **The fixture is a local journal and builds a mem-only tree** (`hive-atoms mem`):
    hive-record's fold refuses event types its policy lacks, so no record (and no
    export the fold accepts) can hold `memory.*` events before R10's amendment. A record
    build writes the layer from its own `memory.*` events once they exist, and refuses
    memory events after the state's head. Nothing here writes an event anywhere.
52. `mem-pin` is added (the plan names `mem-source` and `mem-standing`) so a claim's
    file is reachable with only the `mem` layer loaded. Pin descriptions (`pin.*`) are
    not copied into the `mem` layer: they are record predicates and stay in the log.
53. **The negative test's vocabulary is the generator's** (`hiveatoms.vocab`): every
    event-data path of the three profiles' policies with its prefixes, every map path
    (requests and refused bodies expanded), every predicate literal of the generator
    modules, every head symbol of the libraries, and every head written at all 51
    fixture positions (912 in all; the static part covers every head written). Each is
    asserted in four arities at levels `none` and `all`, and read back with CeTTa.
54. SPEC-atoms 1.2.0 is a minor version (§15): a layer's convention, a kind, predicates,
    a manifest source value. The goldens change only in their manifest's `spec` field.
