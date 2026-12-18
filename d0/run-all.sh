#!/bin/bash
# D0 engine test, end to end. One command:  ./run-all.sh
# Needs: rootless podman, python3, the `hive` CLI (1-hive read-only export),
# and data/proto-hive.jsonl (a copy of the proto-hive export; never fetched here).
# Writes everything under data/ (git-ignored); prints the result table at the end.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data
if [ ! -s data/1-hive.jsonl ] || [ -n "${REFRESH:-}" ]; then
  HIVE_URL=${HIVE_URL:-http://127.0.0.1:8470} HIVE_ID=${HIVE_ID:-1-hive} \
  HIVE_KEY_FILE=${HIVE_KEY_FILE:-$HOME/.config/hive/operator.key} hive export > data/1-hive.jsonl
fi
[ -s data/proto-hive.jsonl ] || { echo "missing data/proto-hive.jsonl (copy the proto-hive export there)"; exit 1; }
python3 project.py data > /dev/null
images/build.sh
python3 bench/probe.py                                    # symbols and strings, every engine
python3 bench/bench.py --sets s5k,s40k,s130k --reps 3     # ~1 h on a busy host
python3 bench/bench.py --sets s1m --reps-1m 1             # one cold run per cell
bench/slices.sh                                           # 30-second slice, PeTTa stack
podman run --rm --network=none -v "$PWD/data/facts:/facts:ro" -v "$PWD/bench:/bench:ro" \
  localhost/d0-hyperon:0.2.10 python3 /bench/hyperon_probe.py /facts/s40k-sym-field.metta > data/hyperon.out
python3 bench/report.py | tee data/report.md
