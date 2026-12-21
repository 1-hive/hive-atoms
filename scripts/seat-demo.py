#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The read-only seat on a scratch record: plan section 5.2, form A (M1 clause 7).

    uv run python scripts/seat-demo.py [--fixture 1-hive/goal-happy-path] [--keep]

1. `hive scratch`: a throwaway Postgres in rootless Podman (tmpfs, --rm, its own port
   and password; it never touches another database). A gateway on it, on loopback.
2. Replay a hive-record fixture through that gateway's HTTP API; the scratch log must
   equal the fixture's log.jsonl byte for byte.
3. Register the projector, actor `atoms`, class instrument, with a fresh scratch key.
4. At every snapshot position P of the fixture: `hive-atoms build --live --at P` with
   that key; the state read back from the tree equals GET /v1/state?at=P and the
   fixture's state@P.json.
5. Run `board` from lib/hive.metta in PeTTa 1.0.4 and 1.1.0 containers with the tree
   mounted read-only, no network and no key; compare with `hive board --at P`.
6. The seat left no trace: no event and no refusal after the projector's registration.
7. Tear down, and check the scratch container is gone.
Exits 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ENGINES = ("petta-1.0.4", "petta-1.1.0")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def container_names() -> list[str]:
    return subprocess.run(["podman", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True,
                          check=True).stdout.split()


class Demo:
    def __init__(self, fixture: str, work: Path) -> None:
        self.fixture = fixture
        self.work = work
        self.failures: list[str] = []

    def check(self, ok: bool, what: str) -> None:
        print(("  ok    " if ok else "  FAIL  ") + what, flush=True)
        if not ok:
            self.failures.append(what)

    def run(self) -> int:
        from hiverecord import scratch
        print(f"seat demo: fixture {self.fixture}", flush=True)
        s = scratch.up()
        print(f"  scratch record: container {s.name} on 127.0.0.1:{s.port} (tmpfs)", flush=True)
        server = None
        try:
            server, url = self.serve_and_replay(s)
            self.seat(url)
        finally:
            if server is not None:
                server.should_exit = True
                time.sleep(0.5)
            scratch.down(s.name)
            self.check(s.name not in container_names(), f"torn down: container {s.name} is gone")
        print("seat demo: " + ("PASS" if not self.failures else f"FAIL ({len(self.failures)})"), flush=True)
        return 0 if not self.failures else 1

    # ------------------------------------------------------------------ record
    def serve_and_replay(self, s):
        import httpx
        import uvicorn
        from hiverecord.admin import init_hive
        from hiverecord.auth import sign_write
        from hiverecord.canonical import Ids, dumps, parse_time, utcnow
        from hiverecord.conformance import FixtureRepo, Runner, actor_key, read_jsonl
        from hiverecord.server import Gateway, GatewayConfig
        from hiverecord.store import Roles, bootstrap

        from hiveatoms.fixtures import fixture_path

        d = fixture_path(self.fixture)
        fx = FixtureRepo()
        steps = read_jsonl(d / "requests.jsonl")
        roles, db = Roles("seat"), "seat"
        pw = bootstrap(s.superuser_url, db, roles)
        urls = {k: s.url(getattr(roles, k), pw[getattr(roles, k)], db) for k in ("admin", "gateway")}
        ids = Ids(seed=0)
        now = [parse_time(steps[0]["at"])]
        init = steps[0]
        init_hive(urls["admin"], roles, hive=init["hive"], profile=init["profile"], mode=init["mode"],
                  policy_pin=init["policy"], registry_path=str(fx.registry_path), operator=init["operator"],
                  config=fx.config, clock=lambda: now[0], ids=ids)
        gw = Gateway(GatewayConfig(db_url=urls["gateway"], registry_path=str(fx.registry_path), source_commit="0" * 40,
                                   version="fixture", hivepin_config=fx.config, cache_dir=str(fx.root / "cache")),
                     clock=lambda: now[0], ids=ids)
        now[0] = parse_time(steps[1]["at"])
        gw.start()
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(gw.app(), host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.05)
        url = f"http://127.0.0.1:{port}"
        print(f"  gateway: {url} (loopback only)", flush=True)

        responses = [{"status": "accepted", "http": 201, "positions": [1]},
                     {"status": "accepted", "http": 201, "positions": [2]}]
        with httpx.Client(base_url=url, timeout=30) as http:
            for step in steps[2:]:
                now[0] = parse_time(step["at"])
                body = Runner.body_of(step)
                at = step.get("signed_at") or now[0].strftime("%Y-%m-%dT%H:%M:%SZ")
                headers = sign_write(actor_key(step.get("signer") or step["actor"]), step.get("sign_hive") or "fixture",
                                     at, body)
                if step.get("generation") == "stale":
                    headers["X-Hive-Generation"] = "stale"
                if step.get("via"):
                    headers["X-Hive-Via"] = step["via"]
                r = http.post("/v1/events", content=body, headers=headers)
                p = r.json()
                if r.status_code == 401:
                    responses.append({"status": "unauthenticated", "http": 401})
                elif p["status"] == "refused":
                    responses.append({"status": "refused", "http": r.status_code,
                                      "positions": [p["refusal"]["position"]], "code": p["code"]})
                else:
                    evs = p.get("events") or [p["event"]]
                    responses.append({"status": p["status"], "http": r.status_code,
                                      "positions": [e["position"] for e in evs]})
        self.check(responses == read_jsonl(d / "expected" / "responses.jsonl"),
                   f"replayed {len(steps)} steps through the scratch gateway; responses as the fixture expects")
        log = b"".join(dumps(e) + b"\n" for e in gw.engine.events)
        self.check(log == (d / "log.jsonl").read_bytes(), "the scratch log equals the fixture's log.jsonl")
        self.fixture_head = gw.engine.head

        # from here on, real time; register the projector with a fresh scratch key
        gw.clock = utcnow
        gw.engine.clock = gw.clock
        from hiverecord.client import Client
        from hiverecord.keys import SigningKey
        key = SigningKey.generate()
        self.key_file = self.work / "atoms.key"
        key.to_file(str(self.key_file))
        op = Client(url, "fixture", actor_key("op"))
        op.emit("actor.registered", data={"actor_id": "atoms", "class": "instrument", "role": "projector",
                                          "keys": [key.public],
                                          "declaration": {"harness": "hive-atoms", "model_route": "none",
                                                          "sandbox": "none"}})
        self.after_registration = op.health()["head"]
        self.check(self.after_registration == self.fixture_head + 1,
                   f"projector registered: actor atoms, class instrument, at {self.after_registration}")
        self.private_key = self.key_file.read_bytes()
        return server, url

    # ------------------------------------------------------------------ seat
    def seat(self, url: str) -> None:
        from hiverecord.client import Client
        from hiverecord.keys import SigningKey

        from hiveatoms.agree import normalized
        from hiveatoms.build import read_back
        from hiveatoms.fixtures import fixture_path, positions

        env = {**os.environ, "HIVE_URL": url, "HIVE_ID": "fixture", "HIVE_KEY_FILE": str(self.key_file)}
        reader = Client(url, "fixture", SigningKey.from_file(str(self.key_file)))
        cli = [sys.executable, "-m", "hiveatoms.cli"]
        shown = ""
        for pos in positions(self.fixture):
            tree = self.work / f"atoms@{pos}"
            subprocess.run([*cli, "build", "--live", "--at", str(pos), "--out", str(tree), "--text-level", "all"],
                           env=env, check=True, capture_output=True)
            api = reader.state(pos)
            expected = json.loads((fixture_path(self.fixture) / "expected" / f"state@{pos}.json").read_text())
            back = read_back(tree)
            self.check(back == normalized(api) and api == expected,
                       f"@{pos}: state read back = GET /v1/state?at={pos} = state@{pos}.json")
            files = sorted(str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file())
            leaked = any(self.private_key.strip() in p.read_bytes() for p in tree.rglob("*") if p.is_file())
            # A state build (no log) writes the state, the library, the manifest, and D3's derived and side layers.
            allowed = ("state/", "lib/", "derived/", "side/")
            required = {"lib/hive.metta", "manifest.json", "state/head.metta"}
            self.check(required <= set(files) and all(f == "manifest.json" or f.startswith(allowed) for f in files)
                       and not leaked,
                       f"@{pos}: the tree holds the state, library, derived and side layers and the manifest, and no key")
            want = subprocess.run([sys.executable, "-m", "hiverecord.cli", "board", "--at", str(pos)], env=env, check=True, capture_output=True,
                                  text=True).stdout
            for engine in ENGINES:
                got = subprocess.run([*cli, "board", "--tree", str(tree), "--engine", engine],
                                     env={k: v for k, v in env.items() if not k.startswith("HIVE_")},
                                     capture_output=True, text=True)
                same = got.returncode == 0 and got.stdout == want
                self.check(same, f"@{pos}: {engine} board (tree read-only, no network, no key) = hive board "
                                 f"--at {pos} ({len(want.splitlines())} lines)")
                if not same:
                    print(got.stdout + got.stderr, "--- hive board:\n" + want, flush=True)
                elif len(got.stdout) > len(shown):
                    shown = got.stdout
        events = list(reader.all_events(self.after_registration))
        self.check(events == [], "the seat left no trace: no event and no refusal after the projector's registration")
        print("\n  the fullest board the seat's PeTTa rendered:", flush=True)
        print("    " + shown.replace("\n", "\n    ").rstrip() + "\n", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fixture", default="1-hive/goal-happy-path")
    ap.add_argument("--keep", action="store_true", help="keep the work directory (trees, scratch key)")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="hive-atoms-seat-"))
    os.chmod(work, 0o700)
    try:
        code = Demo(args.fixture, work).run()
    finally:
        if not args.keep:
            subprocess.run(["rm", "-rf", str(work)], check=False)
        else:
            print(f"kept {work}")
    sys.exit(code)


if __name__ == "__main__":
    main()
