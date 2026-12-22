#!/usr/bin/env python3
"""D4 arm (a): one `files` call over the record's export up to P (run in a subprocess with the same 4 s limit and
12000-character cut as the bot's hive_atoms tool).

    files_tool.py FILE WHAT ARGS      WHAT: grep REGEX | count REGEX | read "START N"
"""
import re
import sys

MAX_OUT, LINE = 12000, 600
path, what, args = sys.argv[1:4]
what = what.strip().lower()
lines = open(path, encoding="utf-8").read().splitlines()
if what in ("grep", "count"):
    try:
        rx = re.compile(args)
    except re.error as e:
        print(f"FAILED: bad regular expression: {e}")
        sys.exit(0)
    hits = [(i, l) for i, l in enumerate(lines, 1) if rx.search(l)]
    if what == "count":
        print(f"{len(hits)} matching lines")
        sys.exit(0)
    out = "\n".join(f"{i}: {l[:LINE]}" + (" [...]" if len(l) > LINE else "") for i, l in hits) or "(no matching lines)"
    out = f"{len(hits)} matching lines\n" + out
elif what == "read":
    try:
        start, n = (int(x) for x in args.split())
    except ValueError:
        print("FAILED: read needs 'START N'")
        sys.exit(0)
    n = max(1, min(n, 50))
    out = "\n".join(f"{i}: {l[:LINE]}" + (" [...]" if len(l) > LINE else "")
                    for i, l in enumerate(lines[start - 1:start - 1 + n], start)) or "(past the end)"
    out = f"{len(lines)} lines in all\n" + out
else:
    out = "FAILED: what must be one of grep, count, read"
if len(out) > MAX_OUT:
    out = out[:MAX_OUT] + f"\n[... cut at {MAX_OUT} characters; narrow the pattern]"
print(out)
