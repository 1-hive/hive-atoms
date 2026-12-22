#!/usr/bin/env python3
"""D4: one model call through ProtoMegaBot2's own gateway, as that bot (run inside its container as its user).

stdin: {"messages": [...], "tools": [...], "max_tokens": n}; stdout: {"message": {...}, "usage": {...}, "model": str,
"seconds": s}. The gateway takes only calls with tools, tool_choice required (as Iter calls it).
The gateway, the agent (LLM_MODEL) and the key (AI_API_KEY) are the bot's: run.py passes them from the bot's own
process environment through `docker exec --env`, so the key is never written to a file or printed. Stateless: no
`user` field, so the gateway starts a fresh session for each call and keeps nothing between questions.
"""
import json
import os
import sys
import time
import urllib.request

req = json.load(sys.stdin)
body = {"model": os.environ["LLM_MODEL"], "messages": req["messages"], "tools": req["tools"], "tool_choice": "required",
        "max_tokens": req.get("max_tokens", 4000), "enable_thinking": True}
r = urllib.request.Request(os.environ["BASE_URL"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                           headers={"Content-Type": "application/json", "X-APC-Tenant": "iter",
                                    "Authorization": "Bearer " + os.environ.get("AI_API_KEY", "dummy")})
t = time.monotonic()
try:
    with urllib.request.urlopen(r, timeout=int(req.get("timeout", 600))) as resp:
        out = json.load(resp)
    msg = out["choices"][0]["message"]
    json.dump({"message": {k: msg.get(k) for k in ("role", "content", "tool_calls")}, "usage": out.get("usage") or {}, "model": out.get("model"),
               "seconds": round(time.monotonic() - t, 2)}, sys.stdout)
except Exception as e:                                  # reported, scored as no answer by the caller
    body = e.read().decode(errors="replace")[:600] if hasattr(e, "read") else ""
    json.dump({"error": f"{type(e).__name__}: {e} {body}"[:900], "seconds": round(time.monotonic() - t, 2)}, sys.stdout)
