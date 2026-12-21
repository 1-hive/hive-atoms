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
from .derived import SOURCES, derive
from .mapping import AtomsMap, Typer, data_dir
from .state import encode_state, pin_id, read_state

SPEC_VERSION = "1.2.0"
MANIFEST_SCHEMA = "hive-atoms.manifest/1"
STATE_FILE = "state/head.metta"
LIB_FILE = "lib/hive.metta"
QUERIES_FILE = "lib/queries.metta"         # the named queries (D3)
LIB_FILES = (LIB_FILE, QUERIES_FILE)
POLICY_TYPES = ("hive.initialized", "hive.policy_changed")
MEM_SOURCES = {"mem/claims.metta": "memory"}     # SPEC 14.5: memory.* events and the files they pin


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
    events: list[dict] | None = None                       # the log up to the head, for the derived layer


def lib_path(name: str = LIB_FILE) -> Path:
    return data_dir() / name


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
    lines, policies, events = [], [], []
    for raw in Path(path).read_bytes().splitlines():
        if not raw.strip():
            continue
        if want is not None and not want:
            return
        ev = loads(raw)
        engine.apply(ev)
        lines.append(dumps(ev))
        events.append(ev)
        if ev["type"] in POLICY_TYPES:
            policies.extend({"position": ev["position"], "pin": r["pin"]} for r in ev["refs"] if r["rel"] == "policy")
        if want is None or ev["position"] in want:
            if want is not None:
                want.discard(ev["position"])
            log_digest = digest(b"".join(line + b"\n" for line in lines))
            yield Source(copy.deepcopy(engine.state), {"from": "export", "events": len(lines), "log_digest": log_digest},
                         list(policies), engine.policy, events=list(events))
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
              registry: str | None = None, cache: str | None = None, events: bool = True) -> Source:
    """``GET /v1/state?at=`` and the policy pins up to that position; with ``events``, the
    log up to it too (``GET /v1/events``, for the derived layer). Reads only."""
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
    log = [ev for ev in c.all_events(0) if ev["position"] <= head] if events else None
    return Source(state, {"from": "live"}, policies, policy, c.generation, events=log)


def export_events_with_policy(path: str, policy_dirs: list[str], *, registry: str | None = None,
                              cache: str | None = None):
    """Every event of an export, with the policy in force when it was recorded (the
    fold's own policy, hiverecord's ``Engine``): ``(event, policy)`` pairs, in position
    order. For the log layer (D2): the state layer uses only the final policy."""
    from hiverecord.engine import Engine
    engine = Engine(resolver(policy_dirs, registry, cache))
    for raw in Path(path).read_bytes().splitlines():
        if not raw.strip():
            continue
        ev = loads(raw)
        engine.apply(ev)
        yield ev, engine.policy


def live_events_with_policy(client, policy, *, after: int = 0, upto: int | None = None):
    """Every event after ``after`` (live, read only), typed with one ``policy`` for the
    whole range (DECISIONS 18: a pinned policy per event needs ``--policy``/``--registry``
    to resolve each ``policies_seen`` pin, which D2 does not do; the gateway's own
    checkout types event data the same way ``--live``'s state build does)."""
    for ev in client.all_events(after):
        if upto is not None and ev["position"] > upto:
            return
        yield ev, policy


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


