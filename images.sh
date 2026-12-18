#!/bin/bash
# The three engine images hive-atoms runs (rootless podman), from D0's Containerfiles
# and pins (d0/images/). Builds only what is missing; REBUILD=1 to rebuild.
set -euo pipefail
cd "$(dirname "$0")/d0/images"
if ! command -v podman >/dev/null 2>&1 || ! podman info >/dev/null 2>&1; then
    echo "skip: rootless Podman is unavailable (native CeTTa tests still run; PeTTa tests skip)"
    exit 0
fi
PETTA_104=7037f4c2ad378c52fc328004fe216d5118b674f0   # PeTTa tag v1.0.4 (OmegaClaw's pin)
PETTA_110=76ae601fadde375ee1198451c7502047e2634ef8   # PeTTa tag v1.1.0
CETTA=a9b3a81186529fd99649e437809bdb6f58fce2fd       # zariuq/CeTTa main, 2026-12-17 (VERSION 1.5.0-dev)
build() { local tag=$1; shift; podman image exists "$tag" && [ -z "${REBUILD:-}" ] && { echo "have $tag"; return; }; podman build -q -t "$tag" "$@" . ; }
build localhost/d0-cetta:a9b3a81 -f cetta.Containerfile --build-arg CETTA_COMMIT=$CETTA
build localhost/d0-petta:1.0.4 -f petta.Containerfile --build-arg PETTA_COMMIT=$PETTA_104
build localhost/d0-petta:1.1.0 -f petta.Containerfile --build-arg PETTA_COMMIT=$PETTA_110
