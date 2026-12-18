# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from hiveatoms.atoms import Withheld, normalize, text_hash
from hiveatoms.fixtures import fixture_path


def podman_ok() -> bool:
    return shutil.which("podman") is not None


def image_ok(image: str) -> bool:
    return podman_ok() and subprocess.run(["podman", "image", "exists", image]).returncode == 0


def live_env() -> dict | None:
    """The live record, read-only: only when HIVE_ATOMS_LIVE=1 and HIVE_URL etc. are set."""
    if os.environ.get("HIVE_ATOMS_LIVE") != "1":
        return None
    if not all(os.environ.get(v) for v in ("HIVE_URL", "HIVE_ID", "HIVE_KEY_FILE")):
        return None
    return {v: os.environ[v] for v in ("HIVE_URL", "HIVE_ID", "HIVE_KEY_FILE")}


def expected_state(name: str, pos: int) -> dict:
    return json.loads((fixture_path(name) / "expected" / f"state@{pos}.json").read_text())


def normalized(v):
    """The fold state as a level-all tree reads back: text normalized (SPEC-atoms 8.1)."""
    if isinstance(v, dict):
        return {k: normalized(x) for k, x in v.items()}
    if isinstance(v, list):
        return [normalized(x) for x in v]
    if isinstance(v, str):
        return normalize(v)
    return v


def agrees(back, orig, path: str = "") -> list[str]:
    """Differences between a read-back state and the fold. A withheld value agrees when
    its hash and length are the original text's (SPEC-atoms 7.3)."""
    if isinstance(back, Withheld):
        if isinstance(orig, str) and back.hash == text_hash(orig) and back.length == len(orig):
            return []
        return [f"{path}: withheld {back} does not match {orig!r}"]
    if isinstance(back, dict) and isinstance(orig, dict):
        out = [f"{path}.{k}: missing in read-back" for k in orig if k not in back]
        out += [f"{path}.{k}: extra in read-back" for k in back if k not in orig]
        for k in back:
            if k in orig:
                out += agrees(back[k], orig[k], f"{path}.{k}")
        return out
    if isinstance(back, list) and isinstance(orig, list):
        if len(back) != len(orig):
            return [f"{path}: {len(back)} items, expected {len(orig)}"]
        return [d for i, (b, o) in enumerate(zip(back, orig, strict=True)) for d in agrees(b, o, f"{path}[{i}]")]
    want = normalize(orig) if isinstance(orig, str) else orig
    return [] if back == want and type(back) is type(want) else [f"{path}: {back!r} != {orig!r}"]


@pytest.fixture(scope="session")
def live():
    env = live_env()
    if env is None:
        pytest.skip("set HIVE_ATOMS_LIVE=1 and HIVE_URL, HIVE_ID, HIVE_KEY_FILE to read the live record")
    return env
