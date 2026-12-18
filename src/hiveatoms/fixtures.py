# SPDX-License-Identifier: GPL-3.0-or-later
"""hive-record's conformance fixtures (its fixtures/ directory), for goldens and tests."""

from __future__ import annotations

import os
from pathlib import Path


def record_dir() -> Path:
    """The hive-record checkout: HIVE_RECORD_DIR, or the one hiverecord is installed from."""
    env = os.environ.get("HIVE_RECORD_DIR")
    if env:
        return Path(env).expanduser().resolve()
    import hiverecord
    return Path(hiverecord.__file__).resolve().parents[2]


def policy_dir() -> Path:
    """The fixture repository's policy/ is a copy of hive-record's (fixtures/make-repo.sh),
    so its tree digest matches the fixtures' policy pin."""
    return record_dir() / "policy"


def fixtures() -> list[str]:
    """Fixture names, e.g. ``core/happy-path``."""
    root = record_dir() / "fixtures"
    return sorted(f"{d.parent.name}/{d.name}" for d in root.glob("*/*") if (d / "log.jsonl").is_file())


def fixture_path(name: str) -> Path:
    return record_dir() / "fixtures" / name


def positions(name: str) -> list[int]:
    """The positions with an expected ``state@<pos>.json``."""
    exp = fixture_path(name) / "expected"
    return sorted(int(p.stem.split("@")[1]) for p in exp.glob("state@*.json"))


def last_position(name: str) -> int:
    return sum(1 for line in (fixture_path(name) / "log.jsonl").read_bytes().splitlines() if line.strip())
