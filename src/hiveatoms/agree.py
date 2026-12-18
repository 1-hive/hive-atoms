# SPDX-License-Identifier: GPL-3.0-or-later
"""Agreement: a state read back from a tree against the record's fold (SPEC-atoms 10.3)."""

from __future__ import annotations

from .atoms import Withheld, normalize, text_hash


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
    its hash and length are those of the original text."""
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
