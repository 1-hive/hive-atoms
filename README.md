# hive-atoms

One Hive R3: the hive record as MeTTa atoms. D1–D2 build the record's folded **state layer** and append-only **log layer**, a manifest, and `lib/hive.metta` with `board`, so a MeTTa agent with no record key can inspect current state and history.

- **Spec:** [`SPEC-atoms.md`](SPEC-atoms.md) (normative draft, v1.0.0). Choices the plan left open, or where D0 changed it: [`DECISIONS.md`](DECISIONS.md).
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

## Test

`./ci.sh` runs ruff, the state layer against all 51 hive-record fixture positions (agreement, goldens, text levels, determinism), coverage, the board on CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0, the real exports in `d0/data/` when present, and the read-only seat demo on a scratch record (`scripts/seat-demo.py`). `HIVE_ATOMS_LIVE=1` with `HIVE_URL`, `HIVE_ID` and `HIVE_KEY_FILE` adds the live record, read-only.

Goldens: `uv run python scripts/make-goldens.py` rewrites `tests/golden/<fixture>/atoms@<pos>/`.
