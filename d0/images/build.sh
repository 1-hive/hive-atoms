#!/bin/bash
# Build the four engine images (rootless podman). Pins live here.
set -euo pipefail
cd "$(dirname "$0")"
PETTA_104=7037f4c2ad378c52fc328004fe216d5118b674f0   # tag v1.0.4
PETTA_110=76ae601fadde375ee1198451c7502047e2634ef8   # tag v1.1.0
CETTA=a9b3a81186529fd99649e437809bdb6f58fce2fd       # zariuq/CeTTa main, 2026-12-17 (VERSION 1.5.0-dev)
build() { local tag=$1; shift; podman image exists "$tag" && [ -z "${REBUILD:-}" ] && { echo "have $tag"; return; }; podman build -q -t "$tag" "$@" . ; }
build localhost/d0-petta:1.0.4 -f petta.Containerfile --build-arg PETTA_COMMIT=$PETTA_104
build localhost/d0-petta:1.1.0 -f petta.Containerfile --build-arg PETTA_COMMIT=$PETTA_110
build localhost/d0-cetta:a9b3a81 -f cetta.Containerfile --build-arg CETTA_COMMIT=$CETTA
build localhost/d0-hyperon:0.2.10 -f hyperon.Containerfile
