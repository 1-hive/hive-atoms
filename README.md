# hive-atoms

One Hive R3: the hive record as MeTTa atoms. D1 builds the **state layer** (the record's own fold at one position, one fact per field), a manifest, and `lib/hive.metta` with `board`, so a MeTTa agent with no record key can render the board (M1 clause 7).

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

# from a gateway (reads only: GET /v1/state, /v1/events?type=, /v1/health)
HIVE_URL=http://127.0.0.1:8470 HIVE_ID=1-hive HIVE_KEY_FILE=~/.config/hive/atoms.key \
  uv run hive-atoms build --live --out /tmp/atoms --text-level all [--at P]

uv run hive-atoms board --tree /tmp/atoms [--engine cetta|petta|petta-1.0.4|petta-1.1.0]
uv run hive-atoms check --tree /tmp/atoms      # digests and line rules
uv run hive-atoms read-state --tree /tmp/atoms # the fold state read back (JSON)
uv run hive-atoms coverage                     # fields atoms-map.json doesn't type
```

The text level defaults to `none` (no text at all; hashes and lengths only). 1-hive uses `all`; the proto-hive stays at `none` until Ben chooses.

## Test

`./ci.sh` runs ruff, the state layer against all 51 hive-record fixture positions (agreement, goldens, text levels, determinism), coverage, the board on CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0, the real exports in `d0/data/` when present, and the read-only seat demo on a scratch record (`scripts/seat-demo.py`). `HIVE_ATOMS_LIVE=1` with `HIVE_URL`, `HIVE_ID` and `HIVE_KEY_FILE` adds the live record, read-only.

Goldens: `uv run python scripts/make-goldens.py` rewrites `tests/golden/<fixture>/atoms@<pos>/`.
