#!/usr/bin/env python3
"""End-to-end proof for 0285 treasure tiles (gold, reinforcements, relics).

Two halves, and the reply says which is which:

  * over the wire, against the live Tailscale URL, driving the exact requests the
    page makes (POST /games, POST /games/{id}/move, GET /games/{id}) plus
    /health and /pocket-conquest-move. The bridge only ever resolves EMBER's
    move (the page applies nord's), so the wire cases put ember next to the
    treasure; the model chooses freely, so a case retries with a fresh game
    until ember's move is the one under test;
  * engine-direct, against the DEPLOYED copy, with a fixed roll sequence, for
    the things the wire response cannot show: the relic's +2 inside a round's
    totals, and the +2 following the relic to its new holder on the next fight.

A discriminator loads the pre-0285 engine (0284's branch tip) from git and
replays the same board and move: it must ignore the treasure, which is what
proves the service is running the new rule rather than looking plausible.

    python3 proof_treasures.py https://home.tail2bff3f.ts.net/pocket-conquest
"""

import copy
import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

APP = os.environ.get("PC_APP", "/home/astroboy/.local/share/pocket-conquest-bridge/app")
REPO = os.environ.get("PC_REPO", "/home/astroboy/cabin-play")
BASE_ENGINE_REV = os.environ.get("PC_BASE_REV", "b44052e")
sys.path.insert(0, APP)

import pocket_conquest as pc  # noqa: E402

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8767").rstrip("/")
ORIGIN = "https://nordtronics.io"
FAILURES = []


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


def call(method, path, body=None, origin=None, timeout=90):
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
    """Mirror index.html statePayload(side), plus the 0285 per-tile treasure."""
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
            "treasure": tile.get("treasure"),
        }
    return {
        "game": "pocket-conquest",
        "you": you,
        "turn": position["turn"],
        "gold": {"nord": position["gold"]["S"], "ember": position["gold"]["R"]},
        "board": board,
    }


def income_of(tiles, owner):
    """End-of-turn income the bridge collects for `owner`, read off its own state."""
    total = 0
    for tile in tiles.values():
        if tile["owner"] != owner:
            continue
        terrain = tile["terrain"]
        total += 5 if terrain == "capital" else 4 if terrain == "town" else 2
    return total


def ember_board(stack, dst, treasure, dst_owner=None, dst_armies=0, ember_gold=0):
    """Ember's live stack on C3 next to `dst`; every other ember tile is spent."""
    pos = pc.initial_position()
    pos["side"] = "R"
    pos["turn"] = 2
    for name in pc.TILE_NAMES:
        tile = pos["grid"][name]
        if tile["owner"] == "R":
            tile["moved"] = True
    pos["grid"]["C3"].update({"owner": "R", "armies": stack, "moved": False, "built_armies": 0})
    target = pos["grid"][dst]
    target["owner"] = dst_owner
    target["armies"] = dst_armies
    target["moved"] = False
    target["built_armies"] = 0
    target["treasure"] = treasure
    pos["gold"]["R"] = ember_gold
    return pc.normalise_position(pos)


def wire_move(position, accepts, attempts=6):
    """Create a fresh game, let the bridge move for ember, retry until `accepts`."""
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
        move, state = doc["move"], doc["state"]
        print("   attempt %d: game %s -> %s | %s"
              % (attempt, gid, move,
                 ", ".join("%s %s/%s%s" % (n, state["tiles"][n]["owner"],
                                           state["tiles"][n]["armies"],
                                           " treasure" if state["tiles"][n]["treasure"] else "")
                           for n in sorted({move.split()[1], move.split()[2]}))))
        if accepts(move):
            return move, state, gid
    return None, None, None


# ---------------------------------------------------------------- wire cases

def wire_health():
    print("\n== [W0] GET /health over the Tailscale URL")
    status, _, body = call("GET", "/health")
    print("   %s %s" % (status, body.strip()))
    check("/health returns {\"ok\": true}", status == 200 and json.loads(body).get("ok") is True)


