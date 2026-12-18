# SPDX-License-Identifier: GPL-3.0-or-later
"""Coverage: every field of the policy trees, and of the fold state, that
atoms-map.json doesn't type (SPEC-atoms.md section 6.4). A gap is never an error at
build time (an unknown string is withheld prose); this makes it visible."""

from __future__ import annotations

import json
from pathlib import Path

from .mapping import AtomsMap, schema_fields, schema_leaf_type

CONTAINER_TYPES = ("request", "refused", "opaque", "empty", "pin")


def default_policy_root() -> Path:
    import hiverecord
    return Path(hiverecord.__file__).resolve().parents[2] / "policy"


def _covered_by_prefix(path: str, typed: dict[str, str]) -> bool:
    parts = path.split(".")
    for i in range(1, len(parts)):
        p = ".".join(parts[:i])
        if typed.get(p) in CONTAINER_TYPES or typed.get(p.removesuffix("[]")) in CONTAINER_TYPES:
            return True
    return False


def log_gaps(amap: AtomsMap, policy_root: Path) -> tuple[list[str], set[str]]:
    """-> (uncovered event-data fields, every field seen)."""
    from hiverecord.policy import load_policy
    gaps, seen = [], set()
    for profile in amap.raw["profiles"]:
        pol = load_policy(policy_root, profile)
        fields: dict[str, dict] = {}
        for t, v in pol.data_schemas.items():
            for k, s in schema_fields(v.schema).items():
                if k != "ext":
                    fields[f"{t}.{k}" if k else t] = s
        for t, v in pol.ext_schemas.items():
            for k, s in schema_fields(v.schema).items():
                fields[f"{t}.ext.{k}"] = s
        for path, s in sorted(fields.items()):
            seen.add(path)
            if path in amap.log or _covered_by_prefix(path, amap.log):
                continue
            if schema_leaf_type(s) is not None:
                continue
            what = "an object" if (s.get("type") == "object" or "object" in (s.get("type") or [])) else "a string"
            gaps.append(f"log {path} ({profile}): {what} with no type in the schema or the map")
        for kind, ent in pol.entities.items():
            coll = ent.get("collection")
            if coll and coll not in amap.entities:
                gaps.append(f"entity {kind} ({profile}): collection {coll} has no kind in the map")
    return sorted(set(gaps)), seen


def state_gaps(amap: AtomsMap, state: dict, label: str = "state") -> list[str]:
    gaps: set[str] = set()
    typed = amap.state

    def known(path: str) -> bool:
        return path in typed or any(k.startswith(path + ".") or k.startswith(path + "[]") for k in typed) \
            or _covered_by_prefix(path, typed)

    def walk(path: str, v) -> None:
        if typed.get(path) in ("pin", "request"):
            if typed[path] == "pin" and isinstance(v, dict):
                for k, x in v.items():
                    walk(f"pin.{k}", x)
            if typed[path] == "request" and isinstance(v, dict):
                for k in v:
                    if k != "data" and k not in amap.request and not any(r.startswith(k + ".") or r.startswith(k + "[]")
                                                                          for r in amap.request):
                        gaps.add(f"state {path}.{k} ({label}): not in the map's request section")
            return
        if isinstance(v, dict):
            if not v and not known(path):
                gaps.add(f"state {path} ({label}): not in the map")
            for k, x in v.items():
                walk(f"{path}.{k}", x)
        elif isinstance(v, list):
            if not v and not known(path + "[]") and not known(path):
                gaps.add(f"state {path}[] ({label}): not in the map")
            for x in v:
                walk(path + "[]", x)
        elif not known(path):
            gaps.add(f"state {path} ({label}): not in the map")

    for coll, ents in state.items():
        if coll == "hive":
            if ents:
                for k, x in ents.items():
                    walk(f"hive.{k}", x)
            continue
        if coll not in amap.entities:
            gaps.add(f"state collection {coll} ({label}): no kind in the map")
        kind = amap.kind_of(coll)
        for e in ents.values():
            for k, x in e.items():
                walk(f"{kind}.{k}", x)
    return sorted(gaps)


def stale_entries(amap: AtomsMap, seen_log: set[str]) -> list[str]:
    """Map entries that name no field of any profile's schemas (warnings)."""
    return sorted(f"log {p}: in the map but in no schema" for p in amap.log if p not in seen_log)


def uncovered(policy_root: str | Path | None = None, states: list[str | Path] = (), amap: AtomsMap | None = None,
              state_objs: list[tuple[str, dict]] = ()) -> list[str]:
    amap = amap or AtomsMap()
    gaps, _ = log_gaps(amap, Path(policy_root) if policy_root else default_policy_root())
    for s in states:
        gaps += state_gaps(amap, json.loads(Path(s).read_text()), str(s))
    for label, obj in state_objs:
        gaps += state_gaps(amap, obj, label)
    return gaps
