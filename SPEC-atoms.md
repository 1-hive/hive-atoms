# hive-atoms: the hive record as MeTTa atoms — Specification

Version **1.2.0** (draft for review) · 2026-12-21 · One Hive R3, deliverables D1–D3 and D5

This document is normative for `hive-atoms` 0.1 and for any tool that writes or reads an atom tree. It follows the R3 plan (`one-hive-docs/r3-plan-fable-2026-12-17.md` §2) as amended by the D0 engine test (`d0/RESULT.md`). Where they disagree, D0 wins; every such choice, and every choice the plan left open, is listed in `DECISIONS.md`.

**Built in D1–D3:** the state, log, derived and side layers, the manifest, the rule libraries with `board` and named queries, `atoms-map.json`, as-of trees, slicing, the keyless feed, query/ask, and the agent skill. **D5 (the hooks for R9 and R10):** `replay-feed` (§13.1), the no-future-leak property (§10.4), and the `mem` layer convention with its fold (§14.6). **Not built here:** R9's replay engine and R10's memory writer; no record can hold a `memory.*` event before R10's amendment to hive-record's policy.

---

## 1. Purpose and scope

An atom tree is a deterministic function of a hive record: plain `.metta` fact files that any MeTTa engine can load, so an agent without a record key can read the record's state and history. The tree is a **copy**: the record stays the only authority, and the tree says which position it reflects (`manifest.head`). Nothing in a tree is ever written back.

The **artifact is the contract, not the engine**: a tree is valid if it follows this document, whatever engine reads it.

## 2. Normative language

MUST, MUST NOT, SHOULD and MAY are as in RFC 2119. "The record" is a hive record as specified by hive-record's `SPEC.md` (v1.0 with amendments A1–A9). "Fold state" is SPEC.md §14.1 and §25.3: the JSON object `GET /v1/state?at=` returns.

## 3. Ids

### 3.1 The id rule

An **id** is one symbol: a lowercase kind, a colon, and the record's value:

```
task:g1-1-pool   goal:best-player   actor:worker.claude.1   project:mtg-player
model:claude-opus-5-5   pin:9f2c41d07a3e5b10   repo:mtg-player   event:01a05ceb-4e40-7ce1-a31d-e3a9eb2083e6
```

- The whole token MUST match `^[A-Za-z0-9._:/@+-]+$`. A value that would break this rule is **not an id**: the field is written as text of class `prose` (§8), which is withheld below level `all`. D0 found a free-text `harness` value containing `;` that, written as an id, silently swallowed the rest of its fact on every engine.
- The kind prefix means an id never starts with a digit or an uppercase letter, never reads as a number, and two kinds never collide (a task and a goal may share a name on the record).
- Ids are written as symbols, never strings: D0 measured string ids up to 6× slower on negative queries, and never faster.

### 3.2 Kinds

| Kind | For | Kind | For |
|---|---|---|---|
| `actor` | actor ids | `pool` | router pools |
| `att` | router attempt ids | `profile` | policy profiles (`profile:1-hive`) |
| `commit` | source commits named as bare hex | `project` | projects |
| `event` | event ids (UUIDv7) in the state layer | `proposal` | proposals |
| `exception` | exceptions | `repo` | repositories |
| `goal` | goals | `route` | router routes |
| `harness` | the router's harness names | `runtime` | router runtimes |
| `hive` | hive ids (`hive:1-hive`) | `suite` | canary suites |
| `idem` | idempotency keys | `task` | tasks |
| `mode` | git file modes in pins (`mode:100644`) | `version` | gateway versions |
| `model` | model names (A7 `ext.model`, router models) | `via` | channel attribution (`X-Hive-Via`) |
| `pin` | pins (§7.5) | `claim` | memory claims (§14.6; D5) |

New kinds MAY be added (a minor version, §15). The prefixes `h` (text hashes, §8.3) and `mem` (R10, §14.6) are reserved and MUST NOT be used as kinds. Predicate names `mem` and `mem-…` belong to the `mem` layer alone: no record, derived or side predicate and no library head may use them (§14.6, tested).

**Entity subjects.** Each entity of the fold state is named by its kind and its key: the kind comes from `atoms-map.json`'s `entities` table (collection → kind: `tasks` → `task`). The record's id pattern (`^[a-z0-9][a-z0-9._-]{0,63}$`) guarantees subjects pass the id rule; a key that does not is an error, not a fallback.

**Digests** (`sha256:…`, `sha1:…`, `ed25519:…`) are already prefixed and are written as they are (type `digest`, §7.2).

## 4. Layers

A tree has layers. Each layer is a set of files with one source; the manifest names every file of every layer.

| Layer | Contents | Source | Status |
|---|---|---|---|
| `state` | The fold state at one position | The record's own fold | **D1** (§9) |
| `log` | One group of facts per event | The log | **D2** (§13) |
| `derived` | Attempts, review rounds, standing, durations | Computed from `log` + `state` | D3 (§14) |
| `side` | Model families, skills registry, router log digests | Named files outside the record; never authoritative | D3 (§14) |
| `mem` | Agent-asserted knowledge, wrapped | `memory.*` events and the files they pin | **D5:** convention and fold (§14.6); written by R10 |

