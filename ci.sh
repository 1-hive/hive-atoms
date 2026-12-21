#!/bin/bash
# Local CI for hive-atoms: lint, state layer and goldens, coverage, engines, the seat demo.
#   ./ci.sh                 everything that needs no record
#   HIVE_ATOMS_LIVE=1 ./ci.sh   also the live record, read-only (HIVE_URL, HIVE_ID, HIVE_KEY_FILE)
#   HIVE_ATOMS_LEAK_EXPORT=/private/export.jsonl ./ci.sh   also the leak test on an export (kept outside git)
# Needs uv, rootless podman, and a hive-record checkout at ../hive-record (or HIVE_RECORD_DIR).
set -euo pipefail
cd "$(dirname "$0")"
step() { printf '\n=== %s\n' "$*"; }

step "sync"
uv sync --locked --extra test --quiet
step "ruff"
uv run ruff check src tests scripts
step "engine images (D0's Containerfiles and pins)"
if [ "${HIVE_ATOMS_LOCAL_ONLY:-0}" != 1 ]; then ./images.sh; fi
step "atoms and text levels"
uv run pytest tests/test_atoms.py
step "state layer: agreement, goldens, text levels, determinism (51 fixture positions)"
uv run pytest tests/test_state.py
step "log layer: prefix, as-of, text levels, determinism, segments and slicing"
uv run pytest tests/test_log.py
step "coverage"
uv run pytest tests/test_coverage.py
uv run hive-atoms coverage $(ls "${HIVE_RECORD_DIR:-../hive-record}"/fixtures/*/*/expected/state@*.json | sed 's/^/--state /')
step "board on CeTTa, PeTTa 1.0.4 and PeTTa 1.1.0"
uv run pytest tests/test_board.py
step "D3 named queries, temporal edges and optional real export cross-check"
uv run pytest -rs tests/test_queries.py tests/test_query_edges.py tests/test_query_export.py
step "D5 replay-feed: determinism at three levels, = log layer, = feed, = as-of window"
uv run pytest tests/test_replay_feed.py
step "D5 no future leak: every fixture position, two levels (+ HIVE_ATOMS_LEAK_EXPORT, opt in)"
uv run pytest -rs tests/test_no_future_leak.py
step "D5 mem layer: fixture fold, standings, manifest, refusals; negative test over the generator's vocabulary"
uv run pytest -rs tests/test_mem.py tests/test_mem_negative.py
step "real exports on this host (skipped without d0/data/)"
uv run pytest -rs tests/test_exports.py
step "live record, read-only (skipped unless HIVE_ATOMS_LIVE=1)"
uv run pytest -rs tests/test_live.py
step "the read-only seat on a scratch record (plan 5.2 form A)"
if [ "${HIVE_ATOMS_LOCAL_ONLY:-0}" != 1 ] && command -v podman >/dev/null 2>&1 && podman info >/dev/null 2>&1; then
  uv run python scripts/seat-demo.py
else
  echo "skip: scratch record disabled or needs rootless Podman"
fi
step "ci: all passed"
