# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from hiveatoms.atoms import (
    ParseError,
    Sym,
    Text,
    Withheld,
    check_line,
    fact,
    int_to_time,
    normalize,
    parse_all,
    quote,
    text,
    text_hash,
    time_to_int,
)


def test_quote_never_writes_an_escaped_double_quote():
    s = 'say "hi"\\ now\n\ttab\rcr\x00\x7f é 🐝'
    q = quote(s)
    assert '\\"' not in q and q.count('"') == 2
    assert parse_all(f"(x {q})") == [parse_all(f"(x {q})")[0]]
    (form,) = parse_all(f"(x {q})")
    assert form.items[1] == Text(normalize(s))
    assert normalize(s) == "say 'hi'\\ now\n\ttab\rcr�� é 🐝"


def test_time_round_trip_and_fallback():
    s = "2026-09-01T12:04:00.000123Z"
    n = time_to_int(s)
    assert n == 1788264240000123 and int_to_time(n) == s
    assert time_to_int("2026-09-01T12:04:00Z") is None          # no microseconds: kept as text
    assert time_to_int("not a time") is None


def test_text_levels():
    assert text("Title", "label", "labels") == Text("Title")
    assert text("Title", "label", "none") == Withheld("text", text_hash("Title"), 5)
    assert text("why", "prose", "labels") == Withheld("text", text_hash("why"), 3)
    assert text("telegram:1/2", "external", "none").scheme == "telegram"
    assert text("no scheme here", "external", "none").scheme == "text"
    assert text("why", "prose", "all") == Text("why")


def test_line_rules():
    check_line('(task.title task:t1 "a ; b (c")')
    for bad in ["(a b", "(a) (b)", "(a ; b)", '(a "b)', "a"]:
        with pytest.raises(ParseError):
            check_line(bad)


def test_fact_rejects_bad_predicates():
    with pytest.raises(ValueError):
        fact("Task.title", Sym("task:t1"), 1)
    assert fact("task.ext.spent.tokens", Sym("task:t1"), 5) == "(task.ext.spent.tokens task:t1 5)"


def test_engine_output_strings():
    # PeTTa 1.0.4 prints string contents raw; PeTTa 1.1.0 and CeTTa double the backslash.
    assert parse_all('("a \\ b")', file_strings=False, raw_strings=True)[0].items[0] == Text("a \\ b")
    assert parse_all('("a \\\\ b")', file_strings=False)[0].items[0] == Text("a \\ b")
    assert parse_all('("two\nlines")', file_strings=False)[0].items[0] == Text("two\nlines")
