#!/usr/bin/env python3
"""End-to-end proof for the 0340 friend-session endpoints.

Runs the real bridge (no model key needed: the friend path never calls the
model) against a throwaway state file, then drives two clients through it:

    python3 proof_0340.py

Every check prints PASS/FAIL and the run exits non-zero if any check fails.
Checks the order a real pair of phones would take, plus the rejections and a
service restart in the middle of the game.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import pocket_conquest as pc
import game_state as gs

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PROOF_PORT", "8871"))
BASE = "http://127.0.0.1:%d" % PORT
ORIGIN = "https://nordtronics.io"

failures = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (("  -- " + detail) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def call(method, path, body=None, timeout=10):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("Origin", ORIGIN)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def page_payload(position, you):
    """The page's own statePayload(side) shape (same helper as proof_games.py)."""
    board = {}
    for name in pc.TILE_NAMES:
        tile = position["grid"][name]
        owner = {"S": "nord", "R": "ember"}.get(tile["owner"])
        armies = tile["armies"]
        immobile = armies if tile["moved"] else tile.get("built_armies", 0)
        if tile["terrain"] == "town" and tile["owner"] is None and tile["town"]:
            owner, armies, immobile = "neutral", tile["town"]["militia"], 0
        terrain = {"plain": "plains", "hill": "hills"}.get(tile["terrain"], tile["terrain"])
        board[name] = {"terrain": terrain, "name": (tile["town"]["name"] if tile["town"] else ""),
                       "owner": owner, "armies": armies, "ready": max(0, armies - immobile)}
    return {"game": "pocket-conquest", "you": you, "turn": position["turn"],
            "gold": {"nord": position["gold"]["S"], "ember": position["gold"]["R"]},
            "board": board}


def end_turn(position):
    """Advance the engine by one ply without moving an army (the END move)."""
    return pc.apply_move(position, "END")


class Bridge(object):
    def __init__(self, state_file):
        self.state_file = state_file
        self.proc = None

    def start(self):
        env = dict(os.environ)
        env.update({"PC_BRIDGE_PORT": str(PORT), "DEEPSEEK_API_KEY": "proof-no-model-call",
                    "PC_BRIDGE_STATE_FILE": self.state_file,
                    "PC_BRIDGE_URL": "http://127.0.0.1:9/v1/chat/completions",
                    "PC_BRIDGE_CREATE_PER_MIN": "600", "PC_BRIDGE_CREATE_BURST": "400",
                    "PC_BRIDGE_RATE_PER_MIN": "6000", "PC_BRIDGE_RATE_BURST": "4000"})
        self.log = open(self.state_file + ".log", "ab")
        self.proc = subprocess.Popen([sys.executable, os.path.join(HERE, "server.py")],
                                     cwd=HERE, env=env, stdout=self.log, stderr=self.log)
        for _ in range(100):
            try:
                status, _body = call("GET", "/health")
                if status == 200:
                    return
            except Exception:  # noqa: BLE001 - the server is still binding
                pass
            time.sleep(0.1)
        raise SystemExit("proof: the bridge did not come up")

    def stop(self):
        if self.proc is not None:
            self.proc.send_signal(signal.SIGTERM)
            self.proc.wait(timeout=10)
            self.proc = None
        self.log.close()


