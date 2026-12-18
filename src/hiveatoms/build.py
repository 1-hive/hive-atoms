# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a tree: the state layer at one position, the rule library and the manifest
(SPEC-atoms.md sections 5 and 10). The fold is always the record's own: hiverecord's
engine over an export, or ``GET /v1/state?at=`` from a gateway."""

from __future__ import annotations

import functools
import json
import os
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from hiverecord.canonical import digest, dumps, loads

from . import __version__
from .atoms import LEVELS, check_line, parse_all
from .mapping import AtomsMap, Typer, data_dir
from .state import encode_state, pin_id, read_state

SPEC_VERSION = "1.0.0"
MANIFEST_SCHEMA = "hive-atoms.manifest/1"
STATE_FILE = "state/head.metta"
LIB_FILE = "lib/hive.metta"
POLICY_TYPES = ("hive.initialized", "hive.policy_changed")


class BuildError(RuntimeError):
    pass


@dataclass
class Source:
    """What a build read: the state, and what the manifest says about where it came from."""
    state: dict
    info: dict
    policies: list[dict] = field(default_factory=list)   # [{position, pin}] in force up to the head
    policy: object = None                                  # a loaded hiverecord Policy, to type event data
    generation: str | None = None


def lib_path() -> Path:
    return data_dir() / "lib" / "hive.metta"


def _hiverecord_version() -> str:
    try:
        return version("hiverecord")
    except PackageNotFoundError:
        return "unknown"


# --------------------------------------------------------------------------- sources
def resolver(policy_dirs: list[str] | None, registry: str | None, cache: str | None):
    """hiverecord's own policy resolver (one per process and arguments: it caches the
    trees it has loaded)."""
    return _resolver(tuple(str(Path(d).resolve()) for d in policy_dirs or []), registry, cache)


@functools.cache
def _resolver(policy_dirs: tuple[str, ...], registry: str | None, cache: str | None):
    """hiverecord's own policy resolver. With ``registry``, pinned trees not given as
    directories are materialized through hivepin into ``cache`` (offline), never into
    the user's shared hivepin cache."""
    from hiverecord.pins import PolicyResolver
    if not registry:
        return PolicyResolver(dirs=[Path(d) for d in policy_dirs or []])
    from hivepin import Config, Registry
    cache_dir = Path(cache or os.environ.get("HIVE_ATOMS_CACHE") or Path.home() / ".cache" / "hive-atoms")
    return PolicyResolver(dirs=[Path(d) for d in policy_dirs or []], registry=Registry.load(Path(registry)),
                          config=Config(cache_directory=str(cache_dir / "hivepin")), cache_dir=cache_dir / "policies")


def export_sources(path: str, policy_dirs: list[str], *, positions=None, registry: str | None = None,
                   cache: str | None = None):
    """Fold an exported log once with hiverecord's engine (``hive fold``), yielding a
    :class:`Source` at each of ``positions`` (default: every position)."""
    import copy

    from hiverecord.engine import Engine
    want = set(positions) if positions is not None else None
    engine = Engine(resolver(policy_dirs, registry, cache))
    lines, policies = [], []
    for raw in Path(path).read_bytes().splitlines():
        if not raw.strip():
            continue
        if want is not None and not want:
            return
        ev = loads(raw)
        engine.apply(ev)
        lines.append(dumps(ev))
        if ev["type"] in POLICY_TYPES:
            policies.extend({"position": ev["position"], "pin": r["pin"]} for r in ev["refs"] if r["rel"] == "policy")
        if want is None or ev["position"] in want:
            if want is not None:
                want.discard(ev["position"])
            log_digest = digest(b"".join(line + b"\n" for line in lines))
            yield Source(copy.deepcopy(engine.state), {"from": "export", "events": len(lines), "log_digest": log_digest},
                         list(policies), engine.policy)
    if want:
        raise BuildError(f"the export ends at position {engine.head}, before {min(want)}")


def from_export(path: str, policy_dirs: list[str], *, at: int | None = None, registry: str | None = None,
                cache: str | None = None) -> Source:
    """Fold an exported log with hiverecord's engine (``hive fold``), up to ``at``."""
    if at is None:
        lines = [raw for raw in Path(path).read_bytes().splitlines() if raw.strip()]
        if not lines:
            raise BuildError(f"{path}: an empty log")
        at = loads(lines[-1])["position"]
    return next(export_sources(path, policy_dirs, positions=[at], registry=registry, cache=cache))


def client_from_env():
    from hiverecord.client import Client
    from hiverecord.keys import SigningKey
    missing = [v for v in ("HIVE_URL", "HIVE_ID", "HIVE_KEY_FILE") if not os.environ.get(v)]
    if missing:
        raise BuildError(f"set {', '.join(missing)} (the record to read, and a key to sign reads with)")
    return Client(os.environ["HIVE_URL"], os.environ["HIVE_ID"],
                  SigningKey.from_file(os.path.expanduser(os.environ["HIVE_KEY_FILE"])))


