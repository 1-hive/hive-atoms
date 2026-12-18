#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Write tests/golden/<fixture>/atoms@<pos>/ for every hive-record fixture position that
has an expected state@<pos>.json: the manifest and the state layer, at text level all
(fixtures hold no private text). The library is not copied; the manifest names its digest.

    uv run python scripts/make-goldens.py        # rewrite every golden
"""

import shutil
import sys
from pathlib import Path

from hiveatoms.build import STATE_FILE, build, from_export
from hiveatoms.fixtures import fixture_path, fixtures, policy_dir, positions

GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "golden"
LEVEL = "all"


def golden_tree(name: str, pos: int, out: Path) -> None:
    src = from_export(str(fixture_path(name) / "log.jsonl"), [str(policy_dir())], at=pos)
    build(src, out, level=LEVEL)


def main() -> None:
    names = sys.argv[1:] or fixtures()
    for name in names:
        d = GOLDEN / name
        if d.exists():
            shutil.rmtree(d)
        for pos in positions(name):
            tmp = d / f".tmp@{pos}"
            golden_tree(name, pos, tmp)
            dest = d / f"atoms@{pos}"
            dest.mkdir(parents=True)
            shutil.move(tmp / "manifest.json", dest / "manifest.json")
            (dest / "state").mkdir()
            shutil.move(tmp / STATE_FILE, dest / STATE_FILE)
            shutil.rmtree(tmp)
        print(f"{name}: {len(positions(name))} positions")


if __name__ == "__main__":
    main()