def main():
    workdir = tempfile.mkdtemp(prefix="proof-0340-")
    state_file = os.path.join(workdir, "games.json")
    bridge = Bridge(state_file)
    bridge.start()
    try:
        # -- create ---------------------------------------------------------
        start = pc.initial_position()
        status, body = call("POST", "/friends", {"state": page_payload(start, "nord")})
        doc = json.loads(body)
        check("POST /friends -> 201", status == 201, "%s %s" % (status, body[:200]))
        gid = doc.get("id")
        tokens = doc.get("tokens") or {}
        check("create returns a game id and two distinct side tokens",
              isinstance(gid, str) and len(tokens) == 2 and tokens.get("nord") != tokens.get("ember"))
        check("create says it is nord's move at ply 1",
              doc.get("ply") == 1 and doc.get("side_to_move") == "nord")

        # -- read ----------------------------------------------------------
        status, body = call("GET", "/friends/%s" % gid)
        got = json.loads(body)
        check("GET /friends/{id} -> 200 with a board and the turn",
              status == 200 and isinstance(got.get("state", {}).get("tiles"), dict) and
              got.get("ply") == 1 and got.get("side_to_move") == "nord")

        # -- A (nord) moves, B polls and sees it -----------------------------
        pos_a = end_turn(start)
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["nord"], "ply": 2, "state": page_payload(pos_a, "nord")})
        check("A's move -> 200", status == 200, "%s %s" % (status, body[:200]))
        status, body = call("GET", "/friends/%s" % gid)
        polled = json.loads(body)
        check("B's poll sees A's move (ply 2, ember to move, the delivered board)",
              status == 200 and polled.get("ply") == 2 and polled.get("side_to_move") == "ember" and
              isinstance(polled.get("state", {}).get("tiles"), dict) and
              len(polled["state"]["tiles"]) == len(page_payload(pos_a, "nord")["board"]))

        # -- rejections ------------------------------------------------------
        before = call("GET", "/friends/%s" % gid)[1]
        pos_b = end_turn(pos_a)
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["nord"], "ply": 3, "state": page_payload(pos_b, "nord")})
        check("out-of-turn post (nord twice) -> 409", status == 409, "%s %s" % (status, body[:200]))
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": "not-a-token", "ply": 3, "state": page_payload(pos_b, "ember")})
        check("wrong token -> 403", status == 403, "%s %s" % (status, body[:200]))
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["ember"], "ply": 9, "state": page_payload(pos_b, "ember")})
        check("skipped ply -> 409", status == 409, "%s %s" % (status, body[:200]))
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["ember"], "ply": 3, "state": {"nonsense": True}})
        check("malformed state -> 400", status == 400, "%s %s" % (status, body[:200]))
        after = call("GET", "/friends/%s" % gid)[1]
        check("every rejection left the stored state byte-identical", before == after)

        # -- B moves, A sees it ---------------------------------------------
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["ember"], "ply": 3, "state": page_payload(pos_b, "ember")})
        check("B's move -> 200", status == 200, "%s %s" % (status, body[:200]))
        status, body = call("GET", "/friends/%s" % gid)
        check("A's poll sees B's move (ply 3, nord to move)",
              status == 200 and json.loads(body).get("ply") == 3 and
              json.loads(body).get("side_to_move") == "nord")

        # -- tokens are hashed at rest --------------------------------------
        raw = open(state_file, "rb").read().decode("utf-8", "replace")
        check("neither plaintext token is in the state file",
              tokens["nord"] not in raw and tokens["ember"] not in raw)
        mode = oct(os.stat(state_file).st_mode & 0o777)
        check("state file is 0600", mode == "0o600", mode)

        # -- restart mid-game ------------------------------------------------
        bridge.stop()
        bridge = Bridge(state_file)
        bridge.start()
        status, body = call("GET", "/friends/%s" % gid)
        resumed = json.loads(body)
        check("after a restart both clients read the same session (ply 3)",
              status == 200 and resumed.get("ply") == 3)
        pos_c = end_turn(pos_b)
        status, body = call("POST", "/friends/%s/move" % gid,
                            {"token": tokens["nord"], "ply": 4, "state": page_payload(pos_c, "nord")})
        check("play continues after the restart (ply 4 accepted)", status == 200,
              "%s %s" % (status, body[:200]))

        # -- turn-taking to a finish ----------------------------------------
        position = pos_c
        ply = 4
        side = "ember"
        plies = 0
        while plies < 24:
            position = end_turn(position)
            ply += 1
            status, body = call("POST", "/friends/%s/move" % gid,
                                {"token": tokens[side], "ply": ply,
                                 "state": page_payload(position, side)})
            if status != 200:
                check("alternating turns stay accepted (ply %d)" % ply, False, str(status))
                break
            side = "nord" if side == "ember" else "ember"
            plies += 1
        status, body = call("GET", "/friends/%s" % gid)
        check("a 24-ply alternating game stays consistent (ply %d)" % ply,
              status == 200 and json.loads(body).get("ply") == ply)

        # -- scale: 100 sessions --------------------------------------------
        t0 = time.monotonic()
        ids = []
        for _ in range(100):
            status, body = call("POST", "/friends", {"state": page_payload(start, "nord")})
            if status == 201:
                ids.append(json.loads(body))
        create_ms = (time.monotonic() - t0) * 1000.0 / max(1, len(ids))
        t0 = time.monotonic()
        for d in ids:
            call("GET", "/friends/%s" % d["id"])
        get_ms = (time.monotonic() - t0) * 1000.0 / max(1, len(ids))
        t0 = time.monotonic()
        for d in ids:
            call("POST", "/friends/%s/move" % d["id"],
                 {"token": d["tokens"]["nord"], "ply": 2, "state": page_payload(pos_a, "nord")})
        post_ms = (time.monotonic() - t0) * 1000.0 / max(1, len(ids))
        size = os.path.getsize(state_file)
        check("100 friend sessions stored and readable", len(ids) == 100, str(len(ids)))
        print("SCALE create %.1f ms/session, get %.1f ms, post %.1f ms, "
              "store %d B total, %d B/session" % (create_ms, get_ms, post_ms, size, size // max(1, len(ids))))
        check("store stays a single file under 2 MB at 100 sessions", size < 2 * 1024 * 1024, str(size))
    finally:
        bridge.stop()
        shutil.rmtree(workdir, ignore_errors=True)

    print("\n%d check(s) failed" % len(failures) if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