**The fold is always the record's own.** A writer MUST take the state from `GET /v1/state?at=p` or from hive-record's standalone fold over an export (`hiverecord.engine.Engine`, as `hive fold` uses). It MUST NOT implement a second fold.

## 5. The tree and the manifest

### 5.1 Layout

```
<tree>/
  manifest.json         written last
  state/head.metta      the state layer at manifest.head
  lib/hive.metta        the rule library (§12)
```

D2 adds `log/`, `at/<p>/` and `feed/`; D3 adds `derived/` and `side/` (plan §2.3); D5 adds `mem/` (§14.6). Files are UTF-8, one form per line, LF line ends, with a final LF.

### 5.2 Writing

Each file is written to a temporary name and renamed into place; **the manifest is written last**. A reader that reads the manifest first and then the files it names sees a consistent tree, provided the writer never rewrites a file in place (D1 rewrites `state/head.metta` by rename only).

### 5.3 The manifest (`hive-atoms.manifest/1`)

| Field | Meaning |
|---|---|
| `schema` | `"hive-atoms.manifest/1"` |
| `spec` | This document's version (`"1.2.0"`) |
| `hive`, `profile` | From the fold state's `hive` |
| `generation` | The record's generation when read live (SPEC.md §17.3); `null` for an export |
| `head` | The position the state layer reflects |
| `text_level` | `none`, `labels` or `all` (§8.2) |
| `source` | `{"from": "live"}`, or `{"from": "export", "events": n, "log_digest": "sha256:…"}` (digest of the canonical JSONL prefix folded), or for a mem-only tree `{"from": "memory-journal", "events": n, "log_digest": …}` (§14.6) |
| `policy` | The policy pin in force at `head` (the fold's `hive.policy`) |
| `policies_seen` | `[{position, pin}]`: every policy pinned by `hive.initialized` and `hive.policy_changed` up to `head`, as pin ids |
| `typing_policy` | Digest of the policy tree used to type event data (§6.3), or `null` |
| `atoms_map` | Digest of the canonical JSON of the `atoms-map.json` used |
| `layers` | `{state, log, derived, side, mem}`: the files of each layer, in load order |
| `lib` | The rule library files |
| `files` | `{path: {bytes, digest, lines}}` for every file |
| `facts` | `{layer: count}` |
| `sources` | `{file: source}` for derived, side and mem files: `log`, `state`, a side-source path, or `memory` (§14.6) |
| `builder` | `{hiveatoms, hiverecord}` versions |

The manifest MUST NOT hold anything that varies between two builds of the same input (no wall-clock time, no host name, no URL): determinism (§10.1) covers it byte for byte.

## 6. Naming and typing

### 6.1 Naming rule

- **State:** `<entity kind>.<field path>`, the path walking the fold state's JSON objects with `.`: `task.status`, `task.ext.spent.tokens`, `goal.escalation.code`. The hive's own fields are `hive.<path>`.
- **Log:** `<event type>.<field path>` within `data`: `review.recorded.verdict`, `task.reported.ext.cost.api.tokens`.
- List elements add no name part: an element is the same predicate with an index argument (§7.4).
- Predicate names MUST match `^[a-z][a-z0-9_-]*(\.[A-Za-z0-9_-]+)*$`. A field name that cannot be written so is an error.

### 6.2 `atoms-map.json`

One hand-kept file says what the schemas cannot (`hive-atoms.map/1`), for every profile listed in its `profiles` (`core`, `1-hive`, `proto-hive`):

- `entities`: collection → kind.
- `state`: the fold state's fields (no schema exists for them), grouped as `ids` (kind → fields), `text` (class → fields) and `types` (type → fields).
- `request`: the fields of a request held in the state (a proposal's `proposed`).
- `log`: event data fields the schemas can't type: `ids` by kind, `text` by class, and `types` (`symbol`, `time`, `opaque`, `refused`, `request`, `empty`).

Field paths are `<prefix>.<path>`, with `[]` for list elements (`actor.keys[]`, `exception.advice[].actor`).

### 6.3 Typing

The type of a field comes, in order, from:

1. `atoms-map.json`;
2. for event data, the field's JSON schema in the policy tree in force (`schemas/events/<type>.schema.json`, `schemas/ext/<type>.schema.json`): `enum` → `enum`; `integer` → `int`; `boolean` → `bool`; a UUIDv7 pattern → `event`; a `sha256:`/`sha1:`/`ed25519:` pattern → `digest`;
3. otherwise the value itself: integers, booleans, nulls, objects and lists are written as such, and **a string is text of class `prose`**, withheld below level `all`.

So a new amendment can never break a writer or leak text; at worst a new string field is less useful until a line is added to the map.

### 6.4 Coverage

`hive-atoms coverage` lists every event-data field of the three profiles' policy trees, every entity collection, and every fold-state field (of the states it is given) that neither the map nor the schema types. CI runs it over the policy tree, every hive-record fixture state and the live 1-hive state; it MUST list nothing. It also lists map entries that name no schema field (stale), as warnings. Once R3 is adopted, the same check should fail the hive-record PR that adds an amendment (plan §2.2 point 5).

## 7. Values

### 7.1 Atoms

A value is an integer, a symbol, a string (§8) or an expression. Floats never appear (the record has none). Facts are flat ground expressions; the only nested expressions a writer emits are the withheld form (§8.3) and, in the `mem` layer only, the wrapped claim atom (§14.6).

### 7.2 Types

| Type | Written as | Read back as |
|---|---|---|
| `int` | integer literal, e.g. `-5`, `3421768` | the integer |
| `bool` | `True` / `False` | the boolean (engines print `true` / `false`) |
| `enum`, `symbol` | the value as a bare symbol, if it matches `^[A-Za-z][A-Za-z0-9_.-]*$` and is not reserved (§7.3); otherwise text of class `label` | the string |
| `id:<kind>` | `<kind>:<value>` (§3); otherwise text of class `prose` | the value without the prefix |
| `digest` | the value as a symbol (`sha256:…`); otherwise text of class `prose` | the string |
| `event` | `event:<uuid>` in the state layer; the event's **position** (an integer) in the log layer (§13) | the UUID |
| `time` | integer **microseconds** since 1970-01-01T00:00:00Z, if the value is RFC 3339 UTC with exactly six fractional digits and round-trips; otherwise text of class `label` | the RFC 3339 string |
| `pin` | `pin:<id>` (§7.5) | the pin object |
| `request` | the request's fields under the field's name (§7.6) | the request object |
| `text:<class>` | §8 | the string, or the withheld form |
| `subject` | not written: it is the fact's subject | the key |

Integers are within ±(2⁵³ − 1) (SPEC.md §7.3); microsecond times are about 1.8 × 10¹⁵ and fit.

### 7.3 Reserved symbols

`null`, `empty-map`, `empty-list`, `withheld`, `True`, `False`. An enum value equal to one of these is written as text of class `label`. (None exists today.)

### 7.4 Null, empty and lists

The state layer is lossless, so absence and emptiness are written:

- A field whose value is JSON `null` is written with the value `null`: `(task.owner task:t1 null)`.
- An empty object is `empty-map`; an empty list is `empty-list`.
- A non-empty object is not written itself; its fields are (one predicate per leaf).
- A list element adds its zero-based **index** as an argument after the subject (and after the indexes of enclosing lists): `(actor.keys actor:w1 0 ed25519:…)`, `(exception.advice.actor exception:e1 1 actor:arb)`.
- A field absent from the JSON has no fact. (`task.ext.notes` appears from a task's first note, SPEC.md §25.3.)

So "is it null" is `(task.owner $t null)`, and "has it a value" is a negative test: `(== (collapse (match &self (task.latest_review.verdict $t $v) $v)) ())` (§11).

### 7.5 Pins

A pin (an R0 pin object) is written as `pin:` + the first 16 hex digits of the SHA-256 of its canonical JSON (hive-record's canonical encoding). Each distinct pin a layer refers to is described once in that layer:

```metta
(pin pin:c5990744346220f7)
(pin.commit_oid pin:c5990744346220f7 sha1:448ba145ab320e3ca6967dccc2ef3c4fd101aa10)
(pin.kind pin:c5990744346220f7 file)
(pin.mode pin:c5990744346220f7 mode:100644)
(pin.path pin:c5990744346220f7 "content/order-2.md")
(pin.repository pin:c5990744346220f7 repo:fixture)
(pin.version pin:c5990744346220f7 1)
```

`pin.path` is text of class `path` (§8.1): withheld at level `none`. The blob is still reachable by `pin.object_oid` (v1 pins) or commit and path (v2). When layers are loaded together, a pin described in two layers gives identical lines; a loader SHOULD drop duplicate lines (D2).

### 7.6 Requests in the state

A proposal's `proposed` is a whole request (SPEC.md §7.2). Its fields are written under `proposal.proposed.<field>`, typed by the map's `request` section; its `data` is typed as the log types `<proposed type>.<path>` (§6.3), so a proposed `task.created` has the same value forms as a recorded one.

## 8. Text

### 8.1 Classes

| Class | Fields (examples) |
|---|---|
| `label` | titles (`task.title`, `goal.title`, `project.title`), actor roles and declarations |
| `prose` | reasons, notes, messages, objectives, relevance lines, outcomes, lessons; **every string field the map doesn't know** |
| `path` | pin paths |
| `external` | `cause.external` (chat message references such as `telegram:<chat>/<message>`) |

### 8.2 Levels

Each tree has one text level, set per hive by whoever runs the writer:

| Level | `label` | `path` | `prose` | `external` |
|---|---|---|---|---|
| `none` | withheld | withheld | withheld | withheld (scheme kept) |
| `labels` | text | text | withheld | withheld (scheme kept) |
| `all` | text | text | text | text |

- The proto-hive: `none` until Ben chooses (its private-text rule: "ids or hashes only").
- 1-hive: `all`.
- The CLI's default is `none`: a tree built without saying gets no text.
- At level `none` a tree MUST contain **no string at all** in its record layers. (The plan's test asks for no text-field string longer than an id; this is stronger and is what CI checks.)

### 8.3 Withheld text

```metta
(goal.objective goal:g1 (withheld text h:aab8586d325f7e0f 14))
(proposal.proposed.cause.external proposal:p1 (withheld telegram h:0c1f… 31))
```

`(withheld <scheme> h:<hash> <length>)`:
- `<hash>`: the first 16 hex digits of SHA-256 over the **original** text's UTF-8 bytes. Equal texts have equal hashes, so withheld texts can still be joined, and anyone holding the record can check a hash.
- `<length>`: the original text's length in Unicode code points.
- `<scheme>`: `text`, or for class `external` the value's URI scheme (`^[a-z][a-z0-9+.-]*:`) when it has one.
- The hash is **unkeyed**: a short label can be found by guessing (§16, open question 1).

### 8.4 Normalization and escaping (from D0)

Text written at a shown level is first **normalized**, the one lossy step:
- `"` becomes `'`. PeTTa 1.0.4 (OmegaClaw's pin) fails to load a whole file containing a string with an odd number of `\"`, and no other escape for `"` (`"`, `\x22\`) is read the same by all three engines (checked in D1).
- Control characters other than tab, line feed and carriage return, U+007F and unpaired surrogates become U+FFFD.

Then it is **escaped**: `\` → `\\`, line feed → `\n`, carriage return → `\r`, tab → `\t`. Nothing else is escaped; `(`, `)`, `;`, `'` and all non-ASCII characters are written as they are. These four escapes load the same on CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0 (checked in D1).

So **strings never contain `\"`**, and a string's closing quote is always the next `"`.

### 8.5 Line form

Every line of every file MUST hold exactly one balanced form, beginning with `(` and ending with `)`, and MUST NOT contain `;` outside a string (`;` starts a comment on every engine). Files hold no comments. `hive-atoms check` verifies this and the manifest digests.

## 9. The state layer

`state/head.metta` holds the fold state at `manifest.head`:

```metta
(hive.head 24)
(hive.hive hive:fixture)
(hive.profile profile:1-hive)
(task task:t1)
(task.status task:t1 in_review)
(task.owner task:t1 actor:w1)
(task.latest_review.verdict task:t1 passed)
(task.ext.spent.tokens task:t1 17000)
(goal.escalation goal:g1 null)
```

- **Hive:** `(hive.<path> <value>)`, with no subject. Before `hive.initialized` the fold's `hive` is `null`, written `(hive null)`.
- **Entities:** one existence fact `(<kind> <subject>)` per entity, then `(<kind>.<path> <subject> [<index>…] <value>)` per field. The `id` field is not written: it is the subject.
- **Pins:** after the entities, each distinct pin once (§7.5).
- **Order** (so builds are byte-identical and diffs read well): the hive's fields by path; then collections by kind; entities by id; within an entity the existence fact, then fields depth-first in code-point key order, list elements in list order; then pins by pin id. Keys sort by code point.

Every field of SPEC.md §14.1 and §25.3 is written, including the ones the board doesn't use. Typing is in `atoms-map.json`'s `state` section.

## 10. Properties

### 10.1 Determinism

Building twice from the same input (the same export, or the same record at the same position and generation), the same `atoms-map.json`, the same typing policy and the same builder version, MUST give byte-identical files, manifest included.

### 10.2 Prefix (D2)

The `log` layer at p MUST be a byte prefix of the `log` layer at q for p < q.

### 10.3 Agreement

The state layer **read back** (the inverse of §7–§9, using the same map) MUST equal `GET /v1/state?at=p`:
- at level `all`, exactly, after normalizing every string as §8.4 does;
- below `all`, the same except that each withheld value's hash and length MUST be those of the original text.

### 10.4 No future leak (D5)

A tree built at p (`at <p>`, `at --basis-of`, or `build --at p`) MUST hold nothing that first appears in the record after p, in any file (state, log, derived, side, the feed, the manifest):

- **positions:** every position slot holds a position ≤ p: the subject of each log fact, `ev-basis`, `ev-cause` and event-typed data; the state's `hive.head` and `*.position`/`*.status_since`; each derived predicate's position arguments; the feed's `position`; the manifest's `head`, `policies_seen` and `source.events`;
- **times:** no microsecond time that first appears after p (`recorded_at` or any time in a later event's data), and no `ev-at` after p's own time. A deadline computed forward from facts at or before p (`task.stale-after`) is not a recorded time;
- **ids:** no event id, idempotency key, pin, or entity, attempt, model or other typed id whose value first appears after p;
- **text:** no string, and no withheld hash, of a text that first appears after p;
- **derived values:** the tree equals, file for file, the build from the export cut at p.

`hiveatoms.leak` checks all five from the raw export (the future sets are computed from the JSON, not from the encoder). Every derived and side predicate is classified by its position arguments; an unclassified one fails the check (§14). R9's shadow trial relies on this property.

## 11. Engines and the portable subset

### 11.1 Engines

| Role | Engine | Pin |
|---|---|---|
| The CLI's default | CeTTa (PeTTa dialect) | `zariuq/CeTTa` `a9b3a81186529fd99649e437809bdb6f58fce2fd` |
| Consumer conformance | PeTTa 1.1.0 | `trueagi-io/PeTTa` `76ae601fadde375ee1198451c7502047e2634ef8` |
| Consumer conformance (OmegaClaw's pin) | PeTTa 1.0.4 | `7037f4c2ad378c52fc328004fe216d5118b674f0` |

Engines run in rootless Podman from D0's images (`d0/images/`: SWI-Prolog 11.1.2 and GCC 14.4 bases pinned by digest), with the tree mounted read-only, no network and no key. Every rule in the library MUST give the same results on all three.

### 11.2 Loading

Files are **concatenated** (layers in manifest order, then the library, then the query) and loaded with the engine's plain loader (`load_metta_file`, `import!`, or the command line). Never `static-import!` (PeTTa issue #256 mangles symbols that begin with an uppercase letter, `_` or a digit).

### 11.3 The portable subset

The tree and the library MAY use only:
- **data:** flat ground facts, one per line: integers, symbols, strings (text only), and the withheld expression; in the `mem` layer, `(mem <claim> <ground expression>)`;
- **queries and rules:** `match` over `&self` with one pattern or a `(, …)` conjunction; `collapse`; `let` and `let*`; `if`; `==`; integer comparison (`<`, `>`, `<=`, `>=`); `empty` (to drop a result: D0 found negation needs it, and it works on every engine); non-recursive `=` rules; ground facts in the library.

Nothing else: no types, no `superpose` over computed results, no module semantics, no custom spaces, no floats, no arithmetic in rules. A tool MUST NOT rely on the order of results: anything that needs counting, summing or ordering is computed by the writer and written as facts (D3), or done by the caller.

## 12. The rule library and `board`

`lib/hive.metta` is in the portable subset. D1 defines `board`, N1's need (M1 clause 7): `!(board)` returns one list of rows:

```metta
(board-hive <hive> <head> <mode> <profile>)
(board-goal <goal> <status> <title> <escalation>)                  ; open goals: proposed, active, completed
(board-task <status> <task> <owner|null> <last activity position> <title>
            <review mark> <block mark> <escalation mark> <reviews mark> <exceptions mark> <violations mark>)
```

(Comments here are for the reader; the file has none.) Open tasks are those in `created`, `assigned`, `in_progress`, `blocked` and `in_review`. A mark is `none` or one of `(review <verdict>)`, `(reviewer <actor>)`, `(review unassigned)`, `(needs <needs> answered|open)`, `(escalated <code>)`, `(reviews <task>)`, `(exceptions <n>)`, `(violations <n>)`.

`hive-atoms board` prints the rows exactly as `hive board` prints the fold (hiverecord `projections.board`): it orders rows by status and id, pads columns, truncates titles to 50 characters and strips id prefixes. It does no selection: which tasks and goals appear, and every mark, is decided by the MeTTa rules. A withheld title shows as `[h:<hash>/<length>]`.

## 13. The log layer (D2; built)

One group of facts per event, in position order. Events are named by their position, so "before" and "after" are integer comparisons.

**Envelope:**

```metta
(ev 3464 review.recorded)
(ev-id 3464 event:01a0…)
(ev-actor 3464 actor:reviewer.codex.1)
(ev-class 3464 reviewer)
(ev-at 3464 1765874231123456)          ; recorded_at, microseconds (§7.2)
(ev-task 3464 task:g1-1-pool)
(ev-goal 3464 goal:g1-learn)
(ev-basis 3464 3463)
(ev-revision 3464 7)                   ; expected_revision
(ev-cause 3464 3460)                   ; cause.event, resolved to its position
(ev-cause-external 3464 "telegram:…")  ; text of class external
(ev-via 3464 via:claude-code)
(ev-idem 3464 idem:rv-3464)
(ev-on-proposal 3464 proposal:p1)
(ev-on-exception 3464 exception:e1)
(ev-verdict 3464 True)                 ; mirror mode: verdict.legal; ev-verdict-code for its code
(ev-ref 3464 review pin:cfdfb566fd06a1b2)
```

**Data:** `(<type>.<path> <position> [<index>…] <value>)`, typed per §6.3, with `event` fields resolved to positions (an event id the log doesn't hold stays `event:<uuid>`).

**`gateway.rejected`** keeps `code`, `by.id`, `by.class`, `retryable`, `refused_size`, `refused_digest`, the refused request's `type` and `task` (type `refused`), and `reason` (prose); `detail` is `opaque` and the refused body is not expanded.

**Pins** are described right after the first event that cites them, so files stay sorted by position.

**Files:** sealed segments of 1,000 positions (`log/000001-001000.metta`), never rewritten, and `log/open.metta`; signatures are not projected. Slicing for an engine (PeTTa: at most 100,000 facts per load, D0) is a line filter over position-sorted text.

### 13.1 The feed and `replay-feed` (D2, D5)

`feed/events.jsonl` holds one JSON object per event, `{"facts", "position", "task", "type"}` (keys sorted, UTF-8, no ASCII escaping): `facts` are exactly that event's log lines, in log order, including the pins it describes for the first time; `task` is the event's task without its prefix, or `null`. `follow` tails it.

`hive-atoms replay-feed --tree T [--from A] [--to B] [--types …] [--tasks …] [--pace X]` prints the same lines for positions A..B (default 1..head) from the tree's **log layer**, each log file checked against its manifest digest first. Its output MUST be byte-identical across runs and builds of the same input, at every text level (the tree's), and MUST equal the feed file's lines and, concatenated, the log layer's lines from A's `ev` fact on. A window A..B on a tree at head ≥ B equals the same replay on the as-of tree at B. `--pace X` only waits between lines (recorded time between events ÷ X); it never changes a byte. A pin first described before A is not repeated: a shadow's starting view is the as-of tree at A − 1, which holds it.

## 14. Derived, side and memory layers

D3 computes derived facts in Python from the **same prefix** of the log and the
record's own fold at `manifest.head`. It MUST NOT reimplement task status, owner,
lease or budget transitions. Each derivation has its own file, and `sources` in the
manifest states whether it reads `log`, `state`, or a named side source. Without
an event prefix (`Source.events is None`) a state-only build omits these layers;
queries that require them MUST report the missing layer.

### 14.1 Attempts: `derived/attempts.metta` (log)

```metta
(attempt att:demo.worker.1 task:demo 1)
(attempt.role att:demo.worker.1 worker)
(attempt.decided att:demo.worker.1 42)
(attempt.decisions att:demo.worker.1 2)
(attempt.route att:demo.worker.1 route:example)
(attempt.tier att:demo.worker.1 standard)
(attempt.model att:demo.worker.1 model:gpt-demo)
(attempt.outcome att:demo.worker.1 result 50)
(attempt.cost.tokens att:demo.worker.1 123)
```

One attempt per distinct `route.decided.data.attempt`, NOT per decision event.
The router's `<task>.<role>.<n>` supplies task role and ordinal. An unrecognized
id has role `unknown` and a zero-based per-task encounter ordinal; no outcome
or cost is inferred for that role. There are no invented attempts for pre-router
history. Decision attributes come from the **last decision for that id**; decision
count preserves repeat decisions. `attempt.decided` is its latest decision position.
Optional attributes are `attempt.computed-tier`, `.pool`, `.mode`, `.harness`,
`.effort`, `.runtime`, `.fact <att> <name> <value>` and `.estimated <att> <name>`.
Missing model is `unknown`; missing optional attributes have no fact.

An attempt span begins at its first decision and ends just before the next
attempt's first decision for the same task and role (`worker` or `review`). Its
outcome is the last relevant event in that span: for workers, result, close,
restart, reassignment, release, decline, cancellation or a review verdict; for
reviewers, review verdict or cancellation. With none, outcome is `none` at the
first decision. Outcomes are observations, not a re-folded task status.

Costs sum `data.ext.cost` on worker report/result/block events or on reviewer
`review.recorded` events within the span. Dimensions are `tokens`, `usd_micros`,
`wall_clock_seconds`, `api.tokens`, `api.usd_micros`, each under `attempt.cost.`.
Tokens default to zero; other absent dimensions have no fact. Missing cost means
unreported usage, not free work. An attempt's route attribution uses its latest
decision even when the route changes within that attempt.

### 14.2 Results: `derived/results.metta` (log)

```metta
(result.round 50 task:demo 1)
(result.author 50 actor:worker)
(result.author-model 50 model:gpt-demo)
(review.result 55 50)
(review.verdict 55 passed)
(review.reviewer 55 actor:reviewer)
(review.reviewer-model 55 model:claude-demo)
(result.first-pass task:demo True)
(result.first-pass.review task:demo 55)
(result.first-pass.month task:demo 202612)
(result.standing 50 reported 50)
(result.standing 50 reviewed-passed 55)
(result.standing 50 accepted 60)
(result.standing-now 50 accepted 60)
```

A result's round is its 1-based `task.result_posted` ordinal within its task.
Review links resolve `data.result_event` to a result position. Author/reviewer
model comes from the event's `ext.model`, else the latest routing decision known
**at the event position** for the matching task/role, else `unknown`. A later
routing retry MUST NOT change an earlier result's model.

`result.first-pass` is present only when the task's first result has a review:
True exactly when its first review is `passed`; False includes `failed` and
`needs_information`. Month is that first review's UTC `YYYYMM`. Later revisions
or verdicts do not change the first-pass outcome; unreviewed tasks have no row.

Standings are historical observations, each with the event position that made
it so: `reported`, `reviewed-passed`, `reviewed-failed` (including
`needs_information`), `superseded` (the next result), `accepted` (`task.closed`
after that result and before its successor). `result.standing-now` is the latest
standing by position. A passed review alone does not imply accepted. These facts
are evidence from the log, not an independent authorization decision.

### 14.3 Routes, durations and leases

`derived/routes.metta` (log) contains:

- `(route.table-pin-last <position>)`: latest table pin, absent before the first pin.
- `(route.decided-last <route> <position>)`, `(route.decided-count <route> <n>)`:
  last decision and number of decision events, including repeats.
- `(route.canary-last <route> <position>)`, `(route.canary-status <route> <status>)`:
  latest canary; every canary counts as recorded, including a failed one.

`derived/durations.metta` (log) contains
`(task.seconds-to-close <task> <seconds>)`: floor of elapsed microseconds / 1,000,000
from task creation to its latest closure, absent without both timestamps.

`derived/leases.metta` (state) contains `(task.stale-after <task> <microseconds>)`
for owned tasks with a recorded lease: `assigned_at + accept_within_seconds` for
`assigned`, `last_activity.at + checkin_every_seconds` for `in_progress`. Other
states have no deadline. `stale-candidates NOW` uses strict `NOW > deadline` and
is advisory. It does not reproduce the supervisor's escalation policy.

### 14.4 Side layer

`side/model-families.json` is a hand-maintained prefix mapping. The first matching
family wins; unknown models have no family. Its canonical JSON SHA-256 is written
as `(side.file side:model-families sha256:...)`. Each mapping fact is
`(model.family <model> <family> side:model-families)`, tagged with that source;
the manifest's `sources` entry gives the source path. It is never authoritative.
The generated file is `side/model-families.metta` and only describes models named
by the derived facts. All identifiers and withheld text follow §7–§8.

Agent assertions MUST NOT be written as record, derived or side facts: they go in
the `mem` layer, wrapped (§14.6).

### 14.5 Query CLI and library

`lib/queries.metta` adds `task-history`, `review-pairs`, `same-family-reviews`,
`first-pass-by`, `attempts-by-route`, `canary-lapsed`, `stale-candidates`,
`unauthorised-approvals`, `standing`, plus `first-passes` and `goal-spend`.
`ask --list` gives their argument and row shapes. `board` remains in `lib/hive.metta`.

`query EXPR` loads selected layers and the library, evaluates `!(collapse EXPR)`,
and prints rows in deterministic caller-side order (integers numerically).
`--json` produces one JSON value per row. Named `ask` loads only the required
layers and uses the same engine adapter. The default engine is CeTTa, default
query timeout 20 seconds; `--engine` and `--timeout` override them. `ask board`
prints the board; `ask board --json` prints its rows as JSON.

`--at P` selects an existing `at/P/` snapshot (D2), or the supplied tree if its
head is P. It never filters a head-state file to pretend it is an older fold.
`--task`/`--goal` filter only **log events**, retaining non-position facts (pins).
Other layers still describe the full snapshot. The CLI does not infer goal
membership for task events without an `ev-goal` fact. For a goal's task history,
join through `task.goal` explicitly. These log queries depend on D2 §13; their
tests build those facts with D2's production log encoder.

`first-pass-by MONTH` returns both True and False rows (§14.2), so the caller can
count passes and a denominator. `unauthorised-approvals` reports goal approvals,
goal acceptances, proposal approvals and exception grants without a `cause.event`
link. An external-only cause is marked `external`; no cause is `none`. This is an
audit candidate list: it does not prove lack of authorization, and a cause-event
link does not prove operator authority. `canary-lapsed` needs a last table pin,
a decision after it, and no canary after it. `goal-spend` reads folded spend.

### 14.6 The `mem` layer (D5: the convention and its fold; R10 writes it)

**Events.** The event-type family `memory.` is reserved for R10. Four types:

| Type | `data` | Refs | Effect |
|---|---|---|---|
| `memory.asserted` | `claim` | exactly one `memory` ref: the claim's file | a new claim, standing `asserted` |
| `memory.superseded` | `claim` (new), `supersedes` (old) | exactly one `memory` ref: the new claim's file | the new claim `asserted`; the old one `superseded` |
| `memory.promoted` | `claim` | none required | standing `promoted` |
| `memory.retracted` | `claim` | none required | standing `retracted` |

A claim id follows the record's id pattern (`^[a-z0-9][a-z0-9._-]{0,63}$`) and is written `claim:<id>`. Other `data` fields (a reason) are allowed; they reach the log layer as `memory.<type>.<path>` facts like any event's data (§13), never the `mem` layer. hive-record's fold refuses event types its policy lacks, so a record can hold these only after R10's amendment adds them; until then the projector meets them only in a local journal (the D5 fixture).

**Claim files.** A committed `.metta` file, pinned by the event: UTF-8, one **ground expression** per non-empty line (no variable, no `!`, no `;` comment, no second form on a line, no bare symbol, number or string). A nested `(withheld <scheme> h:<16 hex> <length>)` is allowed only well formed (§8.3), and its fields are checked like any symbol. Anything else refuses the whole file. Its strings are agent text: class `prose` (§8), withheld below `all`.

**The fold.** `mem/claims.metta`, claims by source position; per claim:

```metta
(mem-source claim:c2 2)                         ; the position of the event that asserted it
(mem-pin claim:c2 pin:42ddc0985f07c652)          ; the file it came from (§7.5; described in a record tree's log layer)
(mem claim:c2 (task.status task:t1 in_review))   ; each atom, in file order, wrapped
(mem-supersedes claim:c2 claim:c1)
(mem-standing claim:c2 asserted 2)               ; every standing, with the position that made it so
(mem-standing claim:c2 retracted 3)
(mem-standing-now claim:c2 retracted 3)
```

Every line begins `(mem`: the layer's predicates are `mem`, `mem-source`, `mem-pin`, `mem-supersedes`, `mem-standing`, `mem-standing-now`. An atom shaped like a record fact is found only through `(mem $c …)`, never as a bare fact: an agent cannot assert something that reads as a record fact (plan §2.9; the claim-integrity pass's first two rules, by construction). The fold refuses re-asserting a claim id, superseding, promoting or retracting an unknown, superseded or retracted claim, and any other `memory.` type: those are R10's legality rules, which belong in the record's policy; until they exist the projector refuses rather than guesses. The fold is deterministic: the same events and file bytes give the same bytes.

**The manifest.** `layers.mem` lists `mem/claims.metta`, `sources` maps it to `memory`, `facts.mem` counts its lines. A tree built from the record has `layers.mem: []` until the record holds memory events. A mem-only tree (`hive-atoms mem`, built from a journal) has empty record layers, no library, `head` = the journal's last position and `source.from: memory-journal`.

**Queries.** `query --layers mem` loads it; `(match &self (mem $c (task.status $t $s)) ($c $t $s))` reads claims, `mem-standing-now` says which still stand.

## 15. Versioning

This document carries a semantic version; the manifest's `spec` states it.

- **Major:** removing or renaming a predicate; changing the form of an existing predicate's values (e.g. seconds for microseconds); removing a kind or a layer.
- **Minor:** adding a predicate, a kind, a layer, a library rule or a manifest field. Adding a map entry for a field that was untyped (withheld prose by §6.3) is minor: the default is documented as provisional.
- **Patch:** clarifications and fixes that change no output.

The record's own amendments are additive, so they add predicates (minor), never change one. The manifest's `atoms_map` digest pins the exact map used.

## 16. Open questions (for Andy)

1. **Unkeyed hashes.** A withheld title can be found by guessing (hash candidate titles). A per-hive key (HMAC) would stop that but also stop anyone outside the hive checking or joining hashes. Proto-hive's rule says "ids or hashes only", so unkeyed meets the letter; Ben may want keyed.
2. **Paths at level `none`.** Pin paths are withheld at `none` (they often carry task names and dates). Agents can still follow a pin by object id. If Ben considers paths safe, move `path` to shown at `none`.
3. **Microseconds.** Times are microseconds so the state reads back exactly. The plan's examples use seconds. Seconds would be friendlier for agents but lossy, or would need a second predicate.
4. **Resolved in D2:** the `ev-*` envelope names in §13 are confirmed. They are compact, keep envelope fields distinct from event-data predicates, and load in the supported PeTTa and CeTTa grammars.

## Appendix A. Conformance in this repository

| Check | Where |
|---|---|
| Agreement, goldens, text levels, determinism on all 51 fixture positions | `tests/test_state.py` |
| Log prefix, as-of, text levels and determinism on all fixture positions | `tests/test_log.py` |
| Board = `hive board` at every fixture snapshot on three engines; every position of every fixture on CeTTa; level `none` | `tests/test_board.py` |
| Coverage | `tests/test_coverage.py`, `hive-atoms coverage` |
| The live 1-hive record (read-only, opt in) | `tests/test_live.py` |
| The read-only seat on a scratch record | `scripts/seat-demo.py` |
| D3 named queries on all 51 fixture snapshots, all engines | `tests/test_queries.py` |
| D3 temporal/negative/privacy cases and CLI | `tests/test_query_edges.py` |
| D3 real export cross-check (opt in) | `tests/test_query_export.py` |
| D5 `replay-feed`: determinism at three levels, = log layer, = feed, = as-of window | `tests/test_replay_feed.py` |
| D5 no future leak at every fixture position (two levels); any export by path (opt in) | `tests/test_no_future_leak.py` |
| D5 `mem` fixture fold, standings, manifest, refusals | `tests/test_mem.py` |
| D5 negative test: no record predicate through the memory path | `tests/test_mem_negative.py` |
| All of it | `./ci.sh` |
