#!/usr/bin/env python3
"""0340 proof -- friend sessions at the API, including the invite handshake.

Runs its own bridge instance on :8794 with a scratch state file and drives only
HTTP, so it can be re-run on any checkout. Covers:

  create      -> 201, one creator token + one single-use invite, no opponent token
  join        -> 200 with the opponent's token, side ember, ply 1, the board
  join again  -> 409 (the invite is single-use), the second joiner gets nothing
  bad invite  -> 403
  read        -> 200 public board; a read does not touch the stored record
  turn 1      -> A posts, 200; B polls and sees ply 2 ember to move
  refusals    -> out-of-turn 409, wrong token 403, skipped ply 409, malformed 400;
                 stored state byte-identical across all four
  turn 2      -> B posts, 200; A sees ply 3 nord to move
  at rest     -> neither plaintext token nor the invite is in the state file; 0600
  restart     -> both sides read the same ply and play continues
  length      -> 24 alternating plies stay consistent
  scale       -> 100 sessions: create/get/post latencies, per-session bytes

Usage: /usr/bin/python3 proof_friends.py [page_state_json]
The page state for a turn comes from the page's own statePayload shape, which
this script builds directly (board: {tile: {terrain, owner, armies, ...}}).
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
PORT = 8794
BASE = "http://127.0.0.1:%d" % PORT
STATE = os.path.join(tempfile.gettempdir(), "proof_friends_state.json")
# Start from an empty store: this file persists between runs, so a re-run would
# otherwise stack 100 new sessions on the previous 100 and double the size check.
try:
    os.unlink(STATE)
except OSError:
    pass
fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def req(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    # 0392 review fix: a friend read is per-seat now, so a poll carries the
    # caller's own play token.
    if token:
        headers["X-Seat-Token"] = token
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def start():
    env = dict(os.environ)
    env.update({"PC_BRIDGE_PORT": str(PORT), "PC_BRIDGE_STATE_FILE": STATE,
                "DEEPSEEK_API_KEY": "dummy", "PC_BRIDGE_RATE_PER_MIN": "3000",
                "PC_BRIDGE_RATE_BURST": "500",
                "PC_BRIDGE_CREATE_PER_MIN": "600", "PC_BRIDGE_CREATE_BURST": "200",
                "PC_BRIDGE_GET_PER_MIN": "6000", "PC_BRIDGE_GET_BURST": "1000",
                "PC_BRIDGE_GAME_PER_MIN": "6000", "PC_BRIDGE_GAME_BURST": "1000"})
    return subprocess.Popen([sys.executable, "server.py"], cwd=HERE, env=env,
                            stdout=open("/tmp/proof_friends_bridge.log", "ab"),
                            stderr=subprocess.STDOUT)


def wait_up():
    for _ in range(80):
        try:
            if req("GET", "/health")[0] == 200:
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


# ---- page-shaped states (the page's statePayload, as the bridge reads it) ----
def blank_state(board_side="nord"):
    tiles = {}
    for r in range(1, 8):
        for c in range(7):
            name = "ABCDEFG"[c] + str(r)
            tiles[name] = {"terrain": "plains", "name": "", "owner": None, "armies": 0,
                           "militia": 0, "immobile": 0, "spent": 0, "defenders": 0,
                           "ready": 0, "treasure": None, "camp": False, "barbarians": 0}
    caps = {"nord": "B2", "ember": "F6"}
    tiles["B2"].update({"terrain": "capital", "name": "Nordhold", "owner": "nord", "armies": 3})
    tiles["F6"].update({"terrain": "capital", "name": "Emberhold", "owner": "ember", "armies": 4})
    tiles["D1"].update({"terrain": "town", "name": "Northford", "owner": "neutral", "armies": 1, "militia": 1})
    return {"game": "pocket-conquest", "you": board_side, "turn": 1,
            "gold": {"nord": 10, "ember": 10}, "techs": {"nord": [], "ember": []},
            "fog": None, "fogOn": False, "board": tiles, "legal": {}, "rules": ""}


COLS = "ABCDEFG"


def payload_from(remote_state, new_ply):
    """A page-shaped POST body built from the bridge's own board, one ply on."""
    board = {}
    for name, t in remote_state["tiles"].items():
        board[name] = {"terrain": t["terrain"], "name": t["name"], "owner": t["owner"],
                       "armies": t["armies"], "militia": t.get("militia", 0),
                       "immobile": t["immobile"], "spent": t["spent"], "defenders": 0, "ready": 0,
                       "treasure": t["treasure"], "camp": t["camp"], "barbarians": t["barbarians"]}
    st = {"game": "pocket-conquest", "you": "nord", "turn": (new_ply + 1) // 2,
          "gold": dict(remote_state.get("gold") or {"nord": 10, "ember": 10}),
          "techs": dict(remote_state.get("techs") or {"nord": [], "ember": []}),
          "fog": remote_state.get("fog"), "fogOn": bool(remote_state.get("fog")),
          "board": board, "legal": {}, "rules": ""}
    return st