def wire_gold():
    print("\n== [W1] gold cache: ember moves onto C2, +10 gold, the cache is gone")
    pos = ember_board(3, "C2", {"kind": "gold", "bonus": None}, ember_gold=0)
    move, state, gid = wire_move(pos, lambda m: m.split()[1:3] == ["C3", "C2"])
    if move is None:
        check("ember claimed the gold cache on the wire", False, "no C3->C2 move in 6 attempts")
        return
    tiles, gold = state["tiles"], state["gold"]
    income = income_of(tiles, "ember")
    moved = int(move.split()[3])
    print("   move %s | ember gold 0 -> %s | income collected at END %d | C2 %s/%s treasure=%r"
          % (move, gold["ember"], income, tiles["C2"]["owner"], tiles["C2"]["armies"],
             tiles["C2"]["treasure"]))
    check("gold rose by exactly +10 on top of the END income",
          gold["ember"] == 10 + income, "expected %d, got %s" % (10 + income, gold["ember"]))
    check("the cache is gone from the tile", tiles["C2"]["treasure"] is None)
    check("the tile is ember's with only the armies that moved",
          tiles["C2"]["owner"] == "ember" and tiles["C2"]["armies"] == moved)
    # Poll the stored game: the claim survives in the service, not just the reply.
    status, _, body = call("GET", "/games/%s" % gid)
    polled = json.loads(body)["state"]
    check("GET /games/{id} agrees (treasure gone, gold kept)",
          polled["tiles"]["C2"]["treasure"] is None and polled["gold"]["ember"] == gold["ember"])


def wire_armies():
    print("\n== [W2] reinforcements: +3 armies joining the arriving stack")
    pos = ember_board(2, "C2", {"kind": "armies", "bonus": None}, ember_gold=0)
    move, state, gid = wire_move(pos, lambda m: m.split()[1:3] == ["C3", "C2"])
    if move is None:
        check("ember claimed the reinforcements on the wire", False, "no C3->C2 move in 6 attempts")
        return
    tiles, moved = state["tiles"], int(move.split()[3])
    print("   move %s | C2 %s armies (expected %d + 3) | treasure=%r"
          % (move, tiles["C2"]["armies"], moved, tiles["C2"]["treasure"]))
    check("the arriving stack gained exactly +3 armies",
          tiles["C2"]["armies"] == moved + 3, "expected %d, got %s" % (moved + 3, tiles["C2"]["armies"]))
    check("the reinforcements are gone", tiles["C2"]["treasure"] is None)
    check("gold did not move (this treasure pays armies, not gold)",
          state["gold"]["ember"] == income_of(tiles, "ember"))


def wire_relic():
    print("\n== [W3] relic: a defended relic tile is captured and the relic changes hands")
    pos = ember_board(8, "C2", {"kind": "relic", "bonus": "defense"}, dst_owner="S", dst_armies=1)
    move, state, gid = wire_move(pos, lambda m: m.split()[1:3] == ["C3", "C2"])
    if move is None:
        check("ember captured the relic tile on the wire", False, "no C3->C2 move in 6 attempts")
        return
    tile = state["tiles"]["C2"]
    print("   move %s | C2 %s/%s treasure=%r"
          % (move, tile["owner"], tile["armies"], tile["treasure"]))
    check("C2 now belongs to ember", tile["owner"] == "ember")
    check("the relic stayed on the tile, now owned by ember",
          tile["treasure"] == {"kind": "relic", "bonus": "defense"})


def wire_legacy():
    print("\n== [W4] the pre-existing endpoints still work")
    pos = ember_board(3, "C2", {"kind": "gold", "bonus": None})
    pos["side"] = "S"
    status, _, body = call("POST", "/pocket-conquest-move", {
        "position": {"side": "S", "gold": pos["gold"], "turn": 1, "grid": pos["grid"]},
        "moves": [],
    }, timeout=90)
    print("   POST /pocket-conquest-move -> %s %s" % (status, body.strip()[:120]))
    ok = status == 200
    if ok:
        move = json.loads(body).get("move")
        ok = move in pc.legal_moves(pc.normalise_position(
            {"side": "S", "gold": pos["gold"], "turn": 1, "grid": pos["grid"]}))
    check("POST /pocket-conquest-move returns a legal move", ok)


# -------------------------------------------------------------- engine cases

