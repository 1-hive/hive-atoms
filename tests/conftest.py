# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from hiveatoms.agree import agrees, normalized  # noqa: F401  (re-exported for the tests)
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


@pytest.fixture(scope="session")
def live():
    env = live_env()
    if env is None:
        pytest.skip("set HIVE_ATOMS_LIVE=1 and HIVE_URL, HIVE_ID, HIVE_KEY_FILE to read the live record")
    return env
