#!/usr/bin/env python3
"""D4 comparison: run one arm over the registered questions (docs/d4-comparison.md). On vm2, as root.

    run.py --arm control|atoms --work DIR [--positions 10600,11600,12600] [--only Q1,Q2] [--bot-pid PID]

DIR (private, 700) holds questions-P.json (goldens.py) and, for the control, record-P.jsonl (the export cut at P).
For the atoms arm the as-of trees are at /opt/proto-hive-runtime/.d4/trees/P (text level none, the bot's own level).
Writes DIR/answers-ARM.jsonl, one line per answer: position, question, answer (or null), calls, tokens, seconds.

Both arms: ProtoMegaBot2's model through its own gateway (relay.py as uid 11004 in its container, the bot's
environment), the same instructions apart from the tool's description, at most 8 tool calls, one attempt, no retry.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
POSITIONS = (10600, 11600, 12600)
MAX_CALLS = 8
TOOL_LIMIT = 4.0                       # the bot's hive_atoms LIMIT; files_tool gets the same
CONTAINER, UID = "proto-hive", "11004"
RT, RT_IN = "/opt/proto-hive-runtime", "/hive"
D4_IN = f"{RT}/.d4"                    # relay.py, atoms_call.py, the trees: root-owned, readable by the bot
ATOMS_HOME = f"{RT_IN}/hive-atoms"
TOOL_FILE = "/opt/hive/hive-runtime/adapters/iter/tools/hive_atoms.py"

COMMON = """You answer one question about a hive's work record (the proto-hive), as of record position P = {P}
(recorded at {iso}, which is {micros} microseconds since the Unix epoch). "Up to P" includes P itself. You can't see
the record directly: look with the {tool_name} tool, at most {max_calls} calls, then give your final answer with the
answer tool, once, as JSON text in the form the question asks for. Write ids plainly (t-2026-12-01-x,
worker.protomegabot2, 2026-11-30-some-goal), without prefixes such as task:, actor: or goal:. Only an exactly right
answer counts.