def build(src: Source, out: str | Path, *, level: str = "none", amap: AtomsMap | None = None,
         log: dict | None = None, mem_resolve=None) -> dict:
    """Write the tree; the manifest last. Returns the manifest. ``log`` is the dict
    :func:`hiveatoms.log.append_log` returns (``layers``, ``files``, ``facts``, ``head``):
    when given, its files are written too and the manifest's ``log`` layer and fact count
    reflect it (D2, SPEC 13). Without it the tree has the state layer only (D1).

    The ``mem`` layer (D5, SPEC 14.5) is written when the events hold ``memory.*``
    events, which no record can hold before R10's amendment; ``mem_resolve`` then
    supplies the files they pin."""
    if level not in LEVELS:
        raise BuildError(f"unknown text level {level}")
    amap = amap or AtomsMap()
    policy = src.policy if src.policy is not None else default_typing_policy(src.state)
    typer = Typer(amap, policy)
    lines = encode_state(src.state, typer, level)
    for line in lines:
        check_line(line)
    state_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    libs = {name: lib_path(name).read_bytes() for name in LIB_FILES}
    for data in libs.values():
        for line in data.decode().splitlines():
            check_line(line)
    head = (src.state.get("hive") or {}).get("head", 0)
    late = [ev["position"] for ev in src.events or [] if ev["type"].startswith("memory.") and ev["position"] > head]
    if late:
        raise BuildError(f"mem layer: memory event at position {late[0]}, after the state's head {head}")
    extra = derived_files(src, level)                       # D3: the derived and side layers
    extra.update(_mem_files(src.events or [], mem_resolve, level))   # D5: the mem layer, if any
    out = Path(out)
    _write(out / STATE_FILE, state_bytes)
    for name, data in {**libs, **extra}.items():
        _write(out / name, data)
    files = {STATE_FILE: _file_entry(state_bytes),
             **{name: _file_entry(data) for name, data in {**libs, **extra}.items()}}
    log_layers: list[str] = []
    log_facts = 0
    if log is not None:
        # Old sealed segments remain part of the manifest but are deliberately absent
        # from log["files"]: an incremental tail must never rewrite them.
        for name in log["layers"]:
            if name not in log["files"]:
                data = (out / name).read_bytes()
                files[name] = _file_entry(data)
        for name, data in log["files"].items():
            _write(out / name, data)
            files[name] = _file_entry(data)
        log_layers = log["layers"]
        log_facts = log["facts"]
        feed_path = out / "feed" / "events.jsonl"
        if log.get("feed"):
            prior = feed_path.read_bytes() if log.get("append_feed") and feed_path.is_file() else b""
            new = b"".join((json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
                           for e in log["feed"])
            feed_bytes = prior + new
            _write(feed_path, feed_bytes)
            files["feed/events.jsonl"] = _file_entry(feed_bytes)
        elif feed_path.is_file():
            # An idle incremental update (no new events): the feed from an earlier
            # build is still part of the tree and must stay in the manifest, read
            # back rather than rewritten (SPEC 5.3: every file has an entry).
            files["feed/events.jsonl"] = _file_entry(feed_path.read_bytes())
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
        "layers": {"state": [STATE_FILE], "log": log_layers,
                   "derived": [f for f in extra if f.startswith("derived/")],
                   "side": [f for f in extra if f.startswith("side/")],
                   "mem": [f for f in extra if f.startswith("mem/")]},
        "lib": list(LIB_FILES),
        "files": files,
        "facts": {"state": len(lines), "log": log_facts, **_layer_facts(extra)},
        "sources": {f: SOURCES.get(f) or MEM_SOURCES[f] for f in extra},
        "builder": {"hiveatoms": __version__, "hiverecord": _hiverecord_version()},
    }
    _write(out / "manifest.json", json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode() + b"\n")
    return manifest


def _mem_files(events, resolve, level: str) -> dict[str, bytes]:
    from .mem import MemError, mem_files
    try:
        return mem_files(events, resolve, level)
    except MemError as e:
        raise BuildError(f"mem layer: {e}") from e


def build_mem_tree(events: list[dict], resolve, out: str | Path, *, level: str = "none",
                   amap: AtomsMap | None = None) -> dict:
    """A tree holding only the ``mem`` layer, from a journal of ``memory.*`` events (the
    D5 fixture's form: no record can hold such events before R10's amendment, so there
    is no record fold to put beside it). The manifest is the same schema as any tree's:
    ``head`` is the journal's last position, the record layers are empty, ``layers.mem``
    and ``sources`` name the mem file. Written last, as always."""
    from .mem import MEM_FILE, is_memory
    if level not in LEVELS:
        raise BuildError(f"unknown text level {level}")
    if not events or not all(is_memory(ev) for ev in events):
        raise BuildError("a mem-only tree is built from memory.* events only")
    hives = {ev.get("hive") for ev in events}
    if len(hives) != 1:
        raise BuildError(f"memory events from more than one hive: {sorted(map(str, hives))}")
    files = _mem_files(events, resolve, level)
    amap = amap or AtomsMap()
    out = Path(out)
    for name, data in files.items():
        _write(out / name, data)
    journal = b"".join(dumps(ev) + b"\n" for ev in events)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "spec": SPEC_VERSION,
        "hive": hives.pop(),
        "profile": None,
        "generation": None,
        "head": events[-1]["position"],
        "text_level": level,
        "source": {"from": "memory-journal", "events": len(events), "log_digest": digest(journal)},
        "policy": None,
        "policies_seen": [],
        "typing_policy": None,
        "atoms_map": amap.digest,
        "layers": {"state": [], "log": [], "derived": [], "side": [], "mem": [MEM_FILE]},
        "lib": [],
        "files": {name: _file_entry(data) for name, data in files.items()},
        "facts": {"mem": files[MEM_FILE].count(b"\n")},
        "sources": {MEM_FILE: MEM_SOURCES[MEM_FILE]},
        "builder": {"hiveatoms": __version__, "hiverecord": _hiverecord_version()},
    }
    _write(out / "manifest.json", json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode() + b"\n")
    return manifest