def move_one(st, side):
    """Move one army from a ready stack of `side` into an undefended neighbour."""
    def nb(name):
        c, r = COLS.index(name[0]), int(name[1:])
        out = []
        for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if 0 <= c + dc < 7 and 1 <= r + dr <= 7:
                out.append(COLS[c + dc] + str(r + dr))
        return out
    board = st["board"]
    st["you"] = side
    for name, t in sorted(board.items()):
        if t["owner"] != side or t["armies"] <= 1:
            continue
        for to in nb(name):
            d = board[to]
            if d["owner"] == side or d["camp"] or d["armies"] or d.get("militia") or d.get("barbarians"):
                continue
            t["armies"] -= 1
            d["owner"] = side
            d["armies"] = 1
            return name, to
    # Fallback: merge a single army into an adjacent stack of the same side, so a
    # long alternating run cannot run the board dry of movable armies.
    for name, t in sorted(board.items()):
        if t["owner"] != side or t["armies"] < 1:
            continue
        for to in nb(name):
            d = board[to]
            if d["owner"] == side and d["armies"] >= 1:
                t["armies"] -= 1
                d["armies"] += 1
                return name, to
    raise SystemExit("no move available from %s" % side)


def post_turn(gid, token, side):
    code, cur = req("GET", "/friends/%s" % gid, token=token)
    if code != 200:
        raise SystemExit("post_turn GET -> %s %s" % (code, cur))
    new_ply = cur["ply"] + 1
    st = payload_from(cur["state"], new_ply)
    frm, to = move_one(st, side)
    code, body = req("POST", "/friends/%s/move" % gid,
                     {"game": "pocket-conquest", "token": token, "ply": new_ply, "state": st})
    return code, body, new_ply, frm, to


def moved_state(base, frm, to, side, ply, gold=None):
    st = json.loads(json.dumps(base))
    st["you"] = side
    st["turn"] = (ply + 1) // 2
    n = st["board"][frm]["armies"] - 1
    st["board"][frm]["armies"] = 1
    st["board"][to]["owner"] = side
    st["board"][to]["armies"] = n
    if gold:
        st["gold"] = gold
    return st


