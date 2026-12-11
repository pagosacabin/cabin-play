#!/usr/bin/env python3
"""0392 PC-02 iteration 8 -- the server computes the END phase.

Stephen's decision (2026-12-11, 07:11 MST): the page posts the board as it stood
BEFORE end-of-turn and the bridge applies income, militia regrowth, town growth
and the barbarian march itself, on the full board, with the shared dice stream.
The page then adopts the reply's fog-filtered board.

What this proof claims, and checks against a live bridge:

  A. A pre-END turn is accepted and the stored game is the engine's own
     END replay (board AND side/ply/gold), not the poster's guess.
  B. A tampered END result is refused 422 and leaves the stored game
     byte-identical (the negative control for A).
  C. An END that moves a stack NEITHER seat has revealed is accepted; the stack
     really moves in the stored game, and the mover's returned view still hides
     it (fog honesty).
  D. A full game to a winner, played 10 times from the same opening, ends in
     the same position and the same winner every time. The defect being closed
     was a luck-dependent pass, so the repeat count is the criterion.

Usage: /usr/bin/python3 tests/proof_pc02_end.py   (0 = pass, rc 1 otherwise)
"""
import hashlib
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
PORT = 8798
BASE = "http://127.0.0.1:%d" % PORT
STATE = os.path.join(tempfile.mkdtemp(prefix="proof-pc02-end-"), "games.json")

sys.path.insert(0, BRIDGE)
import game_state as gs  # noqa: E402
import pocket_conquest as pc  # noqa: E402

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
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def start():
    env = dict(os.environ)
    env.update({"PC_BRIDGE_PORT": str(PORT), "PC_BRIDGE_STATE_FILE": STATE,
                "DEEPSEEK_API_KEY": "dummy", "PC_BRIDGE_RATE_PER_MIN": "6000",
                "PC_BRIDGE_RATE_BURST": "2000", "PC_BRIDGE_CREATE_PER_MIN": "600",
                "PC_BRIDGE_CREATE_BURST": "200", "PC_BRIDGE_GET_PER_MIN": "12000",
                "PC_BRIDGE_GET_BURST": "2000", "PC_BRIDGE_GAME_PER_MIN": "12000",
                "PC_BRIDGE_GAME_BURST": "2000"})
    log = open(os.path.join(os.path.dirname(STATE), "bridge.log"), "ab")
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE, env=env,
                            stdout=log, stderr=subprocess.STDOUT)


def wait_up():
    for _ in range(100):
        try:
            if req("GET", "/health")[0] == 200:
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def full_state(position, seat):
    """The page's POST shape carrying the FULL board (both fog sets).

    A real page posts its own fogged view; the full board is a superset of that
    claim and exercises the same replay path. The fog sets are carried so the
    game keeps its fog, which is what test C needs.
    """
    reply = gs.page_state_from_engine(position, seat=None)
    fog = position.get("fog") if isinstance(position.get("fog"), dict) else None
    return {"game": "pocket-conquest", "you": seat,
            "turn": int(position.get("turn") or 1),
            "gold": reply["gold"], "techs": reply["techs"],
            "fog": ({ps: list(fog.get(es, [])) for ps, es in gs.PAGE_OWNER_TO_ENGINE.items()}
                    if fog else None),
            "fogOn": bool(fog), "board": reply["tiles"], "legal": {}, "rules": ""}


def stored(gid):
    return json.load(open(STATE))["games"][gid]["position"]


def new_game(initial):
    code, created = req("POST", "/friends", {"game": "pocket-conquest",
                                             "state": full_state(initial, "nord")})
    assert code == 201, (code, created)
    gid, nord = created["id"], created["tokens"]["nord"]
    code, joined = req("POST", "/friends/%s/join" % gid, {"invite": created["invite"]})
    assert code == 200, (code, joined)
    return gid, {"nord": nord, "ember": joined["token"]}


def post_turn(gid, token, seat, position, orders, ply, board=None):
    """Post one turn the way the page does: orders applied, END not yet.

    The page's board is the position AFTER its own moves, with END listed as the
    last order; the END phase itself is the server's.
    """
    after = position
    for order in orders:
        after = pc.apply_move(after, order)
    state = full_state(after, seat)
    if board is not None:
        state = dict(state, board=board)
    body = {"game": "pocket-conquest", "token": token, "ply": ply,
            "state": state, "moves": orders + ["END"]}
    return req("POST", "/friends/%s/move" % gid, body), after