The {tool_name} tool:
{tool}"""

TOOL_CONTROL = """files(what, args), over record.jsonl: the record's export, every event up to P, one JSON object
per line, in position order, compact (no spaces: "type":"task.escalated"), its keys in this order: position, type
(e.g. task.created, review.recorded, task.escalated), task, actor ({{"class", "id"}}), recorded_at (ISO 8601, UTC),
data (the event's fields, e.g. data.verdict, data.code), refs, then the rest, signature last. what: grep (args: a Python regular expression; the matching lines with their line numbers, each cut
at 600 characters), count (args: a regular expression; how many lines match), read (args: "START N": N lines from
line START, N at most 50). Each output is cut at 12000 characters; a call has {limit:g} seconds."""


def tool_atoms(desc: str) -> str:
    return (f"hive_atoms(what, args). {desc}\n"
            "Facts look like: (ev 12078 task.escalated), (ev-at 12078 <microseconds>), (ev-actor 12078 actor:supervisor), "
            "(ev-task 12078 task:t-...), (task.escalated.code 12078 other), (review.recorded.verdict 4008 passed), "
            "(task.status task:t-... done), (task.owner task:t-... actor:worker.x), (goal.status goal:... active). "
            "what=list shows the named queries. The tree is the record as of P.")


def atoms_description() -> str:
    src = Path(TOOL_FILE).read_text()
    ns: dict = {}
    exec(compile(src.split("WHATS =")[0], TOOL_FILE, "exec"), ns)      # only the imports and DESCRIPTION
    return ns["DESCRIPTION"]


def system_prompt(arm: str, P: int, iso: str) -> str:
    micros = int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1_000_000)
    tool = TOOL_CONTROL.format(limit=TOOL_LIMIT) if arm == "control" else tool_atoms(atoms_description())
    return COMMON.format(P=P, iso=iso, micros=micros, max_calls=MAX_CALLS, tool=tool,
                         tool_name="files" if arm == "control" else "hive_atoms")


def tools_for(arm: str, last: bool) -> list[dict]:
    """The arm's tool (what, args: as the bot's Iter tools take them) and the answer tool; only the answer tool once
    the calls are used up."""
    name = "files" if arm == "control" else "hive_atoms"
    whats = ["grep", "count", "read"] if arm == "control" else ["board", "list", "ask", "query"]
    look = {"type": "function", "function": {"name": name, "description": "See the system message.",
            "parameters": {"type": "object", "properties": {"what": {"type": "string", "enum": whats},
                                                            "args": {"type": "string"}}, "required": ["what"]}}}
    answer = {"type": "function", "function": {"name": "answer", "description": "Your final answer, once.",
              "parameters": {"type": "object", "properties": {"json": {"type": "string",
                             "description": "the answer as JSON text, in the form the question asks for"}},
                             "required": ["json"]}}}
    return [answer] if last else [look, answer]


def bot_env(pid: int) -> dict:
    env = dict(x.split("=", 1) for x in Path(f"/proc/{pid}/environ").read_bytes().decode().split("\0") if "=" in x)
    return {k: env[k] for k in ("LLM_MODEL", "BASE_URL", "AI_API_KEY") if k in env}


def call_model(messages: list[dict], tools: list[dict], benv: dict) -> dict:
    env = {**os.environ, **benv}                       # docker exec --env NAME takes the value from here, not argv
    cmd = ["docker", "exec", "-i", "-u", UID, *sum((["--env", k] for k in benv), []), CONTAINER,
           "python3", f"{RT_IN}/.d4/relay.py"]
    p = subprocess.run(cmd, input=json.dumps({"messages": messages, "tools": tools, "max_tokens": 4000}),
                       capture_output=True, text=True, env=env, timeout=700)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": f"relay: {(p.stderr or p.stdout)[-400:]}"}


def call_tool(arm: str, work: Path, P: int, what: str, args: str) -> str:
    if arm == "control":
        cmd = [sys.executable, str(HERE / "files_tool.py"), str(work / f"record-{P}.jsonl"), what, args]
    else:
        cmd = ["docker", "exec", "-u", UID, CONTAINER, "python3", f"{RT_IN}/.d4/atoms_call.py",
               f"{RT_IN}/.d4/hive_atoms.py", f"{RT_IN}/.d4/trees/{P}", ATOMS_HOME, what, args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=TOOL_LIMIT + (0 if arm == "control" else 6))
    except subprocess.TimeoutExpired:
        return f"FAILED: no answer within {TOOL_LIMIT:g} s; narrow the call"
    return (p.stdout or "").strip() or f"FAILED: {(p.stderr or '')[-500:]}"


def ask(arm: str, work: Path, P: int, iso: str, q: str, benv: dict) -> dict:
    messages = [{"role": "system", "content": system_prompt(arm, P, iso)}, {"role": "user", "content": q}]
    calls, tokens, t0, log, model = 0, 0, time.monotonic(), [], None

    def done(answer, error):
        return {"answer": answer, "error": error, "calls": calls, "tokens": tokens, "model": model,
                "seconds": round(time.monotonic() - t0, 1), "log": log}
    for _ in range(MAX_CALLS + 4):                     # a few spare turns for replies with no usable call
        r = call_model(messages, tools_for(arm, calls >= MAX_CALLS), benv)
        u = r.get("usage") or {}
        tokens += int(u.get("total_tokens") or 0)
        model = r.get("model") or model
        if "error" in r:
            return done(None, r["error"])
        msg = r["message"]
        tcs = msg.get("tool_calls") or []
        log.append({"content": (msg.get("content") or "")[:2000], "tool_calls": tcs})
        if not tcs:
            messages += [{"role": "assistant", "content": msg.get("content") or ""},
                         {"role": "user", "content": "Call a tool: look, or give your answer with the answer tool."}]
            continue
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tcs})
        for tc in tcs:
            fn = tc.get("function") or {}
            try:
                a = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                a = {}
            if fn.get("name") == "answer":
                text = a.get("json") if isinstance(a, dict) else None
                try:
                    return done(json.loads(text) if isinstance(text, str) else text, None)
                except ValueError:
                    return done(None, "answer is not JSON")
            if calls >= MAX_CALLS:
                out = "No tool calls left: give your answer with the answer tool."
            else:
                calls += 1
                out = call_tool(arm, work, P, str(a.get("what", "")), str(a.get("args", "")))
                left = MAX_CALLS - calls
                out += f"\n\n[{left} call{'s' if left != 1 else ''} left]" if left else "\n\n[no calls left: answer now]"
            log[-1].setdefault("outputs", []).append(out[:2000])
            messages.append({"role": "tool", "tool_call_id": tc.get("id"), "content": out})
    return done(None, "no answer")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--arm", choices=["control", "atoms"], required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--positions", default=",".join(map(str, POSITIONS)))
    ap.add_argument("--only")
    ap.add_argument("--bot-pid", type=int)
    ap.add_argument("--out")
    ap.add_argument("--smoke", action="store_true",
                    help="a harness check with a question outside the set (P's own position); writes smoke-ARM.jsonl")
    ap.add_argument("--print-prompt", action="store_true", help="print the system prompt at the first position; no run")
    a = ap.parse_args()
    work = Path(a.work)
    positions = [int(x) for x in a.positions.split(",")]
    if a.print_prompt:
        qs = json.loads((work / f"questions-{positions[0]}.json").read_text())
        s = system_prompt(a.arm, qs["position"], qs["time"])
        print(s)
        print("sha256 " + hashlib.sha256(s.encode()).hexdigest(), file=sys.stderr)
        return 0
    pid = a.bot_pid or int(subprocess.run(["pgrep", "-f", "protomega2/iter-port-omega/repos/iter.py"],
                                          capture_output=True, text=True).stdout.split()[0])
    benv = bot_env(pid)
    out = Path(a.out or work / (f"smoke-{a.arm}.jsonl" if a.smoke else f"answers-{a.arm}.jsonl"))
    only = set(a.only.split(",")) if a.only else None
    with out.open("a") as f:
        for P in positions:
            qs = json.loads((work / f"questions-{P}.json").read_text())
            if a.smoke:
                qs["questions"] = {"S0": "With one tool call, find the type of the event at position P. "
                                         "Answer {\"type\": the event type}."}
            for k, q in qs["questions"].items():
                if only and k not in only:
                    continue
                r = ask(a.arm, work, P, qs["time"], q, benv)
                row = {"arm": a.arm, "position": P, "question": k, **r}
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(f"{a.arm} P={P} {k}: calls={r['calls']} tokens={r['tokens']} {r['seconds']}s "
                      + ("ERROR " + r["error"] if r.get("error") else "answered"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
