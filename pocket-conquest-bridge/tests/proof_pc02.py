#!/usr/bin/env python3
"""PC-02 proof -- one dice stream, and a server that checks the turn it is sent.

Three things are claimed, and each is checked here:

  1. GOLDEN VECTORS. The page's PRNG block (lifted out of index.html by
     tests/pc02_rng_check.mjs and run under node) and shared_rng.py produce the
     same fingerprint, the same seed and the same 32-bit draw sequence for every
     vector in tests/pc02_vectors.json. This is the criterion the task names as
     "both sides run it".
  2. ENGINE DETERMINISM. apply_move() with no explicit rng now seeds from the
     board + order through the shared stream, so the same board and the same
     order replay to the same result, twice.
  3. REPLAY VALIDATION at the HTTP surface. A friend turn posted with its
     `moves` list is replayed by the server and stored; a board the dice and
     rules cannot produce (a tampered tile, an illegal order, a board from
     another game) is refused 422 and the stored game is byte-identical after.

Usage: /usr/bin/python3 tests/proof_pc02.py   (0 = pass, rc 1 otherwise)
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.dirname(HERE)
PORT = 8799
BASE = "http://127.0.0.1:%d" % PORT
STATE = os.path.join(tempfile.mkdtemp(prefix="proof-pc02-"), "games.json")

sys.path.insert(0, BRIDGE)
import game_state as gs  # noqa: E402
import pocket_conquest as pc  # noqa: E402
import shared_rng as sr  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  [%s]" % detail) if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def req(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Seat-Token"] = token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def start():
    env = dict(os.environ)
    env.update({"PC_BRIDGE_PORT": str(PORT), "PC_BRIDGE_STATE_FILE": STATE,
                "DEEPSEEK_API_KEY": "dummy", "PC_BRIDGE_RATE_PER_MIN": "3000",
                "PC_BRIDGE_RATE_BURST": "500", "PC_BRIDGE_CREATE_PER_MIN": "600",
                "PC_BRIDGE_CREATE_BURST": "200", "PC_BRIDGE_GET_PER_MIN": "6000",
                "PC_BRIDGE_GET_BURST": "1000", "PC_BRIDGE_GAME_PER_MIN": "6000",
                "PC_BRIDGE_GAME_BURST": "1000"})
    log = open(os.path.join(os.path.dirname(STATE), "bridge.log"), "ab")
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE, env=env,
                            stdout=log, stderr=subprocess.STDOUT)


def wait_up():
    for _ in range(80):
        try:
            if req("GET", "/health")[0] == 200:
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def blank_state():
    """The page's statePayload shape for a fresh 7x7 board (as proof_friends builds it)."""
    tiles = {}
    for r in range(1, 8):
        for c in range(7):
            name = "ABCDEFG"[c] + str(r)
            tiles[name] = {"terrain": "plains", "name": "", "owner": None, "armies": 0,
                           "militia": 0, "immobile": 0, "spent": 0, "defenders": 0,
                           "ready": 0, "treasure": None, "camp": False, "barbarians": 0}
    tiles["B2"].update({"terrain": "capital", "name": "Nordhold", "owner": "nord", "armies": 3})
    tiles["F6"].update({"terrain": "capital", "name": "Emberhold", "owner": "ember", "armies": 4})
    tiles["D1"].update({"terrain": "town", "name": "Northford", "owner": "neutral", "armies": 1, "militia": 1})
    return {"game": "pocket-conquest", "you": "nord", "turn": 1,
            "gold": {"nord": 10, "ember": 10}, "techs": {"nord": [], "ember": []},
            "fog": None, "fogOn": False, "board": tiles, "legal": {}, "rules": ""}


def page_shape(position, seat):
    """The page's own POST shape (`state.board`, `state.you`) for `seat`.

    gs.page_state_from_engine returns the *reply* shape (`tiles`), which is what
    the GET hands a reader; the page posts `board`. Reshape rather than assume
    the two are interchangeable -- they are not, and the difference is exactly
    what made the first run of this proof post an empty board.
    """
    reply = gs.page_state_from_engine(position, seat=seat)
    return {"game": "pocket-conquest", "you": seat,
            # `turn` is the engine's integer counter (the page's own statePayload
            # posts it too); `reply["turn"]` is the page-side name the GET returns.
            "turn": int(position.get("turn") or 1), "ply": reply.get("ply"),
            "gold": reply.get("gold"), "techs": reply.get("techs"),
            "fog": reply.get("fog"), "fogOn": bool(reply.get("fog")),
            "board": reply["tiles"], "legal": {}, "rules": ""}


