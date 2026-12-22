#!/usr/bin/env python3
"""D4 arm (b): one hive_atoms call, through the bot's own tool file, as the bot (inside its container, as its user).

    atoms_call.py TOOL_FILE TREE HOME WHAT ARGS

TOOL_FILE is hive-runtime's adapters/iter/tools/hive_atoms.py (the copy the bot has); TREE the as-of tree at P;
HOME the bots' hive-atoms home (src/, bin/cetta). Only the tool's config is replaced, so the call, its 4 s limit and its
12000-character cut are the bot's.
"""
import importlib.util
import sys

tool_file, tree, home, what, args = sys.argv[1:6]
spec = importlib.util.spec_from_file_location("hive_atoms", tool_file)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m._config = lambda: {"tree": tree, "home": home}
print(m.run(what, args))
