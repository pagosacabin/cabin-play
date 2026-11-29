#!/usr/bin/env python3
"""End-to-end proof for 0284 assault combat (margin-scaled losses, rounds, stop rule).

Two halves:

  * engine-direct, against the DEPLOYED copy (imported from the app dir), with a
    fixed roll sequence, so every round's totals and losses are quotable;
  * over the wire, against the live Tailscale URL, driving the exact requests the
    page makes (POST /games, POST /games/{id}/move, GET /games/{id}) plus
    /health and /pocket-conquest-move.

Each wire assault is replayed through the deployed engine, and the last one is
also replayed through the 0283 (pre-0284) engine from git: the same board and
the same move must resolve differently if the service really runs the new rule.

    python3 proof_assault.py https://home.tail2bff3f.ts.net/pocket-conquest
"""

import importlib.util
import json
import os
import random
import subprocess
import sys
import urllib.error
import urllib.request

APP = os.environ.get("PC_APP", "/home/astroboy/.local/share/pocket-conquest-bridge/app")
sys.path.insert(0, APP)

import pocket_conquest as pc  # noqa: E402

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8767").rstrip("/")
ORIGIN = "https://nordtronics.io"
FAILURES = []
WIRE = {}


def check(label, ok, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", label, (" -- " + detail) if detail else ""))
    if not ok:
        FAILURES.append(label)


class FixedRng(random.Random):
    def __init__(self, seq):
        super().__init__(0)
        self._it = iter(seq)

    def randint(self, a, b):
        return next(self._it)


def call(method, path, body=None, origin=None, timeout=60):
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


def page_payload(position, you):
    """Mirror index.html statePayload(side) exactly (the shape proof_games.py sends)."""
    board = {}
    for name in pc.TILE_NAMES:
        tile = position["grid"][name]
        owner = {"S": "nord", "R": "ember"}.get(tile["owner"])
        armies = tile["armies"]
        immobile = armies if tile["moved"] else tile.get("built_armies", 0)
        if tile["terrain"] == "town" and tile["owner"] is None and tile["town"]:
            owner, armies, immobile = "neutral", tile["town"]["militia"], 0
        terrain = {"plain": "plains", "hill": "hills"}.get(tile["terrain"], tile["terrain"])
        board[name] = {
            "terrain": terrain,
            "name": (tile["town"]["name"] if tile["town"] else ""),
            "owner": owner,
            "armies": armies,
            "ready": max(0, armies - immobile),
        }
    return {
        "game": "pocket-conquest",
        "you": you,
        "turn": position["turn"],
        "gold": {"nord": position["gold"]["S"], "ember": position["gold"]["R"]},
        "board": board,
    }


def simulate(atk, dfd, hill, rolls, sup=0):
    """The documented assault algorithm, driven by resolve_attack rounds.

    Returns (outcome, rounds, atk_left, sup_left, def_left); each round is
    (a_roll, d_roll, atk_total, def_total, margin, winner, loser_losses).
    """
    atk_left, sup_left, def_left = atk, sup, dfd
    rounds = []
    i = 0
    while True:
        r = pc.resolve_attack(atk_left, def_left, hill, rolls[i], rolls[i + 1],
                              support_armies=sup_left)
        i += 2
        rounds.append((rolls[i - 2], rolls[i - 1], r["attacker_total"], r["defender_total"],
                       r["margin"], r["winner"],
                       r["defender_losses"] or r["attacker_losses"]))
        if r["winner"] == "attacker":
            def_left = max(0, def_left - r["defender_losses"])
            if def_left == 0:
                return "captured", rounds, atk_left, sup_left, def_left
        else:
            main = min(atk_left, r["attacker_losses"])
            atk_left -= main
            sup_left = max(0, sup_left - (r["attacker_losses"] - main))
            if atk_left + sup_left == 0:
                return "destroyed", rounds, atk_left, sup_left, def_left
        if atk_left + sup_left <= def_left:
            return "fell back", rounds, atk_left, sup_left, def_left


def board_with(src, dst, src_armies, dst_armies, dst_owner, dst_terrain="plains", side="S"):
    """Initial position with one stack next to one defender."""
    pos = pc.initial_position()
    s = pos["grid"][src]
    s["owner"], s["armies"], s["moved"], s["built_armies"] = side, src_armies, False, 0
    d = pos["grid"][dst]
    d["terrain"] = {"plains": "plain", "hills": "hill"}.get(dst_terrain, dst_terrain)
    if d["terrain"] == "town" and dst_owner is None:
        # A neutral town's strength lives in its militia, not in standing armies.
        d["owner"], d["armies"], d["moved"], d["built_armies"] = None, 0, False, 0
        d["town"] = {"name": d["town"]["name"] if d["town"] else dst, "militia": dst_armies}
    else:
        if d["terrain"] in ("plain", "hill"):
            d["town"] = None
        d["owner"], d["armies"], d["moved"], d["built_armies"] = dst_owner, dst_armies, False, 0
    pos["side"] = side
    return pc.normalise_position(pos)


def engine_cases():
    print("== [1] margin-scaled losses: 1 + floor(margin/3), over every margin 1..12")
    table = []
    for margin in range(1, 13):
        r = pc.resolve_attack(10 + margin, 10, False, 1, 1)
        expect = 1 + margin // 3
        table.append("m%d->%d" % (margin, r["defender_losses"]))
        check("margin %d -> %d losses" % (margin, expect), r["defender_losses"] == expect)
    print("   " + " ".join(table))

    print("\n== [2] big stack wipes a small garrison in one round (no attacker losses)")
    out = pc.apply_move(board_with("B4", "B3", 12, 2, None, "town"),
                        "M B4 B3 12", rng=FixedRng([4, 1]))
    check("B3 captured", out["grid"]["B3"]["owner"] == "S")
    check("garrison wiped", out["grid"]["B3"]["town"]["militia"] == 0)
    check("attacker moved in with the whole stack (no losses)", out["grid"]["B3"]["armies"] == 12)
    check("source emptied", out["grid"]["B4"]["armies"] == 0)
    check("assault used the stack's action", out["grid"]["B4"]["moved"] is True)

    print("\n== [3] near-parity assault falls back per the stop rule")
    rolls = [2, 2, 1, 6]
    outcome, rounds, atk_left, _, def_left = simulate(3, 2, False, rolls)
    for i, r in enumerate(rounds, 1):
        print("   round %d: %d+%d=%d vs %d+%d=%d  margin %d -> %s loses %d"
              % (i, 3 if i == 1 else 1, r[0], r[2], 2 if i == 1 else 1, r[1], r[3],
                 r[4], "defender" if r[5] == "attacker" else "attacker", r[6]))
    out = pc.apply_move(board_with("B4", "B3", 3, 2, None, "town"),
                        "M B4 B3 3", rng=FixedRng(rolls))
    check("engine matches the simulated outcome (%s)" % outcome, outcome == "fell back")
    check("attacker stays on the starting tile", out["grid"]["B4"]["armies"] == atk_left == 1)
    check("defenders reduced by the rounds fought",
          out["grid"]["B3"]["town"]["militia"] == def_left == 1)
    check("tile not captured", out["grid"]["B3"]["owner"] is None)
    check("stack marked moved", out["grid"]["B4"]["moved"] is True)
    check("the same stack cannot assault again this turn",
          not any(m.startswith("M B4 B3") for m in pc.legal_moves(out)))

    print("\n== [4] pincer: support adds every round and stays put")
    pos = pc.initial_position()
    for name, armies in (("B4", 2), ("C3", 2)):
        t = pos["grid"][name]
        t["owner"], t["armies"], t["moved"], t["built_armies"] = "S", armies, False, 0
    out = pc.apply_move(pc.normalise_position(pos), "M B4 B3 2 + C3 2", rng=FixedRng([6, 1]))
    check("captured", out["grid"]["B3"]["owner"] == "S")
    check("main stack advanced", out["grid"]["B3"]["armies"] == 2)
    check("support stayed put", out["grid"]["C3"]["armies"] == 2)
    check("support marked moved", out["grid"]["C3"]["moved"] is True)

    print("\n== [5] a doomed assault is destroyed and still marked moved")
    out = pc.apply_move(board_with("B4", "B3", 1, 2, None, "town"),
                        "M B4 B3 1", rng=FixedRng([1, 6]))
    check("attacker destroyed", out["grid"]["B4"]["armies"] == 0)
    check("destroyed stack still marked moved", out["grid"]["B4"]["moved"] is True)
    check("garrison untouched", out["grid"]["B3"]["town"]["militia"] == 2)

    print("\n== [6] the spec's own examples, over all 36 roll pairs")
    for atk, dfd, want in ((50, 10, "one round"), (20, 10, "2-3 rounds"), (11, 10, "about 1 a round")):
        counts = []
        for a in range(1, 7):
            for d in range(1, 7):
                _, rounds, _, _, _ = simulate(atk, dfd, False, [a, d] * 40)
                counts.append(len(rounds))
        mean = sum(counts) / len(counts)
        print("   %d vs %d: rounds min %d max %d mean %.2f (%s)"
              % (atk, dfd, min(counts), max(counts), mean, want))
        if atk == 50:
            check("50 vs 10 wipes the stack in one round on every roll", max(counts) == 1)
        elif atk == 20:
            check("20 vs 10 takes about 2-3 rounds (mean %.2f)" % mean, 2.0 <= mean <= 3.5)
        else:
            check("11 vs 10 grinds at several rounds, not a wipe (mean %.2f)" % mean,
                  2.0 <= mean <= 4.5)


def assault_board(stack, defenders):
    """Ember's stack on C3 next to nord's garrison on C2, everything else spent."""
    pos = pc.initial_position()
    pos["turn"] = 2
    for name in pc.TILE_NAMES:
        t = pos["grid"][name]
        if t["owner"] == "R":
            t["moved"] = True
    pos["grid"]["C3"].update({"owner": "R", "armies": stack, "moved": False, "built_armies": 0})
    pos["grid"]["C2"].update({"owner": "S", "armies": defenders, "moved": False, "built_armies": 0})
    # A neutral B3 with militia 0 is a free move, not a rival assault target.
    pos["grid"]["B3"]["town"] = {"name": pos["grid"]["B3"]["town"]["name"], "militia": 0}
    pos["gold"]["R"] = 0
    return pc.normalise_position(pos)


def wire_assault(position, attempts=5):
    """Create a game, let the bridge move for ember; retry until it assaults C3->C2.

    The model chooses freely among the legal moves, so a tick that builds or walks
    is not an engine failure -- take the first assault it plays.
    """
    for attempt in range(1, attempts + 1):
        status, _, body = call("POST", "/games", {"game": "pocket-conquest", "mode": "juno",
                                                  "state": page_payload(position, "nord")})
        if status != 200:
            print("   attempt %d: create failed (%s) %s" % (attempt, status, body[:160]))
            continue
        gid = json.loads(body)["id"]
        status, _, body = call("POST", "/games/%s/move" % gid,
                               {"game": "pocket-conquest", "mode": "juno",
                                "state": page_payload(position, "ember")})
        if status != 200:
            print("   attempt %d: move failed (%s) %s" % (attempt, status, body[:160]))
            continue
        doc = json.loads(body)
        move, tiles = doc["move"], doc["state"]["tiles"]
        print("   attempt %d: game %s -> %s | C2 %s/%s armies, C3 %s armies"
              % (attempt, gid, move, tiles["C2"]["owner"], tiles["C2"]["armies"],
                 tiles["C3"]["armies"]))
        if move.split()[1:3] == ["C3", "C2"]:
            return move, tiles, gid
    return None, None, None


def replay(position, move, defenders, committed):
    """Replay the service's own rounds: the engine seeds from the pre-move board."""
    import game_state as gs
    engine_pos = gs.engine_position_from_page(page_payload(position, "ember"), "R")
    seed_pos = pc.normalise_position(engine_pos)
    d = pc._deterministic_rng({"p": seed_pos, "m": move})
    seq = [d.randint(1, 6) for _ in range(240)]
    return simulate(committed, defenders, False, seq)


def wire_cases():
    print("\n== [W0] GET /health over the Tailscale URL")
    status, _, body = call("GET", "/health")
    print("   %s %s" % (status, body.strip()))
    check("/health returns ok", status == 200 and json.loads(body).get("ok") is True)

    print("\n== [W1] near-parity assault served by the deployed bridge (rounds + stop rule)")
    pos = assault_board(10, 3)
    move, tiles, gid = wire_assault(pos)
    if move is None:
        check("Juno answered with an assault", False, "no assault in 5 attempts")
        return
    count = int(move.split()[3])
    outcome, rounds, atk_left, _, def_left = replay(pos, move, 3, count)
    for i, r in enumerate(rounds, 1):
        committed = count if i == 1 else atk_left
        print("   round %d: %s+%d=%d vs 3+%d=%d  margin %d -> %s loses %d"
              % (i, committed, r[0], r[2], r[1], r[3], r[4],
                 "defender" if r[5] == "attacker" else "attacker", r[6]))
    check("wire outcome is captured in %d round(s)" % len(rounds), outcome == "captured")
    check("C2 is ember's", tiles["C2"]["owner"] == "ember")
    check("defenders wiped; the state matches the replayed rounds",
          tiles["C2"]["armies"] == atk_left, "wire %s, simulated %s" % (tiles["C2"]["armies"], atk_left))
    losses = [r[6] for r in rounds if r[5] == "defender"]
    check("each attacker loss is 1 + floor(margin/3): margins %s -> losses %s"
          % ([r[4] for r in rounds if r[5] == "defender"], losses),
          all(r[6] == 1 + r[4] // 3 for r in rounds if r[5] == "defender"))
    check("armies that moved in = committed - losses (%d - %d)" % (count, sum(losses)),
          tiles["C2"]["armies"] == count - sum(losses))
    check("C3 lost exactly the committed armies", tiles["C3"]["armies"] == 10 - count)
    WIRE["w1"] = {"position": pos, "move": move, "count": count, "tiles": tiles}

    print("\n== [W2] poll: GET /games/{id}")
    status, _, body = call("GET", "/games/%s" % gid)
    polled = json.loads(body)["state"]["tiles"]
    check("the poll agrees with the move response", polled["C2"] == tiles["C2"])

    print("\n== [W1b] a big stack wipes a small garrison in one move, over the same URL")
    big = assault_board(20, 2)
    move2, tiles2, _ = wire_assault(big)
    if move2 is None:
        check("Juno answered on the big-stack board", False, "no assault in 5 attempts")
        return
    count2 = int(move2.split()[3])
    outcome2, rounds2, atk2, _, _ = replay(big, move2, 2, count2)
    print("   rounds: %d (losses to the attacker: %d)" % (len(rounds2), count2 - atk2))
    check("C2 is ember's: the garrison is gone in one move", tiles2["C2"]["owner"] == "ember")
    check("one round, attacker losses 0", len(rounds2) == 1 and atk2 == count2,
          "%d round(s), %d of %d moved in" % (len(rounds2), atk2, count2))
    check("the source keeps the uncommitted armies", tiles2["C3"]["armies"] == 20 - count2)
    WIRE["w1b"] = {"position": big, "move": move2, "count": count2, "tiles": tiles2}


def engine_discriminator():
    """The same board, move and RNG through the pre-0284 engine: one round, no capture."""
    print("\n== [D] discriminator: the 0283 engine resolves the same assault differently")
    case = WIRE.get("w1")
    if not case:
        print("   SKIP: no wire assault was recorded")
        return
    old = subprocess.run(
        ["git", "show", "hermes/0283-variable-board:pocket-conquest-bridge/pocket_conquest.py"],
        cwd="/home/astroboy/cabin-play", capture_output=True, text=True)
    if old.returncode != 0:
        print("   SKIP: could not read the 0283 engine (%s)" % old.stderr.strip()[:120])
        return
    path = "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/pocket_conquest_0283.py"
    with open(path, "w") as fh:
        fh.write(old.stdout)
    spec = importlib.util.spec_from_file_location("pc0283", path)
    pc0283 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc0283)

    pos_old = pc.normalise_position(case["position"])
    pos_old["side"] = "R"
    out = pc0283.apply_move(pos_old, case["move"])
    outcome, rounds, atk_new, _, def_new = replay(case["position"], case["move"], 3, case["count"])
    print("   board: ember %s on C3 vs nord 3 on C2, move %r, same deterministic seed"
          % (case["position"]["grid"]["C3"]["armies"], case["move"]))
    print("   0283 (one round, 2 losses max): C2 %s/%s armies, C3 %s armies"
          % (out["grid"]["C2"]["owner"], out["grid"]["C2"]["armies"], out["grid"]["C3"]["armies"]))
    print("   deployed (rounds, 1+floor(margin/3)): %s in %d round(s), C2 %s/%s, C3 %s"
          % (outcome, len(rounds), case["tiles"]["C2"]["owner"], case["tiles"]["C2"]["armies"],
             case["tiles"]["C3"]["armies"]))
    check("the old rule cannot take the tile where the deployed engine does",
          out["grid"]["C2"]["owner"] == "S" and case["tiles"]["C2"]["owner"] == "ember")
    check("the old rule's losses disagree with the margin-scaled round",
          out["grid"]["C2"]["armies"] != int(case["tiles"]["C2"]["armies"]),
          "0283 leaves %s, deployed leaves %s"
          % (out["grid"]["C2"]["armies"], case["tiles"]["C2"]["armies"]))


def main():
    engine_cases()
    wire_cases()
    engine_discriminator()
    print("\nFAILURES: %d" % len(FAILURES))
    for f in FAILURES:
        print("  - %s" % f)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())