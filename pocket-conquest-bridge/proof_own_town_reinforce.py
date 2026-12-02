#!/usr/bin/env python3
"""0307: an OWN militia town takes a reinforcing move (0305 finding F1).

Drives the bridge's own validate+apply pair (pocket_conquest.is_legal ->
pocket_conquest.apply_move, exactly what server.py calls on a submitted move)
and the path query move_destinations(), so the evidence is the engine the live
bridge runs, not a copy of its rules.

Cases map to the card's success criteria:
  1. Range 1: a move onto your own militia town reinforces -- armies add to the
     town, militia unchanged, no assault, no losses, the mover is spent (C1)
  2. Range 2 (Logistics): an own militia town is offered as a destination and a
     two-tile reinforcement applies; a two-tile move still cannot end on or pass
     through an enemy fight tile (C2)
  3. An enemy militia town is still an attack target at range 1 and is still
     excluded as a two-tile destination (C3)
  4. A barbarian-occupied town is still a fight: the move assaults the
     barbarians and the town comes back with 0 militia (C4)
  5. The engine's own-town result matches the page's case-9 behaviour: a move
     that lands on your own militia town leaves owner/armies/militia as the page
     leaves them, with no attack (C5)

Run it twice for the negative control: on the base revision case 1 (and the
range-2 halves of case 2) must FAIL.

Usage: /usr/bin/python3 proof_own_town_reinforce.py [label]
Exit 0 only when every check passes.
"""
import copy
import os
import sys

sys.path.insert(0, os.getcwd())

import pocket_conquest as pc  # noqa: E402

LABEL = sys.argv[1] if len(sys.argv) > 1 else "engine"
fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        fails.append(name)


def base():
    """A clean v1.1 position: every tile unowned plains, then the pieces."""
    pos = pc.initial_position("v1.1")
    for _name, tile in pos["grid"].items():
        tile.update({"terrain": "plain", "owner": None, "town": None, "capital": None,
                     "armies": 0, "moved": False, "built": False, "built_armies": 0,
                     "treasure": None, "barbarians": 0, "camp": False})
    pos["side"] = "S"
    pos["techs"] = {"S": [], "R": []}
    pos["gold"] = {"S": 0, "R": 0}
    pos["captured_this_turn"] = []
    pos["researched_this_turn"] = []
    pos.pop("fog", None)
    return pos


def stack(pos, name, owner, armies):
    t = pos["grid"][name]
    t["owner"] = owner
    t["armies"] = armies
    return t


def town(pos, name, owner, armies=0, militia=2):
    t = pos["grid"][name]
    t["terrain"] = "town"
    t["town"] = {"name": "Test Town", "militia": militia}
    t["owner"] = owner
    t["armies"] = armies
    return t


def normalised(pos):
    return pc.normalise_position(copy.deepcopy(pos))


def play(pos, move):
    """Validate then apply, the way server.py does; returns the new position or None."""
    if not pc.is_legal(pos, move):
        return None
    return pc.apply_move(pos, move)