def from_live(*, at: int | None = None, client=None, policy_dirs: list[str] | None = None,
              registry: str | None = None, cache: str | None = None) -> Source:
    """``GET /v1/state?at=`` and the policy pins up to that position. Reads only."""
    c = client or client_from_env()
    state = c.state(at)
    head = (state.get("hive") or {}).get("head", 0)
    policies = []
    for t in POLICY_TYPES:
        for ev in c.all_events(0, type=t):
            if ev["position"] <= head:
                policies.extend({"position": ev["position"], "pin": r["pin"]} for r in ev["refs"] if r["rel"] == "policy")
    policies.sort(key=lambda p: p["position"])
    policy = None
    hive = state.get("hive") or {}
    if hive.get("policy") and (policy_dirs or registry):
        try:
            policy = resolver(policy_dirs, registry, cache)(hive["policy"], hive["profile"])
        except Exception as e:
            raise BuildError(f"cannot load the pinned policy to type event data: {e}") from e
    return Source(state, {"from": "live"}, policies, policy, c.generation)


def default_typing_policy(state: dict):
    """Without the pinned tree, type event data with this hive-record checkout's tree."""
    import hiverecord
    from hiverecord.policy import load_policy, tree_digest
    root = Path(hiverecord.__file__).resolve().parents[2] / "policy"
    profile = (state.get("hive") or {}).get("profile")
    if not profile or not root.is_dir():
        return None
    try:
        return load_policy(root, profile, digest=tree_digest(root))
    except Exception:
        return None


# --------------------------------------------------------------------------- the tree
def _file_entry(data: bytes) -> dict:
    return {"bytes": len(data), "digest": digest(data), "lines": data.count(b"\n")}


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def build(src: Source, out: str | Path, *, level: str = "none", amap: AtomsMap | None = None) -> dict:
    """Write the tree; the manifest last. Returns the manifest."""
    if level not in LEVELS:
        raise BuildError(f"unknown text level {level}")
    amap = amap or AtomsMap()
    policy = src.policy if src.policy is not None else default_typing_policy(src.state)
    typer = Typer(amap, policy)
    lines = encode_state(src.state, typer, level)
    for line in lines:
        check_line(line)
    state_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    lib_bytes = lib_path().read_bytes()
    for line in lib_bytes.decode().splitlines():
        check_line(line)
    out = Path(out)
    _write(out / STATE_FILE, state_bytes)
    _write(out / LIB_FILE, lib_bytes)
    hive = src.state.get("hive") or {}
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "spec": SPEC_VERSION,
        "hive": hive.get("hive"),
        "profile": hive.get("profile"),
        "generation": src.generation,
        "head": hive.get("head", 0),
        "text_level": level,
        "source": src.info,
        "policy": hive.get("policy"),
        "policies_seen": [{"position": p["position"], "pin": pin_id(p["pin"])} for p in src.policies],
        "typing_policy": getattr(policy, "digest", None),
        "atoms_map": amap.digest,
        "layers": {"state": [STATE_FILE], "log": [], "derived": [], "side": [], "mem": []},
        "lib": [LIB_FILE],
        "files": {LIB_FILE: _file_entry(lib_bytes), STATE_FILE: _file_entry(state_bytes)},
        "facts": {"state": len(lines)},
        "builder": {"hiveatoms": __version__, "hiverecord": _hiverecord_version()},
    }
    _write(out / "manifest.json", json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode() + b"\n")
    return manifest


def read_manifest(tree: str | Path) -> dict:
    p = Path(tree) / "manifest.json"
    if not p.is_file():
        raise BuildError(f"{tree}: no manifest.json (not a hive-atoms tree)")
    m = json.loads(p.read_text())
    if m.get("schema") != MANIFEST_SCHEMA:
        raise BuildError(f"{p}: not a {MANIFEST_SCHEMA} manifest")
    return m


def check_tree(tree: str | Path) -> list[str]:
    """Problems with a tree: digests that don't match, lines that break the form rules."""
    tree = Path(tree)
    m = read_manifest(tree)
    problems = []
    for name, entry in sorted(m["files"].items()):
        p = tree / name
        if not p.is_file():
            problems.append(f"{name}: missing")
            continue
        data = p.read_bytes()
        if digest(data) != entry["digest"]:
            problems.append(f"{name}: digest differs from the manifest")
        for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
            try:
                check_line(line)
            except ValueError as e:
                problems.append(f"{name}:{i}: {e}")
    return problems


def read_back(tree: str | Path, amap: AtomsMap | None = None, policy=None) -> dict:
    """The fold state, read back from a tree's state layer."""
    tree = Path(tree)
    m = read_manifest(tree)
    amap = amap or AtomsMap()
    forms = []
    for f in m["layers"]["state"]:
        forms += parse_all((tree / f).read_text("utf-8"))
    if policy is None:
        policy = default_typing_policy({"hive": {"profile": m.get("profile")}})
    return read_state(forms, Typer(amap, policy))