def engine_cases():
    print("\n== [E1] gold: +10 once, then the tile is an ordinary owned plain")
    pos = pc.initial_position()
    pos["grid"]["B4"]["treasure"] = {"kind": "gold", "bonus": None}
    out = pc.apply_move(pos, "M B5 B4 2")
    print("   gold S 10 -> %s, B4 %s/%s treasure=%r"
          % (out["gold"]["S"], out["grid"]["B4"]["owner"], out["grid"]["B4"]["armies"],
             out["grid"]["B4"]["treasure"]))
    check("exactly +10 gold", out["gold"]["S"] == 20)
    check("treasure removed", out["grid"]["B4"]["treasure"] is None)
    check("tile is an owned plain", out["grid"]["B4"]["terrain"] == "plain"
          and out["grid"]["B4"]["owner"] == "S")
    later = pc.apply_move(pc.apply_move(out, "END"), "END")
    again = pc.apply_move(later, "M B4 B3 2")
    check("a second pass over the tile pays nothing", again["gold"]["S"] == later["gold"]["S"])

    print("\n== [E2] reinforcements: +3 to the arriving stack, once")
    pos = pc.initial_position()
    pos["grid"]["C5"]["treasure"] = {"kind": "armies", "bonus": None}
    out = pc.apply_move(pos, "M B5 C5 2")
    print("   C5 armies %s (2 moved in + 3), treasure=%r"
          % (out["grid"]["C5"]["armies"], out["grid"]["C5"]["treasure"]))
    check("2 + 3 = 5 armies on the arriving stack", out["grid"]["C5"]["armies"] == 5)
    check("treasure removed", out["grid"]["C5"]["treasure"] is None)
    check("gold unchanged", out["gold"]["S"] == 10)

    print("\n== [E3] attack relic: +2 in the round's totals, same armies, same rolls")
    plain = pc.resolve_attack(2, 2, False, 6, 6)
    relic = pc.resolve_attack(2, 2, False, 6, 6, attacker_relic_bonus=pc.RELIC_BONUS)
    print("   without: %d vs %d -> %s (margin %d); with: %d vs %d -> %s (margin %d)"
          % (plain["attacker_total"], plain["defender_total"], plain["winner"], plain["margin"],
             relic["attacker_total"], relic["defender_total"], relic["winner"], relic["margin"]))
    check("the relic adds exactly 2 to the attacker's total",
          relic["attacker_total"] == plain["attacker_total"] + 2)
    check("that +2 is what wins the round", plain["winner"] == "defender" and relic["winner"] == "attacker")

    print("\n== [E4] defense relic: +2 on the defender's total")
    dv = pc.resolve_attack(2, 2, False, 6, 6, defender_relic_bonus=pc.RELIC_BONUS)
    print("   with a held defense relic: %d vs %d -> %s (margin %d)"
          % (dv["attacker_total"], dv["defender_total"], dv["winner"], dv["margin"]))
    check("the relic adds exactly 2 to the defender's total",
          dv["defender_total"] == plain["defender_total"] + 2 and dv["winner"] == "defender")

    print("\n== [E5] a live combat: the same rolls capture the tile only with the relic")
    def board(with_relic):
        p = pc.initial_position()
        p["grid"]["B4"].update({"owner": "S", "armies": 2})
        p["grid"]["A4"].update({"owner": "R", "armies": 2})
        if with_relic:
            p["grid"]["B4"]["treasure"] = {"kind": "relic", "bonus": "attack"}
        return p

    rolls = [6, 6, 6, 6]
    without = pc.apply_move(board(False), "M B4 A4 2", rng=FixedRng(rolls))
    with_relic = pc.apply_move(board(True), "M B4 A4 2", rng=FixedRng(rolls))
    print("   rolls %s | without: A4 %s/%s | with: A4 %s/%s"
          % (rolls, without["grid"]["A4"]["owner"], without["grid"]["A4"]["armies"],
             with_relic["grid"]["A4"]["owner"], with_relic["grid"]["A4"]["armies"]))
    check("without the relic the assault falls back (A4 stays ember's)",
          without["grid"]["A4"]["owner"] == "R")
    check("with the attack relic the same rolls take A4", with_relic["grid"]["A4"]["owner"] == "S")
    check("the relic itself did not move off B4",
          with_relic["grid"]["B4"]["treasure"] == {"kind": "relic", "bonus": "attack"})

    print("\n== [E6] the relic transfers with the tile and its +2 follows the new holder")
    pos = pc.initial_position()
    pos["grid"]["A4"].update({"owner": "R", "armies": 1})
    pos["grid"]["A4"]["treasure"] = {"kind": "relic", "bonus": "defense"}
    pos["grid"]["B4"].update({"owner": "S", "armies": 6})
    taken = pc.apply_move(pos, "M B4 A4 6", rng=FixedRng([6, 1]))
    check("captured", taken["grid"]["A4"]["owner"] == "S")
    check("relic still on the tile", taken["grid"]["A4"]["treasure"] == {"kind": "relic", "bonus": "defense"})
    check("old holder's bonus is gone",
          pc._relic_bonus(taken["grid"]["A4"], "R", "defense") == 0)
    check("new holder's +2 is live",
          pc._relic_bonus(taken["grid"]["A4"], "S", "defense") == pc.RELIC_BONUS)
    after = pc.apply_move(taken, "END")  # the capture was S's action: R is next
    assert after["side"] == "R", after["side"]

    def counter(with_relic):
        p = copy.deepcopy(after)
        if not with_relic:
            p["grid"]["A4"]["treasure"] = None
        p["grid"]["A3"].update({"owner": "R", "armies": 5})
        return pc.apply_move(p, "M A3 A4 5", rng=FixedRng([1, 1]))

    lost_plain = 5 - counter(False)["grid"]["A3"]["armies"]
    lost_relic = 5 - counter(True)["grid"]["A3"]["armies"]
    print("   R counter-attacks A4 on identical rolls: losses %d without the relic, %d with it"
          % (lost_plain, lost_relic))
    check("the next fight on that tile carries the new holder's +2", lost_plain == 1 and lost_relic == 2)

    print("\n== [E7] the prompt tells the model what is on the board")
    import agent_core
    pos = ember_board(3, "C2", {"kind": "gold", "bonus": None})
    prompt = agent_core.build_prompt(pos, pc.legal_moves(pos))
    line = [l for l in prompt.splitlines() if l.startswith("TREASURES:")]
    print("   " + (line[0] if line else "(no TREASURES line)"))
    check("TREASURES line names the tile", bool(line) and "C2 gold cache" in line[0])
    check("TACTICS names the claim", "claims a gold cache" in prompt)
    check("rules text carries the relic bonus", "attack relic adds +2" in prompt)
    check("prompt still inside the 4000-char budget", len(prompt) <= 4000, "%d chars" % len(prompt))