def derived_files(src: Source, level: str) -> dict[str, bytes]:
    """The derived and side layers' files (SPEC-atoms 14), when the build has the log."""
    if src.events is None:
        return {}
    out = {}
    for name, flines in derive(src.events, src.state, level).items():
        for line in flines:
            check_line(line)
        out[name] = ("".join(line + "\n" for line in flines)).encode("utf-8")
    return out


def _layer_facts(files: dict[str, bytes]) -> dict[str, int]:
    out: dict[str, int] = {}
    for name, data in files.items():
        layer = name.split("/", 1)[0]
        out[layer] = out.get(layer, 0) + data.count(b"\n")
    return out


def read_manifest(tree: str | Path) -> dict:
    p = Path(tree) / "manifest.json"
    if not p.is_file():
        raise BuildError(f"{tree}: no manifest.json (not a hive-atoms tree)")
    m = json.loads(p.read_text())
    if m.get("schema") != MANIFEST_SCHEMA:
        raise BuildError(f"{p}: not a {MANIFEST_SCHEMA} manifest")
    return m


def check_tree(tree: str | Path) -> list[str]:
    """Problems with a tree: manifest metadata and the format of every named file."""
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
        if len(data) != entry["bytes"]:
            problems.append(f"{name}: byte count differs from the manifest")
        if data.count(b"\n") != entry["lines"]:
            problems.append(f"{name}: line count differs from the manifest")
        if data and not data.endswith(b"\n"):
            problems.append(f"{name}: no final LF")
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError as e:
            problems.append(f"{name}: not UTF-8: {e}")
            continue
        if name == "feed/events.jsonl":
            from .feed import validate_entry
            prior_position = 0
            for i, line in enumerate(lines, 1):
                try:
                    feed_entry = validate_entry(json.loads(line))
                    if feed_entry["position"] != prior_position + 1:
                        raise ValueError(
                            f"feed position {feed_entry['position']} does not follow {prior_position}"
                        )
                    for j, fact_line in enumerate(feed_entry["facts"], 1):
                        try:
                            check_line(fact_line)
                        except ValueError as e:
                            raise ValueError(f"fact {j}: {e}") from e
                    prior_position = feed_entry["position"]
                except (json.JSONDecodeError, ValueError) as e:
                    problems.append(f"{name}:{i}: {e}")
            if lines and prior_position != m["head"]:
                problems.append(f"{name}: ends at {prior_position}, manifest head is {m['head']}")
            continue
        for i, line in enumerate(lines, 1):
            try:
                check_line(line)
            except ValueError as e:
                problems.append(f"{name}:{i}: {e}")
    return problems


# --------------------------------------------------------------------------- D2: with the log layer
def _typer_cache_of(amap: AtomsMap):
    cache: dict[int, Typer] = {}

    def get(policy) -> Typer:
        key = id(policy)
        t = cache.get(key)
        if t is None:
            t = cache[key] = Typer(amap, policy)
        return t
    return get


def build_tree_from_export(path: str, policy_dirs: list[str], out: str | Path, *, at: int | None = None,
                           level: str = "none", amap: AtomsMap | None = None, registry: str | None = None,
                           cache: str | None = None, with_log: bool = True) -> dict:
    """A tree with the state and (unless ``with_log`` is false) the log layer, built
    fresh from an export, up to ``at`` (default: the export's last position). Always a
    full build from position 1: it is what ``at``'s acceptance test ("a fresh build from
    an export cut there") and the prefix test compare against."""
    from .log import append_log
    amap = amap or AtomsMap()
    pairs = [(ev, pol) for ev, pol in export_events_with_policy(path, policy_dirs, registry=registry, cache=cache)
            if at is None or ev["position"] <= at]
    if not pairs:
        raise BuildError(f"{path}: no events at or before position {at}")
    target = at if at is not None else pairs[-1][0]["position"]
    src = from_export(path, policy_dirs, at=target, registry=registry, cache=cache)
    log_result = None
    if with_log:
        policy_of = {ev["position"]: pol for ev, pol in pairs}
        typer_of_policy = _typer_cache_of(amap)
        log_result = append_log(Path(out), (ev for ev, _ in pairs),
                                lambda ev: typer_of_policy(policy_of[ev["position"]]), level)
    return build(src, out, level=level, amap=amap, log=log_result)


