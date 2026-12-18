# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a MeTTa engine on a tree, in rootless Podman (SPEC-atoms.md section 11).

The tree is mounted read-only, the container has no network and no key; files are
concatenated (layers, then the rule library, then the query) and loaded with the
engine's plain loader."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .atoms import Atom, ParseError, parse_all


@dataclass(frozen=True)
class EngineSpec:
    name: str
    image: str
    command: tuple[str, ...]
    raw_strings: bool        # prints string contents as they are (PeTTa 1.0.4)


PETTA_CMD = ("swipl", "--stack_limit=8g", "-q", "-s", "/opt/PeTTa/src/main.pl", "--", "/tmp/run.metta", "--silent")
# Images and pins are D0's (d0/images/build.sh): PeTTa by tag and commit, CeTTa by commit.
ENGINES = {
    "cetta": EngineSpec("cetta", os.environ.get("HIVE_ATOMS_IMAGE_CETTA", "localhost/d0-cetta:a9b3a81"),
                        ("/opt/CeTTa/cetta", "/tmp/run.metta"), False),
    "petta-1.1.0": EngineSpec("petta-1.1.0", os.environ.get("HIVE_ATOMS_IMAGE_PETTA_110", "localhost/d0-petta:1.1.0"),
                              PETTA_CMD, False),
    "petta-1.0.4": EngineSpec("petta-1.0.4", os.environ.get("HIVE_ATOMS_IMAGE_PETTA_104", "localhost/d0-petta:1.0.4"),
                              PETTA_CMD, True),
}
ENGINES["petta"] = ENGINES["petta-1.1.0"]
ENGINE_NAMES = ("cetta", "petta", "petta-1.0.4", "petta-1.1.0")


class EngineError(RuntimeError):
    pass


def native_bin(engine: str) -> str | None:
    """The engine's binary on this machine, when it runs natively instead of in Podman: CeTTa only (a standalone
    binary; 1-hive's agent image carries it), when ``HIVE_ATOMS_NATIVE`` is ``1``, or isn't ``0`` and the engine's
    image isn't here (as inside an agent container). ``HIVE_ATOMS_CETTA`` names the binary (default: ``cetta`` on
    PATH)."""
    if engine != "cetta" or os.environ.get("HIVE_ATOMS_NATIVE") == "0":
        return None
    b = shutil.which(os.environ.get("HIVE_ATOMS_CETTA", "cetta"))
    if not b:
        return None
    if os.environ.get("HIVE_ATOMS_NATIVE") == "1" or not shutil.which("podman"):
        return b
    has = subprocess.run(["podman", "image", "exists", ENGINES[engine].image], capture_output=True)
    return None if has.returncode == 0 else b


def run_native(binary: str, tree: Path, files: list[str], query: str, engine: str, timeout: float) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        run_file = Path(tmp) / "run.metta"
        with open(run_file, "wb") as out:
            for f in files:
                out.write((tree / f).read_bytes())
            out.write(query.encode() + b"\n")
        try:
            p = subprocess.run([binary, str(run_file)], capture_output=True, timeout=timeout, cwd=tmp)
        except subprocess.TimeoutExpired as e:
            raise EngineError(f"{engine}: no answer within {timeout:g} s") from e
    out_s, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    if p.returncode != 0:
        raise EngineError(f"{engine} exited {p.returncode}: {(err or out_s)[-2000:]}")
    return out_s


def run(tree: Path, files: list[str], query: str, engine: str = "cetta", timeout: float = 60.0) -> str:
    """The engine's standard output for ``files`` (paths in the tree) plus ``query``."""
    spec = ENGINES[engine]
    tree = Path(tree).resolve()
    for f in files:
        if not (tree / f).is_file():
            raise EngineError(f"{tree / f}: no such file")
    native = native_bin(engine)
    if native:
        return run_native(native, tree, files, query, engine, timeout)
    cat = " ".join(f"'/atoms/{f}'" for f in files)
    script = f'cat {cat} > /tmp/run.metta && printf "%s\\n" "$HIVE_ATOMS_QUERY" >> /tmp/run.metta && exec "$@"'
    cmd = ["podman", "run", "--rm", "--network=none", "--read-only", "--tmpfs", "/tmp",
           "-v", f"{tree}:/atoms:ro", "-e", f"HIVE_ATOMS_QUERY={query}", spec.image,
           "sh", "-c", script, "sh", *spec.command]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise EngineError(f"{engine}: no answer within {timeout:g} s") from e
    # bytes, not text mode: a carriage return inside a string must not become a line feed
    out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    if p.returncode != 0:
        raise EngineError(f"{engine} exited {p.returncode}: {(err or out)[-2000:]}")
    return out


def evaluate(tree: Path, files: list[str], query: str, engine: str = "cetta", timeout: float = 60.0) -> list[Atom]:
    """The results printed for ``query``, parsed."""
    out = run(tree, files, query, engine, timeout)
    try:
        return parse_all(out, file_strings=False, raw_strings=ENGINES[engine].raw_strings)
    except ParseError as e:
        raise EngineError(f"{engine}: unreadable output ({e}): {out[:2000]}") from e


BEGIN, END = "@@hive-atoms-begin", "@@hive-atoms-end"


def evaluate_many(root: Path, trees: list[str], files: list[str], query: str, engine: str = "cetta",
                  timeout: float = 1800.0) -> dict[str, list[Atom] | EngineError]:
    """One container, one engine process per tree (``root/<tree>``): for tests over many
    positions. Each tree's results, or the error it gave."""
    spec = ENGINES[engine]
    root = Path(root).resolve()
    native = native_bin(engine)
    if native:
        res: dict[str, list[Atom] | EngineError] = {}
        for t in trees:
            try:
                res[t] = parse_all(run_native(native, root / t, files, query, engine, timeout),
                                   file_strings=False, raw_strings=spec.raw_strings)
            except (EngineError, ParseError) as e:
                res[t] = e if isinstance(e, EngineError) else EngineError(f"{engine}: unreadable output on {t} ({e})")
        return res
    loop = (
        'for t in "$@"; do '
        f'cat {" ".join(f"/atoms/$t/{f}" for f in files)} > /tmp/run.metta && '
        'printf "%s\\n" "$HIVE_ATOMS_QUERY" >> /tmp/run.metta; '
        f'echo "{BEGIN} $t"; {" ".join(spec.command)} > /tmp/out 2> /tmp/err; rc=$?; cat /tmp/out; '
        f'echo; echo "{END} $t $rc"; head -c 2000 /tmp/err >&2; done'
    )
    cmd = ["podman", "run", "--rm", "--network=none", "--read-only", "--tmpfs", "/tmp",
           "-v", f"{root}:/atoms:ro", "-e", f"HIVE_ATOMS_QUERY={query}", spec.image,
           "sh", "-c", loop, "sh", *trees]
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    stdout, stderr = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    out: dict[str, list[Atom] | EngineError] = {}
    for chunk in stdout.split(BEGIN + " ")[1:]:
        name, _, rest = chunk.partition("\n")
        body, _, tail = rest.rpartition(f"\n{END} {name} ")
        rc = int(tail.split()[0]) if tail.split() else -1
        if rc != 0:
            out[name] = EngineError(f"{engine} exited {rc} on {name}")
            continue
        try:
            out[name] = parse_all(body, file_strings=False, raw_strings=spec.raw_strings)
        except ParseError as e:
            out[name] = EngineError(f"{engine}: unreadable output on {name} ({e}): {body[:500]}")
    for t in trees:
        out.setdefault(t, EngineError(f"{engine}: no output for {t}: {stderr[-1000:]}"))
    return out