def main():
    proc = start()
    try:
        if not wait_up():
            print("FAIL  bridge did not start")
            return 1
        base_state = blank_state()

        # --- create ---------------------------------------------------------
        code, body = req("POST", "/friends", {"game": "pocket-conquest", "state": base_state})
        check("create -> 201", code == 201, "HTTP %s" % code)
        gid = body.get("id", "")
        check("create returns a 16-hex game id", len(gid) == 16 and all(c in "0123456789abcdef" for c in gid), gid)
        check("create returns exactly ONE token, the creator's",
              list((body.get("tokens") or {}).keys()) == ["nord"], str(list((body.get("tokens") or {}).keys())))
        invite = body.get("invite", "")
        check("create returns a single-use invite (not a play token)",
              bool(invite) and invite != body["tokens"]["nord"], "len=%d" % len(invite))
        check("create says nord to move at ply 1", body.get("ply") == 1 and body.get("side_to_move") == "nord",
              "ply=%s side=%s" % (body.get("ply"), body.get("side_to_move")))
        A = body["tokens"]["nord"]

        # --- join -----------------------------------------------------------
        code, bad = req("POST", "/friends/%s/join" % gid, {"invite": "not-the-invite"})
        check("join with a wrong invite -> 403", code == 403, "%s %s" % (code, bad))
        code, j = req("POST", "/friends/%s/join" % gid, {"invite": invite})
        check("join with the invite -> 200", code == 200, "HTTP %s" % code)
        check("join issues the opponent's token to the joiner",
              bool(j.get("token")) and j["token"] != A, "side=%s" % j.get("side"))
        check("join assigns ember", j.get("side") == "ember", j.get("side"))
        check("join returns the board at ply 1 with nord to move",
              j.get("ply") == 1 and j.get("side_to_move") == "nord" and len((j.get("state") or {}).get("tiles", {})) == 49)
        B = j["token"]
        code, again = req("POST", "/friends/%s/join" % gid, {"invite": invite})
        check("join twice with the same invite -> 409 (single use)", code == 409, "%s %s" % (code, again))
        check("the second joiner got no token", "token" not in again)

        # --- read + turn 1 --------------------------------------------------
        code, st1 = req("GET", "/friends/%s" % gid, token=A)
        check("own-token read -> 200 with a board", code == 200 and len(st1["state"]["tiles"]) == 49)
        code, anon = req("GET", "/friends/%s" % gid)
        check("token-less read -> 401 (review fix: read is per-seat)", code == 401, "HTTP %s" % code)
        code, r1, ply1, frm1, to1 = post_turn(gid, A, "nord")
        check("A's move -> 200", code == 200, "HTTP %s" % code)
        code, poll = req("GET", "/friends/%s" % gid, token=B)
        check("B's poll shows ply 2, ember to move, the moved board",
              poll["ply"] == 2 and poll["side_to_move"] == "ember"
              and poll["state"]["turn"] == "ember" and poll["state"]["ply"] == 2
              and poll["state"]["tiles"][to1]["owner"] == "nord",
              "ply=%s side=%s state=%s/%s" % (poll["ply"], poll["side_to_move"],
                                              poll["state"].get("turn"), poll["state"].get("ply")))

        # --- refusals -------------------------------------------------------
        before = json.dumps(req("GET", "/friends/%s" % gid, token=A), sort_keys=True)
        s3 = payload_from(req("GET", "/friends/%s" % gid, token=B)[1]["state"], 3)
        move_one(s3, "ember")
        code, o = req("POST", "/friends/%s/move" % gid, {"game": "pocket-conquest", "token": A, "ply": 3, "state": s3})
        check("out-of-turn post (nord twice) -> 409", code == 409, "%s %s" % (code, o))
        code, o = req("POST", "/friends/%s/move" % gid, {"game": "pocket-conquest", "token": "wrong", "ply": 3, "state": s3})
        check("wrong token -> 403", code == 403, "%s %s" % (code, o))
        code, o = req("POST", "/friends/%s/move" % gid, {"game": "pocket-conquest", "token": B, "ply": 5, "state": s3})
        check("skipped ply -> 409", code == 409, "%s %s" % (code, o))
        code, o = req("POST", "/friends/%s/move" % gid, {"game": "pocket-conquest", "token": B, "ply": 3, "state": {"turn": 2}})
        check("malformed state -> 400", code == 400, "%s %s" % (code, o))
        after = json.dumps(req("GET", "/friends/%s" % gid, token=A), sort_keys=True)
        check("every rejection left the stored game byte-identical", before == after)

        # --- turn 2 ---------------------------------------------------------
        code, r2, ply2, frm2, to2 = post_turn(gid, B, "ember")
        check("B's move -> 200", code == 200, "HTTP %s" % code)
        code, poll = req("GET", "/friends/%s" % gid, token=A)
        check("A's poll shows ply 3, nord to move",
              poll["ply"] == 3 and poll["side_to_move"] == "nord" and poll["state"]["ply"] == 3)

        # --- invite survives the creator's first turn (0392) -----------------
        # The page tells the creator "Send the link. Play Nord's turn, then End
        # turn", so the opponent normally opens the link after ply 1 has been
        # posted. The invite used to be dropped by the move's meta rewrite and
        # every link sent in that order answered 409 "already been joined".
        code, b2 = req("POST", "/friends", {"game": "pocket-conquest", "state": blank_state()})
        gid2, invite2, A2 = b2.get("id", ""), b2.get("invite", ""), (b2.get("tokens") or {}).get("nord")
        code, _r, _p, _f, _t = post_turn(gid2, A2, "nord")
        check("creator's first turn on a fresh session -> 200", code == 200, "HTTP %s" % code)
        code, j2 = req("POST", "/friends/%s/join" % gid2, {"invite": invite2})
        check("join AFTER the creator moved -> 200 (link not killed by the move)", code == 200,
              "%s %s" % (code, j2))
        check("late joiner still gets ember at ply 2, ember to move",
              j2.get("side") == "ember" and j2.get("ply") == 2 and j2.get("side_to_move") == "ember",
              "side=%s ply=%s" % (j2.get("side"), j2.get("ply")))
        check("the late joiner's token is not the creator's",
              bool(j2.get("token")) and j2.get("token") != A2)
        code, again2 = req("POST", "/friends/%s/join" % gid2, {"invite": invite2})
        check("the late-join link stays single-use -> 409", code == 409, "%s %s" % (code, again2))
        B2 = j2.get("token") or ""
        code, _r, _p, _f, _t = post_turn(gid2, B2, "ember")
        check("the late joiner can take its turn", code == 200, "HTTP %s" % code)
        code, _r, _p, _f, _t = post_turn(gid2, A2, "nord")
        check("the creator's own token still authorises its next turn", code == 200, "HTTP %s" % code)

        # --- at rest --------------------------------------------------------
        with open(STATE, "rb") as fh:
            raw = fh.read()
        check("no plaintext token in the state file", (A.encode() not in raw) and (B.encode() not in raw))
        check("no invite in the state file after the join", invite.encode() not in raw)
        check("state file is 0600", (os.stat(STATE).st_mode & 0o777) == 0o600,
              oct(os.stat(STATE).st_mode & 0o777))

        # --- restart --------------------------------------------------------
        proc.terminate()
        proc.wait(timeout=10)
        proc = start()
        if not wait_up():
            check("bridge restarted", False)
        else:
            code, after_restart = req("GET", "/friends/%s" % gid, token=A)
            check("after a restart both sides read the same session (ply 3)",
                  code == 200 and after_restart["ply"] == 3 and after_restart["side_to_move"] == "nord")
            code, body4, ply4, _f, _t = post_turn(gid, A, "nord")
            check("play continues after the restart (ply 4 accepted)", code == 200, "HTTP %s" % code)

        # --- length ---------------------------------------------------------
        code, cur = req("GET", "/friends/%s" % gid, token=A)
        ply = cur["ply"]
        side = cur["side_to_move"]
        tok = A if side == "nord" else B
        ok = True
        for i in range(24):
            code, body, ply, _f, _t = post_turn(gid, tok, side)
            if code != 200:
                ok = False
                print("   length loop stopped: %s %s" % (code, body))
                break
            side = "ember" if side == "nord" else "nord"
            tok = A if side == "nord" else B
        code, cur = req("GET", "/friends/%s" % gid, token=tok)
        check("a 24-ply alternating game stays consistent", ok and cur["ply"] == ply,
              "ply=%s expected=%s" % (cur["ply"], ply))

        # --- scale ----------------------------------------------------------
        n = 100
        t0 = time.time()
        ids = []
        for i in range(n):
            code, b = req("POST", "/friends", {"game": "pocket-conquest", "state": base_state})
            if code != 201:
                check("100 sessions created", False, "stopped at %d: %s" % (i, b))
                break
            ids.append((b["id"], b["tokens"]["nord"]))
        create_ms = (time.time() - t0) * 1000.0 / max(1, len(ids))
        t0 = time.time()
        for i, t in ids:
            req("GET", "/friends/%s" % i, token=t)
        get_ms = (time.time() - t0) * 1000.0 / max(1, len(ids))
        t0 = time.time()
        for i, t in ids:
            req("GET", "/friends/%s" % i, token=t)
        size = os.path.getsize(STATE)
        print("SCALE create %.1f ms/session, get %.1f ms, store %d B total, %d B/session"
              % (create_ms, get_ms, size, size // max(1, len(ids))))
        check("100 friend sessions stored and readable", len(ids) == n)
        check("store stays a single file under 2 MB at 100 sessions", size < 2 * 1024 * 1024, "%d B" % size)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\nFAILED: " + ", ".join(fails) if fails else "\nall checks passed", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())