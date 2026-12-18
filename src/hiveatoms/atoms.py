# SPDX-License-Identifier: GPL-3.0-or-later
"""Atoms: the values a fact holds, how they are written, and how they are read back
(SPEC-atoms.md sections 3, 7 and 8)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime

# An id token: one symbol, safe on every engine (D0). Anything else is text.
ID_RULE = re.compile(r"^[A-Za-z0-9._:/@+-]+$")
# An enum or other bare symbol: starts with a letter, so it never reads as a number.
SYMBOL_RULE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
# A predicate name: <entity or event type>.<field path>, or a reserved word.
PREDICATE_RULE = re.compile(r"^[a-z][a-z0-9_-]*(\.[A-Za-z0-9_-]+)*$")
# Reserved symbols: never an enum value (SPEC-atoms 7.2).
NULL, EMPTY_MAP, EMPTY_LIST, WITHHELD = "null", "empty-map", "empty-list", "withheld"
RESERVED = frozenset({NULL, EMPTY_MAP, EMPTY_LIST, WITHHELD, "True", "False"})
SCHEME = re.compile(r"^([a-z][a-z0-9+.-]{0,31}):")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
TEXT_CLASSES = ("label", "prose", "path", "external")
LEVELS = {"none": frozenset(), "labels": frozenset({"label", "path"}),
          "all": frozenset(TEXT_CLASSES)}


@dataclass(frozen=True)
class Sym:
    name: str


@dataclass(frozen=True)
class Text:
    """A string atom. ``value`` is the text as written (already normalized)."""
    value: str


@dataclass(frozen=True)
class Withheld:
    """Text below the tree's level: ``(withheld <scheme> h:<16 hex> <length>)``."""
    scheme: str
    hash: str
    length: int


@dataclass(frozen=True)
class Expr:
    items: tuple


Atom = int | Sym | Text | Withheld | Expr


# --------------------------------------------------------------------------- text
def normalize(s: str) -> str:
    """The one lossy step (D0): ``"`` becomes ``'``; control characters other than
    tab, line feed and carriage return, and unpaired surrogates, become U+FFFD."""
    out = []
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append("'")
        elif (o < 0x20 and ch not in "\t\n\r") or o == 0x7F or 0xD800 <= o <= 0xDFFF:
            out.append("�")
        else:
            out.append(ch)
    return "".join(out)


_ESC = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNESC = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}


def quote(s: str) -> str:
    return '"' + "".join(_ESC.get(c, c) for c in normalize(s)) + '"'


def text_hash(s: str) -> str:
    return "h:" + hashlib.sha256(s.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def withheld(s: str, cls: str) -> Withheld:
    m = SCHEME.match(s) if cls == "external" else None
    return Withheld(m.group(1) if m else "text", text_hash(s), len(s))


def text(s: str, cls: str, level: str) -> Atom:
    return Text(normalize(s)) if cls in LEVELS[level] else withheld(s, cls)


# --------------------------------------------------------------------------- times
def time_to_int(s: str) -> int | None:
    """RFC 3339 UTC with microseconds -> microseconds since the epoch; None unless it
    round-trips exactly."""
    try:
        dt = datetime.strptime(s, TIME_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None
    n = (dt - datetime(1970, 1, 1, tzinfo=UTC)) // _US
    return n if int_to_time(n) == s else None


_US = datetime(1970, 1, 1, 0, 0, 0, 1, tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)


def int_to_time(n: int) -> str:
    return (datetime(1970, 1, 1, tzinfo=UTC) + n * _US).strftime(TIME_FORMAT)


# --------------------------------------------------------------------------- render
def render(a: Atom) -> str:
    if isinstance(a, bool):
        return "True" if a else "False"
    if isinstance(a, int):
        return str(a)
    if isinstance(a, Sym):
        return a.name
    if isinstance(a, Text):
        return quote(a.value)
    if isinstance(a, Withheld):
        return f"({WITHHELD} {a.scheme} {a.hash} {a.length})"
    if isinstance(a, Expr):
        return "(" + " ".join(render(x) for x in a.items) + ")"
    raise TypeError(f"not an atom: {a!r}")


def fact(pred: str, *args: Atom) -> str:
    if not PREDICATE_RULE.match(pred):
        raise ValueError(f"not a predicate name: {pred!r}")
    return "(" + " ".join([pred, *(render(a) for a in args)]) + ")"


# --------------------------------------------------------------------------- parse
class ParseError(ValueError):
    pass


def tokens(src: str, *, file_strings: bool = True, raw_strings: bool = False):
    """Tokens of MeTTa text. ``file_strings``: strings use this spec's escapes (our own
    files). Otherwise strings are as an engine prints them: ``raw_strings`` (PeTTa 1.0.4)
    prints the content as is; the others double the backslash. Strings never hold ``"``."""
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            j = src.find('"', i + 1)
            if j < 0:
                raise ParseError(f"unclosed string at {i}")
            body = src[i + 1:j]
            if file_strings:
                yield Text(_unescape(body, full=True))
            elif raw_strings:
                yield Text(body)
            else:
                yield Text(_unescape(body, full=False))
            i = j + 1
        else:
            j = i
            while j < n and src[j] not in ' \t\r\n()"':
                j += 1
            yield src[i:j]
            i = j


def _unescape(body: str, *, full: bool) -> str:
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if full and nxt in _UNESC:
                out.append(_UNESC[nxt])
                i += 2
                continue
            if not full and nxt == "\\":
                out.append("\\")
                i += 2
                continue
            if full:
                raise ParseError(f"unknown escape \\{nxt}")
        out.append(c)
        i += 1
    return "".join(out)


_INT = re.compile(r"^-?[0-9]+$")


def parse_all(src: str, **kw) -> list[Atom]:
    """Every top-level form in ``src``."""
    stack: list[list] = [[]]
    for tok in tokens(src, **kw):
        if tok == "(":
            stack.append([])
        elif tok == ")":
            if len(stack) == 1:
                raise ParseError("unbalanced )")
            items = stack.pop()
            stack[-1].append(_expr(items))
        elif isinstance(tok, Text):
            stack[-1].append(tok)
        elif _INT.match(tok):
            stack[-1].append(int(tok))
        else:
            stack[-1].append(Sym(tok))
    if len(stack) != 1:
        raise ParseError("unbalanced (")
    return stack[0]


def _expr(items: list) -> Atom:
    if len(items) == 4 and items[0] == Sym(WITHHELD) and isinstance(items[1], Sym) \
            and isinstance(items[2], Sym) and isinstance(items[3], int):
        return Withheld(items[1].name, items[2].name, items[3])
    return Expr(tuple(items))


def check_line(line: str) -> None:
    """SPEC-atoms 8.3: each line one balanced form; no ``;`` outside strings."""
    depth, in_str, forms = 0, False, 0
    for c in line:
        if in_str:
            in_str = c != '"'
            continue
        if c == '"':
            in_str = True
        elif c == ";":
            raise ParseError(f"';' outside a string: {line[:80]}")
        elif c == "(":
            if depth == 0:
                forms += 1
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                raise ParseError(f"unbalanced: {line[:80]}")
    if in_str or depth != 0 or forms != 1 or not (line.startswith("(") and line.endswith(")")):
        raise ParseError(f"not one balanced form: {line[:80]}")