def check_a_and_b(proc):
    # ---- A. a pre-END turn is accepted; the stored game is the engine's END
    position = pc.initial_position("v1.1")
    gid, tokens = new_game(position)
    orders = turn_orders(position)
    (code, reply), after = post_turn(gid, tokens["nord"], "nord", position, orders, 2)
    check("A pre-END turn is accepted", code == 200, "status %s %s" % (code, reply))
    expect = pc.apply_move(after, "END")
    got = stored(gid)
    check("A the stored board is the engine's own END replay",
          gs.board_diff(got, expect) == [], gs.board_diff(got, expect))
    check("A the END phase really ran (income collected, side flipped)",
          got["side"] == expect["side"] and got["gold"] == expect["gold"]
          and got["turn"] == expect["turn"],
          "side %s gold %s turn %s" % (got["side"], got["gold"], got["turn"]))

    # ---- B. a tampered END result is refused and stored nothing
    before = json.dumps(stored(gid), sort_keys=True)
    position2 = got
    seat = "ember"
    orders2 = turn_orders(position2)
    after2 = position2
    for order in orders2:
        after2 = pc.apply_move(after2, order)
    honest = gs.page_state_from_engine(after2, seat="ember")
    tampered_board = {k: dict(v) for k, v in honest["tiles"].items()}
    victim = sorted(n for n, t in tampered_board.items()
                    if t.get("owner") == "ember" and not t.get("hidden"))[0]
    tampered_board[victim]["armies"] += 2
    (code, reply), _after = post_turn(gid, tokens["ember"], seat, position2, orders2, 3,
                                      board=tampered_board)
    check("B a client-computed END result is refused", code == 422,
          "status %s %s" % (code, reply))
    check("B the refused turn left the stored game byte-identical",
          json.dumps(stored(gid), sort_keys=True) == before)
    return gid, tokens, got


def check_c(position, prompt=True):
    """An END that moves a stack neither seat has revealed is accepted.

    The stack has to be in the game before the turn: the server is the board's
    owner, so it is placed on the creation payload, on a tile neither fog set
    contains. The poster then posts its board with that tile blanked and marked
    `unknown` -- exactly what a fogged page sends for a tile it cannot see.
    """
    seat = "nord" if position["side"] == "S" else "ember"
    orders = turn_orders(position)
    after = position
    for order in orders:
        after = pc.apply_move(after, order)

    # The stack goes on a tile that is unrevealed to both seats AND has no
    # adjacent target after this turn's moves: an unowned neighbour with no
    # stack means the march is a plain step, so "the tile emptied" is a clean
    # assertion rather than a combat outcome.
    spot = None
    fog = position.get("fog") or {}
    for name in pc.board_names(after["grid"]):
        tile = after["grid"][name]
        if tile["terrain"] in ("capital", "town") or tile["owner"] or tile.get("barbarians"):
            continue
        if not all(name not in set(fog.get(es, [])) for es in ("S", "R")):
            continue
        if all(after["grid"][o]["owner"] in (None,) and not after["grid"][o]["armies"]
               and not after["grid"][o].get("barbarians")
               and after["grid"][o]["terrain"] not in ("capital", "town")
               for o in pc.board_names(after["grid"])
               if o != name and distance(after["grid"], name, o) == 1):
            spot = name
            break
    assert spot, "no unrevealed untargeted plain tile on this board"
    position["grid"][spot]["barbarians"] = 2
    position["grid"][spot]["camp"] = True
    # Recompute the mover's post-orders board WITH the stack in place.
    after = position
    for order in orders:
        after = pc.apply_move(after, order)
    gid, tokens = new_game(position)
    stored0 = stored(gid)
    check("C the game was created with a stack neither seat can see",
          int(stored0["grid"][spot].get("barbarians") or 0) == 2, spot)
    board = {k: dict(v) for k, v in gs.page_state_from_engine(after, seat=seat)["tiles"].items()}
    board[spot].update({"owner": None, "armies": 0, "militia": 0, "barbarians": 0,
                        "camp": False, "hidden": True, "unknown": True})
    (code, reply), _after = post_turn(gid, tokens[seat], seat, position, orders, 2, board=board)
    check("C a pre-END board that cannot see the barbarian stack is accepted",
          code == 200, "status %s %s" % (code, reply))
    expect = pc.apply_move(after, "END")
    got = stored(gid)
    check("C the hidden stack moved in the stored game",
          int(expect["grid"][spot].get("barbarians") or 0) == 0, spot)
    check("C the stored game equals the engine's END replay",
          gs.board_diff(got, expect) == [], gs.board_diff(got, expect))
    dests = [n for n, t in expect["grid"].items() if t.get("barbarians") and n != spot]
    if dests and code == 200 and "state" in reply:
        dest = dests[0]
        view = reply["state"]["tiles"][dest]
        check("C the mover's view still hides the arriving stack (fog honesty)",
              view.get("hidden") is True,
              "dest %s owner %r barbarians %r" % (dest, view.get("owner"), view.get("barbarians")))
    else:
        check("C the mover's view of the stack's tile was returned", False, str(dests))