def main():
    # ---- 1. golden vectors -------------------------------------------------
    vectors = json.load(open(os.path.join(HERE, "pc02_vectors.json")))["cases"]
    bad = []
    for case in vectors:
        s = sr.seed_string(case["move"], case["round"], case["side"])
        seed = sr.dice_seed(case["move"], case["round"], case["side"])
        rng = sr.SharedRng(seed)
        draws = [rng.next_u32() for _ in range(12)]
        rng2 = sr.SharedRng(seed)
        d6 = [rng2.randint(1, 6) for _ in range(12)]
        if (s, seed, draws, d6) != (case["seed_string"], case["seed"], case["draws_u32"], case["d6"]):
            bad.append(case["move"] + "/" + case["side"] + "/" + str(case["round"]))
    check("python reproduces every golden vector", not bad, ",".join(bad))

    node = subprocess.run([os.environ.get("NODE_BIN", "node"), os.path.join(HERE, "pc02_rng_check.mjs")],
                          capture_output=True, text=True)
    print(node.stdout.strip())
    if node.stderr.strip():
        print(node.stderr.strip())
    check("the page's own PRNG block reproduces every golden vector", node.returncode == 0,
          "node rc=%d" % node.returncode)

    # ---- 2. the engine draws from the shared stream ------------------------
    pos = pc.initial_position()
    order = "M B2 C2 2"
    check("the engine's combat stream is the shared RNG",
          isinstance(sr.dice_rng(order, pos), sr.SharedRng))
    first = pc.apply_move(pos, order)
    second = pc.apply_move(pos, order)
    check("the same board + order replays to the same position", first == second)
    check("the order actually changed the board", first != pos)
    other = pc.apply_move(pos, "M B2 D2 2" if pc.is_legal(pos, "M B2 D2 2") else "M B2 C2 1")
    check("a different order rolls different dice", other != first)

    # ---- 3. replay validation over HTTP ------------------------------------
    proc = start()
    try:
        if not wait_up():
            print("FAIL  bridge did not start")
            return 1
        code, created = req("POST", "/friends", {"game": "pocket-conquest", "state": blank_state()})
        check("friend game created", code == 201, "status %s" % code)
        gid, nord_token, invite = created["id"], created["tokens"]["nord"], created["invite"]
        code, joined = req("POST", "/friends/%s/join" % gid, {"invite": invite})
        check("opponent joined", code == 200, "status %s" % code)
        ember_token = joined["token"]

        # Track the engine's own position locally: it is the same board the
        # server holds, so the replay we post is the page's real shape.
        engine = gs.engine_position_from_page(blank_state(), "S")
        orders = turn_orders(engine)
        replay = engine
        for order in orders:
            replay = pc.apply_move(replay, order)

        post = {"game": "pocket-conquest", "token": nord_token, "ply": 2,
                "state": page_shape(replay, "nord"), "moves": orders}
        code, body = req("POST", "/friends/%s/move" % gid, post)
        check("a turn whose board matches its replay is accepted", code == 200,
              "status %s %s" % (code, body))
        code, poll = req("GET", "/friends/%s" % gid, token=ember_token)
        check("the stored game advanced to ply 2", poll.get("ply") == 2, str(poll.get("ply")))

        # Forged board: Ember's real orders, one visible tile's armies bumped by 3.
        ember_orders = turn_orders(replay)
        replay2 = replay
        for order in ember_orders:
            replay2 = pc.apply_move(replay2, order)
        forged_state = page_shape(replay2, "ember")
        victim = sorted(name for name, t in forged_state["board"].items()
                        if t.get("owner") == "ember" and not t.get("hidden"))[0]
        forged_state["board"][victim]["armies"] += 3
        before = json.dumps(req("GET", "/friends/%s" % gid, token=nord_token)[1], sort_keys=True)
        code, body = req("POST", "/friends/%s/move" % gid,
                         {"game": "pocket-conquest", "token": ember_token, "ply": 3,
                          "state": forged_state, "moves": ember_orders})
        check("a forged board is refused", code == 422, "status %s %s" % (code, body))
        after = json.dumps(req("GET", "/friends/%s" % gid, token=nord_token)[1], sort_keys=True)
        check("a refused turn leaves the stored game unchanged", before == after)

        # Illegal order: the honest board, but an order the rules reject.
        code, body = req("POST", "/friends/%s/move" % gid,
                         {"game": "pocket-conquest", "token": ember_token, "ply": 3,
                          "state": page_shape(replay2, "ember"), "moves": ["M F6 A1 99"]})
        check("an illegal order is refused", code == 422, "status %s %s" % (code, body))
        after = json.dumps(req("GET", "/friends/%s" % gid, token=nord_token)[1], sort_keys=True)
        check("the stored game is still unchanged", before == after)

        # No moves list at all: the legacy path still works (declared, not silent).
        code, body = req("POST", "/friends/%s/move" % gid,
                         {"game": "pocket-conquest", "token": ember_token, "ply": 3,
                          "state": page_shape(replay2, "ember")})
        check("a turn with no moves list keeps the pre-PC-02 behaviour", code == 200,
              "status %s" % code)

        # ---- 4. an `unknown` tile is a blank, not a claim -------------------
        # The page blanks every tile it has no contents for when it builds the
        # online board, and marks them `unknown`. A blank must not be compared
        # as if the poster had asserted it (a hidden town's militia came back 0
        # against the replay's grown value and refused a legitimate turn), and
        # it must not widen what the poster may write: the replay's value stands.
        # Both halves are checked, with the tamper as the negative control.
        code, created2 = req("POST", "/friends", {"game": "pocket-conquest", "state": blank_state()})
        gid2, nord2, invite2 = created2["id"], created2["tokens"]["nord"], created2["invite"]
        code, joined2 = req("POST", "/friends/%s/join" % gid2, {"invite": invite2})
        ember2 = joined2["token"]
        engine2 = gs.engine_position_from_page(blank_state(), "S")
        orders2 = turn_orders(engine2)
        replay2nd = engine2
        for order in orders2:
            replay2nd = pc.apply_move(replay2nd, order)
        # A tile with contents the poster can blank: the opponent's capital, which
        # the east seat always holds armies on (a blank plains tile would make
        # the control vacuous -- 0 == 0 is not a tamper).
        hidden_name = sorted(n for n, t in page_shape(engine2, "nord")["board"].items()
                             if t.get("owner") == "ember")[0]

        def play(board, moves, ply=2):
            return req("POST", "/friends/%s/move" % gid2,
                       {"game": "pocket-conquest", "token": nord2, "ply": ply,
                        "state": {"board": board, "gold": page_shape(engine2, "nord")["gold"],
                                  "techs": page_shape(engine2, "nord")["techs"], "turn": 1},
                        "moves": moves})

        tampered = {k: dict(v) for k, v in page_shape(replay2nd, "nord")["board"].items()}
        tampered[hidden_name]["armies"] = 0
        tampered[hidden_name]["militia"] = 0
        code, body = play(tampered, orders2)
        check("a blank tile posted as a claim is refused (control)", code == 422,
              "status %s %s" % (code, body))
        tampered[hidden_name]["unknown"] = True
        code, body = play(tampered, orders2)
        check("the same tile marked `unknown` is accepted (a blank is not a claim)",
              code == 200, "status %s %s" % (code, body))
        # Read the bridge's stored position from its state file: a GET reply is
        # a fogged seat view, so it cannot evidence what the server kept.
        stored_tile = json.load(open(STATE))["games"][gid2]["position"]["grid"].get(hidden_name) or {}
        truth = replay2nd["grid"].get(hidden_name) or {}
        truth_militia = int((truth.get("town") or {}).get("militia") or 0)
        truth_armies = int(truth.get("armies") or 0)
        stored_militia = int((stored_tile.get("town") or {}).get("militia") or 0)
        check("an unknown tile keeps the replay's value, not the blank",
              stored_militia == truth_militia and int(stored_tile.get("armies") or 0) == truth_armies,
              "stored owner=%r armies=%r militia=%r vs replay armies=%d militia=%d"
              % (stored_tile.get("owner"), stored_tile.get("armies"), stored_militia,
                 truth_armies, truth_militia))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n%d failure(s)" % len(fails))
    return 0 if not fails else 1


def turn_orders(position):
    """One legal turn for the side to move: a march, then END (as the page sends)."""
    moves = [m for m in pc.legal_moves(position) if m.startswith("M ")]
    if not moves:
        return ["END"]
    return [moves[0], "END"]


if __name__ == "__main__":
    sys.exit(main())