def build_tree_from_live(out: str | Path, *, at: int | None = None, level: str = "none",
                         amap: AtomsMap | None = None, policy_dirs: list[str] | None = None,
                         registry: str | None = None, cache: str | None = None, client=None,
                         with_log: bool = True) -> dict:
    """A tree with the state and (unless ``with_log`` is false) the log layer, built
    fresh from the live record (read only) up to ``at`` (default: the head). One policy
    types the whole range (DECISIONS 18)."""
    amap = amap or AtomsMap()
    c = client or client_from_env()
    src = from_live(at=at, client=c, policy_dirs=policy_dirs, registry=registry, cache=cache)
    log_result = None
    if with_log:
        from .log import append_log
        hive = src.state.get("hive") or {}
        head = hive.get("head", 0)
        policy = src.policy if src.policy is not None else default_typing_policy(src.state)
        typer = Typer(amap, policy)
        events = live_events_with_policy(c, policy, after=0, upto=head)
        log_result = append_log(Path(out), (ev for ev, _ in events), lambda ev: typer, level)
    return build(src, out, level=level, amap=amap, log=log_result)


def event_at(client, pos: int) -> dict:
    """The one event recorded at ``pos`` (read only)."""
    for ev in client.all_events(pos - 1):
        if ev["position"] == pos:
            return ev
        if ev["position"] > pos:
            break
    raise BuildError(f"no event at position {pos}")


def tail_once(tree: str | Path, *, level: str | None = None, amap: AtomsMap | None = None,
             policy_dirs: list[str] | None = None, registry: str | None = None, cache: str | None = None,
             client=None) -> dict:
    """One incremental update of a live tree (plan 2.3 steps 1-5): new events since the
    manifest's head are appended to the log layer (sealing segments as they fill; a
    sealed segment is never touched again), then the state layer is re-rendered whole at
    the new head, then the manifest is written last. The first call on an empty ``out``
    is a full build from position 1."""
    from .log import append_log, scan_log_tree
    out = Path(tree)
    amap = amap or AtomsMap()
    c = client or client_from_env()
    prior = read_manifest(out) if (out / "manifest.json").is_file() else None
    if level is None:
        level = prior["text_level"] if prior else "none"
    elif prior and level != prior["text_level"]:
        raise BuildError(
            f"cannot change an incremental tree's text level from {prior['text_level']} to {level}; "
            "build a new tree"
        )
    resume = scan_log_tree(out)
    if prior:
        if prior["head"] != resume.through:
            raise BuildError(
                f"manifest head {prior['head']} does not match log head {resume.through}; refusing to append"
            )
        if prior["atoms_map"] != amap.digest:
            raise BuildError("the atom map differs from the incremental tree; build a new tree")
    src = from_live(client=c, policy_dirs=policy_dirs, registry=registry, cache=cache)
    hive = src.state.get("hive") or {}
    head = hive.get("head", 0)
    if prior:
        if prior["hive"] != hive.get("hive"):
            raise BuildError(
                f"tree belongs to hive {prior['hive']!r}, live source is {hive.get('hive')!r}; refusing to append"
            )
        if prior["generation"] != src.generation:
            raise BuildError(
                f"record generation changed from {prior['generation']!r} to {src.generation!r}; "
                "rebuild into a new tree"
            )
        if head < prior["head"]:
            raise BuildError(f"live head {head} is behind tree head {prior['head']}; refusing to append")
    policy = src.policy if src.policy is not None else default_typing_policy(src.state)
    typer = Typer(amap, policy)
    events = live_events_with_policy(c, policy, after=resume.through, upto=head)
    log_result = append_log(out, (ev for ev, _ in events), lambda ev: typer, level, resume=resume)
    if log_result["head"] != head:
        raise BuildError(f"event stream ends at {log_result['head']}, but live state is at {head}")
    if c.generation != src.generation:
        raise BuildError(
            f"record generation changed while tailing from {src.generation!r} to {c.generation!r}; "
            "rebuild into a new tree"
        )
    return build(src, out, level=level, amap=amap, log=log_result)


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