def main():
    print(f"== own-town reinforcement proof on {LABEL}")

    # ---------------------------------------------------------------- 1
    print("== 1. Range 1: a move onto your own militia town reinforces")
    pos = normalised(base())
    stack(pos, "A1", "S", 3)
    town(pos, "A2", "S", armies=0, militia=2)
    pos = normalised(pos)
    check("the own town is not an attack target", pc._is_attack_target(pos["grid"]["A2"], "S") is False,
          str(pc._is_attack_target(pos["grid"]["A2"], "S")))
    check("the reinforcing move is legal", pc.is_legal(pos, "M A1 A2 2") is True)
    out = play(pos, "M A1 A2 2")
    check("the move applied (no assault)", out is not None)
    if out is not None:
        a2, a1 = out["grid"]["A2"], out["grid"]["A1"]
        check("the armies joined the town", a2["armies"] == 2, str(a2["armies"]))
        check("the militia is unchanged", a2["town"]["militia"] == 2, str(a2["town"]["militia"]))
        check("the town is still owned by the mover", a2["owner"] == "S", str(a2["owner"]))
        check("the mover took no losses (1 army left at A1)", a1["armies"] == 1, str(a1["armies"]))
        # 0312: only the armies that moved are spent; the one left behind is fresh.
        check("the two armies that moved are spent, the one left behind is not",
              a1["spent"] == 0 and a1["armies"] == 1, str(a1))
        check("the armies that joined the town are spent",
              a2["spent"] == 2 and a2["moved"] is True, str(a2["spent"]))
        moves = [m for m in pc.legal_moves(out) if m.startswith("M A1 ")]
        check("the remainder may still move, and only 1 army of it",
              "M A1 A2 1" in moves and not any(m.split()[3] == "2" for m in moves),
              str(moves[:4]))

    # ---------------------------------------------------------------- 2
    print("== 2. Range 2 (Logistics): own town is a two-tile destination")
    pos = normalised(base())
    stack(pos, "A1", "S", 3)
    town(pos, "A3", "S", armies=0, militia=2)
    pos["techs"]["S"] = ["logistics"]
    pos = normalised(pos)
    dests = pc.move_destinations(pos, "A1")
    check("the own town is offered at range 2", dests.get("A3") == 2, str(dests))
    check("legal_moves offers the two-tile reinforcement",
          "M A1 A3 2" in pc.legal_moves(pos))
    out = play(pos, "M A1 A3 2")
    check("the two-tile reinforcement applied", out is not None)
    if out is not None:
        a3, a1 = out["grid"]["A3"], out["grid"]["A1"]
        check("the armies joined the town", a3["armies"] == 2, str(a3["armies"]))
        check("the militia is unchanged", a3["town"]["militia"] == 2, str(a3["town"]["militia"]))
        check("the two armies that left are spent, the remainder is fresh",
              a1["spent"] == 0 and a3["spent"] == 2, f"a1={a1['spent']}, a3={a3['spent']}")

    # a two-tile move still cannot end on, or pass through, an enemy fight tile
    pos = normalised(base())
    stack(pos, "A1", "S", 3)
    town(pos, "A3", "R", armies=0, militia=2)
    pos["techs"]["S"] = ["logistics"]
    pos = normalised(pos)
    check("an enemy town at range 2 is not a destination",
          "A3" not in pc.move_destinations(pos, "A1"), str(pc.move_destinations(pos, "A1")))
    check("the two-tile move onto the enemy town is illegal", pc.is_legal(pos, "M A1 A3 2") is False)

    pos = normalised(base())
    stack(pos, "A1", "S", 3)
    stack(pos, "A2", "R", 1)
    pos["techs"]["S"] = ["logistics"]
    pos = normalised(pos)
    check("an enemy stack on the intermediate tile still blocks the path",
          "A3" not in pc.move_destinations(pos, "A1"), str(pc.move_destinations(pos, "A1")))

    # ---------------------------------------------------------------- 3
    print("== 3. An enemy militia town still fights")
    pos = normalised(base())
    stack(pos, "A1", "S", 6)
    town(pos, "A2", "R", armies=0, militia=1)
    pos = normalised(pos)
    check("the enemy town is an attack target", pc._is_attack_target(pos["grid"]["A2"], "S") is True)
    out = play(pos, "M A1 A2 6")
    check("the assault on the enemy town resolved", out is not None)
    if out is not None:
        a2, a1 = out["grid"]["A2"], out["grid"]["A1"]
        check("the enemy town was taken (owner is the attacker)",
              a2["owner"] == "S" and a2["town"]["militia"] == 0,
              f"owner={a2['owner']}, militia={a2['town']['militia']}")
        check("the assault cost every army that fought (taken tile spent, source spent)",
              a2["spent"] == a2["armies"] and a1["spent"] == a1["armies"],
              f"a2 spent={a2['spent']}/{a2['armies']}, a1 spent={a1['spent']}/{a1['armies']}")

    pos = normalised(base())
    stack(pos, "A1", "S", 6)
    town(pos, "A3", "R", armies=0, militia=1)
    pos["techs"]["S"] = ["logistics"]
    pos = normalised(pos)
    check("an enemy town is still excluded as a two-tile destination",
          "A3" not in pc.move_destinations(pos, "A1"), str(pc.move_destinations(pos, "A1")))

    # ---------------------------------------------------------------- 4
    print("== 4. A barbarian-occupied town is still a fight")
    pos = normalised(base())
    stack(pos, "A1", "S", 8)
    t = town(pos, "A2", None, armies=0, militia=0)
    t["barbarians"] = 2
    pos = normalised(pos)
    check("the occupied town is an attack target", pc._is_attack_target(pos["grid"]["A2"], "S") is True)
    out = play(pos, "M A1 A2 8")
    check("the assault on the barbarians resolved", out is not None)
    if out is not None:
        a2 = out["grid"]["A2"]
        check("the barbarians are gone", a2["barbarians"] == 0, str(a2["barbarians"]))
        check("the town is held by the attacker with 0 militia",
              a2["owner"] == "S" and a2["town"]["militia"] == 0,
              f"owner={a2['owner']}, militia={a2['town']['militia']}")

    # The barbarian direction of the same predicate: barbarians attack with
    # `side` None. Review pass 1 worried this branch could not tell a barbarian
    # attacker from a "barbarian-owned" town -- the engine has no barbarian
    # owner at all: owners are S / R / None, and barbarians live in
    # tile["barbarians"]. Both directions still resolve to a fight.
    owners = {t["owner"] for t in pos["grid"].values()}
    check("the engine's owner domain is S/R/None (barbarians are a tile count, not an owner)",
          pc.SIDES == ("S", "R") and owners <= {None, "S", "R"}, str(sorted(owners, key=str)))
    t = town(pos, "B5", None, armies=0, militia=2)
    pos2 = normalised(pos)
    check("a barbarian attacker (side None) fights a neutral militia town",
          pc._is_attack_target(pos2["grid"]["B5"], None) is True)
    t = town(pos, "B6", "R", armies=0, militia=2)
    pos3 = normalised(pos)
    check("a barbarian attacker (side None) fights a player-owned militia town",
          pc._is_attack_target(pos3["grid"]["B6"], None) is True)
    check("the same own town is still a non-fight for its owner",
          pc._is_attack_target(pos3["grid"]["B6"], "R") is False)

    # ---------------------------------------------------------------- 5
    print("== 5. Page agreement: the page's case-9 outcome, engine side")
    # The page's verify_taps.py case 9 leaves A3 = {owner: nord, armies: 2,
    # militia: 2} after a two-tile move from A1 with 2 armies, and opens no
    # attack panel. Reproduce that exact position here.
    pos = normalised(base())
    stack(pos, "A1", "S", 2)
    town(pos, "A3", "S", armies=0, militia=2)
    pos["techs"]["S"] = ["logistics"]
    pos = normalised(pos)
    out = play(pos, "M A1 A3 2")
    check("the page's case-9 move is legal in the engine", out is not None)
    if out is not None:
        a3, a1 = out["grid"]["A3"], out["grid"]["A1"]
        check("A3 matches the page: owner, armies and militia",
              a3["owner"] == "S" and a3["armies"] == 2 and a3["town"]["militia"] == 2,
              f"owner={a3['owner']}, armies={a3['armies']}, militia={a3['town']['militia']}")
        check("A1 is emptied and spent, as the page leaves it",
              a1["armies"] == 0 and a1["moved"] is False,
              f"armies={a1['armies']}, moved={a1['moved']}")

    print()
    print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
    for f in fails:
        print("  - " + f)
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