# -------------------------------------------------------------- discriminator

def load_base_engine():
    """Import the pre-0285 engine (0284's tip) so it can be replayed side by side."""
    tmp = tempfile.mkdtemp(prefix="pc-base-")
    src = subprocess.run(
        ["git", "-C", REPO, "show", "%s:pocket-conquest-bridge/pocket_conquest.py" % BASE_ENGINE_REV],
        capture_output=True, text=True, check=True).stdout
    path = os.path.join(tmp, "base_pocket_conquest.py")
    with open(path, "w") as fh:
        fh.write(src)
    spec = importlib.util.spec_from_file_location("base_pc_0284", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def discriminator():
    print("\n== [D] discriminator: %s's engine ignores the same treasure" % BASE_ENGINE_REV)
    base = load_base_engine()
    old = base.initial_position()
    old["grid"]["B4"]["treasure"] = {"kind": "gold", "bonus": None}
    out_old = base.apply_move(old, "M B5 B4 2")
    new = pc.initial_position()
    new["grid"]["B4"]["treasure"] = {"kind": "gold", "bonus": None}
    out_new = pc.apply_move(new, "M B5 B4 2")
    print("   %s: gold %s, B4 treasure %r | deployed: gold %s, B4 treasure %r"
          % (BASE_ENGINE_REV, out_old["gold"]["S"], out_old["grid"]["B4"].get("treasure"),
             out_new["gold"]["S"], out_new["grid"]["B4"]["treasure"]))
    check("the old engine pays nothing for the cache", out_old["gold"]["S"] == 10)
    check("the deployed engine pays +10", out_new["gold"]["S"] == 20)
    check("the old engine carries no treasure field at all", "treasure" not in out_old["grid"]["B4"])


def main():
    wire_health()
    wire_gold()
    wire_armies()
    wire_relic()
    wire_legacy()
    engine_cases()
    discriminator()
    print("\nFAILURES: %d" % len(FAILURES))
    for item in FAILURES:
        print("  - %s" % item)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
