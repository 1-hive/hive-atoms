# SPDX-License-Identifier: GPL-3.0-or-later
"""atoms-map.json, and the type of every field (SPEC-atoms.md section 6)."""

from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path

from hiverecord.canonical import digest, dumps

from .atoms import TEXT_CLASSES

UUID_PATTERN = "^[0-9a-f]{8}-[0-9a-f]{4}-7"
DIGEST_PATTERNS = ("^sha256:", "^ed25519:", "^sha1:")
# Types a section's "types" may list. "id:<kind>" and "text:<class>" come from "ids" and "text".
TYPES = ("subject", "int", "bool", "enum", "symbol", "time", "digest", "event", "pin", "request",
         "data", "opaque", "refused", "empty")


def data_dir() -> Path:
    """The installed data directory, or this checkout's root."""
    here = Path(__file__).resolve().parent
    if (here / "_data" / "atoms-map.json").is_file():
        return here / "_data"
    return here.parents[1]


def default_map_path() -> Path:
    return data_dir() / "atoms-map.json"


def section_types(section: dict) -> dict[str, str]:
    """Flatten a section's ``ids``, ``text`` and ``types`` into ``{path: type}``."""
    out: dict[str, str] = {}

    def put(path: str, typ: str) -> None:
        if path in out and out[path] != typ:
            raise ValueError(f"atoms-map: {path} is both {out[path]} and {typ}")
        out[path] = typ

    for kind, paths in section.get("ids", {}).items():
        for p in paths:
            put(p, f"id:{kind}")
    for cls, paths in section.get("text", {}).items():
        if cls not in TEXT_CLASSES:
            raise ValueError(f"atoms-map: unknown text class {cls}")
        for p in paths:
            put(p, f"text:{cls}")
    for typ, paths in section.get("types", {}).items():
        if typ not in TYPES:
            raise ValueError(f"atoms-map: unknown type {typ}")
        for p in paths:
            put(p, typ)
    return out


class AtomsMap:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else default_map_path()
        self.raw_bytes = self.path.read_bytes()
        self.raw = json.loads(self.raw_bytes)
        if self.raw.get("schema") != "hive-atoms.map/1":
            raise ValueError(f"{self.path}: not a hive-atoms.map/1 file")
        self.entities: dict[str, str] = dict(self.raw["entities"])
        self.state = section_types(self.raw["state"])
        self.request = section_types(self.raw["request"])
        self.log = section_types(self.raw["log"])

    @cached_property
    def digest(self) -> str:
        return digest(dumps(self.raw))

    def kind_of(self, collection: str) -> str:
        return self.entities.get(collection, collection)


def schema_leaf_type(schema: dict) -> str | None:
    """What a schema alone says about a leaf; None for a string it can't type."""
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    if "enum" in schema:
        return "enum"
    if t == "integer":
        return "int"
    if t == "boolean":
        return "bool"
    if t == "string":
        pat = schema.get("pattern", "")
        if pat.startswith(UUID_PATTERN):
            return "event"
        if pat.startswith(DIGEST_PATTERNS):
            return "digest"
    return None


def schema_fields(schema: dict, prefix: str = "") -> dict[str, dict]:
    """Every field path of a JSON schema: ``{path: subschema}``; objects without
    properties and leaves both appear; ``[]`` marks list items."""
    out: dict[str, dict] = {}
    t = schema.get("type")
    if t == "object" or "properties" in schema or (isinstance(t, list) and "object" in t):
        props = schema.get("properties", {})
        if not props:
            out[prefix] = schema
        for k, v in props.items():
            out.update(schema_fields(v, f"{prefix}.{k}" if prefix else k))
    elif t == "array":
        out.update(schema_fields(schema.get("items", {}), prefix + "[]"))
    else:
        out[prefix] = schema
    return out


class Typer:
    """The type of each field. ``policy`` (a loaded hiverecord Policy) types event
    data from its schemas; without one, only the map types it."""

    def __init__(self, amap: AtomsMap, policy=None) -> None:
        self.map = amap
        self.policy = policy
        self._log_cache: dict[str, dict[str, str | None]] = {}

    def state(self, path: str) -> str | None:
        return self.map.state.get(path)

    def request(self, path: str) -> str | None:
        return self.map.request.get(path)

    def log(self, event_type: str, path: str) -> str | None:
        """``path`` is relative to the event's data (``ext.model``, ``title``)."""
        full = f"{event_type}.{path}"
        if full in self.map.log:
            return self.map.log[full]
        fields = self._schema_fields(event_type)
        sub = fields.get(path)
        return schema_leaf_type(sub) if sub is not None else None

    def _schema_fields(self, event_type: str) -> dict:
        if event_type in self._log_cache:
            return self._log_cache[event_type]
        out: dict = {}
        if self.policy is not None:
            v = self.policy.data_schemas.get(event_type)
            if v is not None:
                out.update(schema_fields(v.schema))
            e = self.policy.ext_schemas.get(event_type)
            if e is not None:
                out.update({f"ext.{k}": s for k, s in schema_fields(e.schema).items()})
        self._log_cache[event_type] = out
        return out
