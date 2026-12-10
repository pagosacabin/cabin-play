"""Live-path proof for v1.1 fog + barbarians through the bridge HTTP service.

Starts a loopback model stub, starts the real bridge against it (the designed
test path in check_upstream_url), and drives the public HTTP surface:

  GET  /health              -> version 1.1
  POST /pocket-conquest-move-> a legal move, and the prompt the model saw
  POST /games   + GET /games/<id> -> the state carries fog and barbarians

Everything is local: 127.0.0.1 only, no external model call, no spend.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import pocket_conquest as pc  # noqa: E402

PROMPTS: list[str] = []
FAILS = 0


def check(name, cond, detail=""):
    global FAILS
    if not cond:
        FAILS += 1
    print(f"{'PASS' if cond else 'FAIL'}: {name}" + (f"  [{detail}]" if detail else ""))


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        return

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        doc = json.loads(raw.decode("utf-8"))
        prompt = doc["messages"][-1]["content"]
        PROMPTS.append(prompt)
        # Answer with the first listed legal move, so the bridge's own validator
        # accepts it and the proof exercises the real parse/validate path.
        move = "END"
        listing = prompt.split("Legal moves:", 1)[-1]
        for line in listing.splitlines():
            line = line.strip()
            if line[:1].isdigit() and ". " in line:
                move = line.split(". ", 1)[1].strip()
                break
        body = json.dumps(
            {"choices": [{"message": {"content": move}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def page_payload(pos):
    """The page's statePayload() shape for an engine position."""
    terrain = {"plain": "plains", "hill": "hills", "town": "town", "capital": "capital"}
    tiles = {}
    for name in pc.board_names(pos["grid"]):
        t = pos["grid"][name]
        owner = {"S": "nord", "R": "ember"}.get(t["owner"])
        armies = t["armies"]
        militia = t["town"]["militia"] if t["town"] else 0
        if t["terrain"] == "town" and owner is None and militia > 0 and t["barbarians"] == 0:
            owner = "neutral"
            armies = militia
        tiles[name] = {
            "terrain": terrain[t["terrain"]],
            "name": t["town"]["name"] if t["town"] else "",
            "owner": owner,
            "armies": armies,
            "militia": militia,
            "ready": max(0, armies - t.get("built_armies", 0)),
            "treasure": t["treasure"],
            "camp": bool(t.get("camp")),
            "barbarians": int(t.get("barbarians", 0)),
        }
    fog = {"nord": pos["fog"]["S"], "ember": pos["fog"]["R"]} if pos.get("fog") else None
    return {"game": "pocket-conquest", "version": "v1.1", "you": "nord",
            "turn": pos["turn"], "gold": {"nord": pos["gold"]["S"], "ember": pos["gold"]["R"]},
            "board": tiles, "fog": fog}


def get(url, origin="http://localhost:8765", headers=None):
    req = urllib.request.Request(url, method="GET")
    req.add_header("Origin", origin)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def post(url, doc, origin="http://localhost:8765"):
    raw = json.dumps(doc).encode()
    req = urllib.request.Request(url, data=raw, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def main():
    stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    stub_port = stub.server_address[1]
    threading.Thread(target=stub.serve_forever, daemon=True).start()

    env = dict(os.environ)
    env.update({
        "PC_BRIDGE_PORT": "8797",
        "PC_BRIDGE_URL": f"http://127.0.0.1:{stub_port}/v1/chat/completions",
        "DEEPSEEK_API_KEY": "stub-not-a-real-key",
        "PC_BRIDGE_ALLOWED_ORIGINS": "http://localhost:8765",
    })
    proc = subprocess.Popen([sys.executable, str(HERE / "server.py")], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    base = "http://127.0.0.1:8797"
    try:
        for _ in range(50):
            try:
                status, health = get(base + "/health")
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise SystemExit("bridge did not start: " + proc.stderr.read().decode()[:400])

        check("GET /health returns 200", status == 200, str(status))
        check("/health reports version 1.1", health.get("version") == "1.1", json.dumps(health))

        pos = pc.initial_position("v1.1")
        status, reply = post(base + "/pocket-conquest-move",
                             {"game": "pocket-conquest", "position": json.loads(json.dumps(pos))})
        check("POST /pocket-conquest-move returns 200", status == 200, f"{status} {reply}")
        check("the bridge answered with a move", isinstance(reply.get("move"), str), json.dumps(reply)[:200])
        check("the move is legal in the engine", pc.is_legal(pos, reply.get("move")), str(reply.get("move")))
        prompt = PROMPTS[-1] if PROMPTS else ""
        check("the model's prompt carries the FOG rule", "FOG:" in prompt)
        check("the model's prompt carries the BARBARIANS rule", "BARBARIANS:" in prompt)
        check("the model's board shows unrevealed tiles as ?", "?" in prompt)
        check("the model never sees a hidden town's name",
              all(town not in prompt for town in ("Southmere", "Millbrook", "Northford", "Crossroads")),
              "hidden town names absent")

        # Game API: create then read back the state, which must carry fog.
        status, created = post(base + "/games", {"game": "pocket-conquest", "state": page_payload(pos)})
        check("POST /games creates a game", status == 200 and created.get("id"), f"{status} {created}")
        if created.get("id"):
            # 0392 PC-01: a poll needs the seat token the create reply handed out.
            status, state = get(base + f"/games/{created['id']}",
                                headers={"X-Seat-Token": created.get("seatToken") or ""})
            check("GET /games/<id> returns 200", status == 200, str(status))
            check("the served state carries both reveal sets",
                  bool(state.get("state", {}).get("fog", {}).get("nord")), json.dumps(state)[:200])
            # 0392 PC-04: a seat's poll is its own fog view, so a camp on an
            # unrevealed tile must NOT be readable off the API. The board is
            # still there -- only the contents of hidden tiles are masked.
            tiles = (state.get("state") or {}).get("tiles") or {}
            hidden = [t for t in tiles.values() if t.get("hidden")]
            shown = [t for t in tiles.values() if not t.get("hidden")]
            check("a seat's poll masks the tiles it has not revealed",
                  bool(hidden) and all(t.get("barbarians") in (0, None) and t.get("owner") is None
                                       for t in hidden),
                  "%d hidden / %d shown" % (len(hidden), len(shown)))
            check("revealed tiles still carry their barbarian counts",
                  all("barbarians" in t for t in shown),
                  "fields present on the %d revealed tiles" % len(shown))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        stub.shutdown()

    print(f"bridge fog proof failures: {FAILS}")
    return 0 if FAILS == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