def distance(grid, a, b):
    return abs(ord(a[0]) - ord(b[0])) + abs(int(a[1:]) - int(b[1:]))


def choose_orders(position, limit=8):
    """One deterministic turn: keep the home capital growing, march on the enemy
    capital, and assault it once the force clearly outweighs its defenders.

    Deterministic by construction (no RNG, fixed sort keys), which is what makes
    the ten-run comparison in check D meaningful.
    """
    side = position["side"]
    goals = [n for n, t in position["grid"].items()
             if t["terrain"] == "capital" and t["owner"] not in (None, side)]
    goal = goals[0]
    orders = []
    built = False
    for _ in range(limit):
        legal = [m for m in pc.legal_moves(position) if m != "END"]
        if not legal:
            break
        home = [n for n, t in position["grid"].items()
                if t["terrain"] == "capital" and t["owner"] == side][0]
        builds = [m for m in legal if m.startswith("B ") and m.split()[1] == home]
        moves = [m for m in legal if m.startswith("M ")]
        target = position["grid"][goal]
        defenders = (target["armies"] + (target["town"]["militia"] if target["town"] else 0)
                     + int(target.get("barbarians", 0) or 0))
        assault = [m for m in moves if m.split()[2] == goal and int(m.split()[3]) > defenders + 1]
        if assault:
            pick = assault[0]
        elif builds and not built:
            pick = builds[0]
            built = True
        elif moves:
            moves.sort(key=lambda m: (-int(m.split()[3]), distance(position["grid"], m.split()[2], goal), m))
            pick = moves[0]
        else:
            pick = None
        if pick is None:
            break
        try:
            position = pc.apply_move(position, pick)
        except ValueError:
            break
        orders.append(pick)
    return orders, position


def check_d(proc):
    """A full game to a winner, ten times from the same opening."""
    results = []
    for run in range(10):
        position = pc.initial_position("v1.1")
        gid, tokens = new_game(position)
        ply = 1
        winner = None
        for _ in range(160):
            seat = "nord" if position["side"] == "S" else "ember"
            orders, after = choose_orders(position)
            (code, reply), after = post_turn(gid, tokens[seat], seat, position, orders, ply + 1)
            if code != 200:
                check("D run %d turn %d accepted" % (run + 1, ply), False,
                      "status %s %s" % (code, reply))
                return
            # `after` already carries the orders; the END phase is each side's
            # turn end, exactly what the bridge applied.
            position = pc.apply_move(after, "END") if pc.winner(after) is None else after
            ply += 1
            winner = pc.winner(position)
            if winner:
                break
        got = stored(gid)
        results.append((winner, ply, json.dumps(got["grid"], sort_keys=True)))
        if winner is None:
            check("D run %d reached a winner" % (run + 1), False, "ply %d" % ply)
    check("D every run reached a winner", all(r[0] for r in results),
          str([(r[0], r[1]) for r in results]))
    digests = {hashlib.sha256(r[2].encode()).hexdigest() for r in results}
    check("D all ten runs ended in the same position",
          len(digests) == 1, "%d distinct final boards" % len(digests))
    check("D all ten runs ended at the same ply and winner",
          len({(r[0], r[1]) for r in results}) == 1,
          str(sorted({(r[0], r[1]) for r in results})))


def turn_orders(position):
    moves = [m for m in pc.legal_moves(position) if m.startswith("M ")]
    return [moves[0]] if moves else []


def main():
    proc = start()
    try:
        if not wait_up():
            print("FAIL  bridge did not start")
            return 1
        _gid, _tokens, position = check_a_and_b(proc)
        check_c(pc.initial_position("v1.1"))
        check_d(proc)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n%d failure(s)" % len(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
