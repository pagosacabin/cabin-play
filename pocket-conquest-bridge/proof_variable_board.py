#!/usr/bin/env python3
"""End-to-end proof for 0283: the bridge accepts a board that is not the default.

Drives the exact request shapes the page's Juno mode makes (index.html:
junoStart, junoSendAndPoll, the poll) against a base URL, with
  * capitals at A1 / F5 (NOT B5 / E1),
  * towns at C3 / E4     (NOT D1 / B3 / E5),
then re-runs 0279's fixed-board proof unchanged, so "the default board still
works exactly as before" is evidenced by the same script that proved it.

    python3 proof_variable_board.py https://home.tail2bff3f.ts.net/pocket-conquest

Every reply is replayed through the rules engine, so the answer is proved legal
by the engine rather than trusted from the service that produced it.
"""

import json
import subprocess
import sys

import game_state as gs
import pocket_conquest as pc
from proof_games import page_payload, show

ORIGIN = "https://nordtronics.io"
BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8767").rstrip("/")

# Deliberately not the default layout: capitals A1/F5, towns C3/E4.
RANDOM_CAPITAL_NORD = "A1"
RANDOM_CAPITAL_EMBER = "F5"
RANDOM_TOWNS = {"C3": ("Mossford", 2), "E4": ("Pinewatch", 1)}
DEFAULT_CAPITALS = ("B5", "E1")
DEFAULT_TOWNS = ("D1", "B3", "E5")


def call(method, path, body=None, origin=None, timeout=35):
    import urllib.error
    import urllib.request

    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, dict(res.headers), res.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


def create_game(payload, label=None, tries=8):
    """POST /games, waiting out the creation bucket (429) instead of failing."""
    import time

    status, body = None, ""
    for attempt in range(tries):
        status, headers, body = call("POST", "/games",
                                     {"game": "pocket-conquest", "state": payload})
        if status != 429:
            if label:
                show(label, status, headers, body)
            return status, body
        time.sleep(4)
    return status, body


def randomised_board(ember_capital_owner="ember"):
    """The page's statePayload shape, with a board that is not the default one."""
    board = {}
    for name in pc.TILE_NAMES:
        board[name] = {"terrain": "plains", "name": "", "owner": "neutral",
                       "armies": 0, "ready": 0}
    board["D2"] = {"terrain": "hills", "name": "", "owner": "neutral",
                   "armies": 0, "ready": 0}
    board[RANDOM_CAPITAL_NORD] = {"terrain": "capital", "name": "Ashhold",
                                  "owner": "nord", "armies": 3, "ready": 3}
    board[RANDOM_CAPITAL_EMBER] = {"terrain": "capital", "name": "Emberkeep",
                                   "owner": ember_capital_owner, "armies": 3, "ready": 3}
    for name, (town_name, militia) in RANDOM_TOWNS.items():
        board[name] = {"terrain": "town", "name": town_name, "owner": "neutral",
                       "armies": militia, "ready": militia}
    return {
        "game": "pocket-conquest",
        "you": "nord",
        "turn": 1,
        "gold": {"nord": 10, "ember": 10},
        "board": board,
        "legal": {"note": "not used by the bridge"},
        "rules": "condensed rules text, ignored by the bridge",
    }


def engine_position(payload, side="S"):
    """Convert a page payload exactly as the bridge does, for engine replay."""
    return gs.engine_position_from_page(payload, side,
                                        gs.capital_mapping_from_page(payload))


def main():
    failures = []
    payload = randomised_board()
    print("== board under test: capitals %s(S)/%s(R), towns %s"
          % (RANDOM_CAPITAL_NORD, RANDOM_CAPITAL_EMBER,
             ", ".join("%s=%s" % (n, t[0]) for n, t in RANDOM_TOWNS.items())))
    print("   default capitals %s are: %s"
          % (DEFAULT_CAPITALS, [payload["board"][n]["terrain"] for n in DEFAULT_CAPITALS]))
    print("   default towns %s are:    %s"
          % (DEFAULT_TOWNS, [payload["board"][n]["terrain"] for n in DEFAULT_TOWNS]))

    # 1. Create a game on the randomised board (page: junoStart -> POST /games).
    status, body = create_game(payload, "POST /games (randomised board, as junoStart does)")
    try:
        created = json.loads(body)
    except Exception:
        created = None
    if status != 200 or not created or not created.get("id"):
        print("FAIL: create did not return a game id (%s %s)" % (status, body[:200]))
        return 1
    gid = created["id"]
    tiles = (created.get("state") or {}).get("tiles") or {}
    if tiles.get(RANDOM_CAPITAL_NORD, {}).get("owner") != "nord":
        failures.append("randomised nord capital was not placed at %s" % RANDOM_CAPITAL_NORD)
    if tiles.get(RANDOM_CAPITAL_EMBER, {}).get("owner") != "ember":
        failures.append("randomised ember capital was not placed at %s" % RANDOM_CAPITAL_EMBER)
    for name, (town_name, militia) in RANDOM_TOWNS.items():
        tile = tiles.get(name) or {}
        if tile.get("owner") != "neutral" or tile.get("armies") != militia:
            failures.append("randomised town %s came back as %r" % (name, tile.get("owner")))
        if tile.get("name") != town_name:
            failures.append("randomised town %s lost its name (%r)" % (name, tile.get("name")))
    if (created.get("state") or {}).get("winner"):
        failures.append("a fresh randomised game already reports a winner")

    # 2. The player's own turn, played by the page locally (one legal nord move).
    nord = engine_position(payload)
    legal = pc.legal_moves(nord)
    print("   engine: %d legal nord moves on the randomised board, e.g. %r"
          % (len(legal), legal[0] if legal else None))
    if not legal:
        failures.append("the randomised board left nord with no legal move")
        print("\nFAILURES: %d" % len(failures))
        return 1
    player_move = legal[0]
    nord = pc.apply_move(nord, player_move)
    nord = pc.apply_move(nord, "END")
    assert nord["side"] == "R", nord["side"]
    ember_state = page_payload(nord, "ember")

    status, headers, body = call("POST", "/games/%s/move" % gid,
                                 {"game": "pocket-conquest", "state": ember_state},
                                 origin=ORIGIN, timeout=40)
    moved = show("POST /games/{id}/move (player's turn + Juno's reply)", status, headers, body)
    if status != 200 or not moved:
        failures.append("move failed on the randomised board (%s %s)" % (status, body[:200]))
        juno_move = None
    else:
        juno_move = moved.get("move")
        if not juno_move or not pc.is_legal(nord, juno_move):
            failures.append("Juno's move %r is not legal in the randomised position"
                            % (juno_move,))
        else:
            after = pc.apply_move(pc.apply_move(nord, juno_move), "END")
            print("   engine replay: %r -> turn=%s ply=%s"
                  % (juno_move, after["side"], after["turn"]))

    # 3. The 4 s poll.
    status, headers, body = call("GET", "/games/%s" % gid, origin=ORIGIN)
    polled = show("GET /games/{id} (the 4 s poll)", status, headers, body)
    if status != 200 or not polled:
        failures.append("poll failed (%s)" % status)
    else:
        state = polled.get("state") or {}
        if state.get("turn") != "nord":
            failures.append("poll did not report nord's turn (got %r)" % state.get("turn"))
        if len(state.get("tiles") or {}) != 30:
            failures.append("polled state has %d tiles" % len(state.get("tiles") or {}))
        ptiles = state.get("tiles") or {}
        if ptiles.get(RANDOM_CAPITAL_NORD, {}).get("owner") != "nord":
            failures.append("poll lost the randomised nord capital")
        if juno_move:
            replay = page_payload(pc.apply_move(pc.apply_move(nord, juno_move), "END"), "nord")
            same = all(ptiles[n].get("owner") == replay["board"][n]["owner"]
                       and ptiles[n].get("armies") == replay["board"][n]["armies"]
                       for n in pc.TILE_NAMES)
            print("   polled board equals the engine replay: %s" % same)
            if not same:
                failures.append("polled state diverges from the engine replay")

    # 4. A captured randomised capital is still detected, through the stored map.
    #    Played on the live service: the page's own board says nord now holds
    #    ember's capital at F5, so the ORIGINAL side can only come from the map
    #    recorded at creation.
    cap_payload = randomised_board()
    # Ember needs a unit that is not the doomed capital, so the control run below
    # has a legal move to make with the capital still ember's.
    cap_payload["board"]["D4"] = {"terrain": "plains", "name": "", "owner": "ember",
                                  "armies": 3, "ready": 3}
    pos = engine_position(cap_payload)
    cap_legal = pc.legal_moves(pos)
    assert cap_legal, "the capture-check board must give nord a legal move"
    pos = pc.apply_move(pos, cap_legal[0])
    pos = pc.apply_move(pos, "END")
    stale = page_payload(pos, "ember")

    # The per-game map recorded at creation is the only thing that can say F5 is
    # ember's ORIGINAL capital once nord holds it.
    creation_map = gs.capital_mapping_from_page(cap_payload)
    captured = {k: (dict(v) if isinstance(v, dict) else v) for k, v in stale.items()}
    captured["board"] = {n: dict(t) for n, t in stale["board"].items()}
    captured["board"][RANDOM_CAPITAL_EMBER].update({"owner": "nord", "armies": 5, "ready": 5})
    engine_side = gs.engine_position_from_page(captured, "R", creation_map)
    print("== engine-direct capture check: capital field at %s = %r, owner = %r, winner = %r"
          % (RANDOM_CAPITAL_EMBER, engine_side["grid"][RANDOM_CAPITAL_EMBER]["capital"],
             engine_side["grid"][RANDOM_CAPITAL_EMBER]["owner"], pc.winner(engine_side)))
    print("   page_state_from_engine winner: %r"
          % (gs.page_state_from_engine(engine_side)["winner"],))
    if engine_side["grid"][RANDOM_CAPITAL_EMBER]["capital"] != "R":
        failures.append("the per-game map did not keep the capital's original side")
    if pc.winner(engine_side) != "S":
        failures.append("the engine did not detect the captured randomised capital")
    if gs.page_state_from_engine(engine_side)["winner"] != "nord":
        failures.append("the page conversion did not report nord as the winner")

    # Live pair on two fresh games of the same board: identical payloads except
    # F5's owner. `pc.legal_moves` returns [] exactly when winner() is set, so a
    # won position must be refused ("no legal moves") while the same position
    # with the capital still ember's must be played normally. The refusal IS the
    # service's engine reporting the capture - and it can only see the capture
    # because the stored map kept F5 as ember's capital.
    def create_check_game(label):
        status, body = create_game(cap_payload, label)
        try:
            return status, json.loads(body)
        except Exception:
            return status, None

    status, doc = create_check_game("POST /games (control game, capital still ember's)")
    if status != 200 or not doc:
        failures.append("could not create the control game (%s)" % status)
    else:
        status, headers, body = call("POST", "/games/%s/move" % doc["id"],
                                     {"game": "pocket-conquest", "state": stale},
                                     origin=ORIGIN, timeout=40)
        played = show("POST /games/{id}/move (control: capital still ember's)", status, headers, body)
        if status != 200 or not played or not played.get("move"):
            failures.append("the control move failed (%s %s)" % (status, body[:200]))
        else:
            print("   control winner: %r (expected None)" % (
                (played.get("state") or {}).get("winner"),))

    status, doc = create_check_game("POST /games (capture game, same board)")
    if status != 200 or not doc:
        failures.append("could not create the capture game (%s)" % status)
    else:
        status, headers, body = call("POST", "/games/%s/move" % doc["id"],
                                     {"game": "pocket-conquest", "state": captured},
                                     origin=ORIGIN, timeout=40)
        show("POST /games/{id}/move (nord holds ember's capital)", status, headers, body)
        print("   status %s (expected 400: a won position has no legal move, so the"
              " bridge must refuse rather than reply)" % status)
        if status != 400 or "no legal moves" not in body:
            failures.append("a won position was not refused as won (status %s)" % status)

    # 5. The endpoints that must not change.
    status, headers, body = call("GET", "/health")
    print("== GET /health -> %s %s" % (status, body.strip()[:80]))
    if status != 200:
        failures.append("health failed")
    status, headers, body = call("POST", "/pocket-conquest-move", {
        "position": {"side": "R", "gold": {"S": 10, "R": 10}, "turn": 1,
                     "grid": pc.initial_position()["grid"]},
        "moves": [],
    }, timeout=40)
    print("== POST /pocket-conquest-move (0275's endpoint, unchanged) -> %s %s"
          % (status, body.strip()[:120]))
    if status != 200:
        failures.append("legacy move endpoint failed")

    # 6. The default board, proved by 0279's own script, unchanged.
    # Let the creation bucket refill: proof_games.py opens with a create and then
    # asserts the burst behaviour, and this run has just spent several tokens.
    import time
    time.sleep(20)
    print("\n== re-running 0279's fixed-board proof (proof_games.py) unchanged")
    proc = subprocess.run([sys.executable, "proof_games.py", BASE],
                          capture_output=True, text=True)
    tail = (proc.stdout or "").strip().splitlines()
    for line in tail:
        print("   " + line)
    if proc.returncode != 0:
        failures.append("0279's fixed-board proof failed (rc=%d)" % proc.returncode)
    if "FAILURES: 0" not in (proc.stdout or ""):
        failures.append("0279's fixed-board proof did not report FAILURES: 0")

    print("\nFAILURES: %d" % len(failures))
    for item in failures:
        print(" - %s" % item)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
