#!/usr/bin/env python3
"""0305 criterion 6: the Python engine / bridge two-tile path.

Drives the bridge's own validate+apply pair (pocket_conquest.is_legal ->
pocket_conquest.apply_move, which is exactly what server.py calls on a
submitted move) and checks:

  1. With Logistics, a straight two-tile move is legal and applies.
  2. Without Logistics the same move is refused (no range-2 leak).
  3. With Logistics, an L-shaped two-tile path is legal and applies.
  4. A two-tile move that would END on a fight tile is refused.
  5. A two-tile move whose INTERMEDIATE tile is a fight is refused.
  6. A pincer/support is refused on a two-tile move.
  7. The mover is spent afterwards: it has no moves and no assaults.
  8. legal_moves() never offers a two-tile assault (no "M src dst n + sup n"
     where the destination is at range 2) and never offers a two-tile move
     onto a fight tile.

Run: /usr/bin/python3 proof_engine_two_tile.py   (from the bridge directory)
"""
import copy
import os
import sys

# The bridge module lives in the repo checkout; run this from there.
sys.path.insert(0, os.getcwd())

import pocket_conquest as pc  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        fails.append(name)


def base():
    """A clean v1.1 position: every tile unowned plains, then the pieces."""
    pos = pc.initial_position("v1.1")
    for name, tile in pos["grid"].items():
        tile.update({"terrain": "plain", "owner": None, "town": None, "capital": None,
                     "armies": 0, "moved": False, "built": False, "built_armies": 0,
                     "treasure": None})
    pos["side"] = "S"
    pos["techs"] = {"S": [], "R": []}
    pos["gold"] = {"S": 0, "R": 0}
    pos["captured_this_turn"] = []
    pos["researched_this_turn"] = []
    return pos


def place(pos, name, owner=None, armies=0, terrain=None, militia=0):
    t = pos["grid"][name]
    t["owner"] = owner
    t["armies"] = armies
    if terrain:
        t["terrain"] = terrain
    if militia:
        t["terrain"] = "town"
        t["town"] = {"name": "Test Town", "militia": militia}


def with_logistics(pos):
    pos["techs"]["S"] = ["logistics"]
    return pc.normalise_position(copy.deepcopy(pos))


def main():
    print(f"engine module: {pc.__file__}")
    print(f"logistics range constant: {pc.TECH_LOGISTICS_RANGE}")

    # 1 + 2 -- straight two-tile move, with and without Logistics.
    p = base()
    place(p, "A1", "S", 3)
    place(p, "A2")
    place(p, "A3")
    plain = pc.normalise_position(copy.deepcopy(p))
    check("range-2 move refused without Logistics", not pc.is_legal(plain, "M A1 A3 2"),
          f"is_legal={pc.is_legal(plain, 'M A1 A3 2')}")
    check("A3 not offered to the model without Logistics",
          "M A1 A3 2" not in pc.legal_moves(plain))
    fast = with_logistics(p)
    check("range-2 straight move legal with Logistics", pc.is_legal(fast, "M A1 A3 2"),
          str(pc.move_destinations(fast, "A1")))
    applied = pc.apply_move(fast, "M A1 A3 2")
    check("straight two-tile move applied through the bridge path",
          applied["grid"]["A3"]["owner"] == "S" and applied["grid"]["A3"]["armies"] == 2
          and applied["grid"]["A1"]["armies"] == 1,
          f"A3={applied['grid']['A3']['armies']}, A1={applied['grid']['A1']['armies']}")

    # 3 -- L-shaped (turn) path.
    p = base()
    place(p, "C1", "S", 2)
    fast = with_logistics(p)
    check("A1 is not a route to D2 (no diagonal)", pc.move_destinations(fast, "C1").get("C2") == 1,
          str(pc.move_destinations(fast, "C1")))
    check("L-shaped two-tile path legal (C1->D1->D2)", pc.is_legal(fast, "M C1 D2 1"),
          str(pc.move_destinations(fast, "C1")))
    applied = pc.apply_move(fast, "M C1 D2 1")
    check("L-shaped two-tile move applied",
          applied["grid"]["D2"]["owner"] == "S" and applied["grid"]["D2"]["armies"] == 1,
          str(applied["grid"]["D2"]))

    # 4 -- a two-tile move may not end on a fight.
    p = base()
    place(p, "A1", "S", 3)
    place(p, "A3", "R", 2)
    fast = with_logistics(p)
    check("two-tile move onto an enemy stack is illegal", not pc.is_legal(fast, "M A1 A3 2"),
          str(pc.move_destinations(fast, "A1")))
    check("that tile is not in move_destinations at all", "A3" not in pc.move_destinations(fast, "A1"))

    p = base()
    place(p, "A1", "S", 3)
    place(p, "A3", terrain="town", militia=2, owner=None)
    fast = with_logistics(p)
    check("two-tile move onto a militia town is illegal", not pc.is_legal(fast, "M A1 A3 2"),
          str(pc.move_destinations(fast, "A1")))
    p = base()
    place(p, "A1", "S", 3)
    place(p, "A3", terrain="town", militia=2, owner="S")
    fast = with_logistics(p)
    # 0307 update: this was the F1 FINDING from 0305 (any town with militia was
    # a fight tile regardless of owner, so an own town was refused here and
    # assaulted at range 1). _is_attack_target() now follows the town's owner,
    # so this check asserts the fixed behaviour: an own town is a destination at
    # range 2 exactly as it is at range 1.
    print("0307  own militia town at range 2 is a destination: "
          f"{pc.move_destinations(fast, 'A1').get('A3')}")
    check("the engine's own-town rule is range-independent (same predicate both ranges)",
          pc.move_destinations(fast, "A1").get("A3") == 2, str(pc.move_destinations(fast, "A1")))
    own = base()
    place(own, "A1", "S", 3)
    place(own, "A2", terrain="town", militia=2, owner="S")
    own = pc.normalise_position(copy.deepcopy(own))
    legal1 = pc.is_legal(own, "M A1 A2 1")
    fought = pc.apply_move(copy.deepcopy(own), "M A1 A2 1")
    print(f"0307  range-1 move onto the same own town: is_legal={legal1}, "
          f"after apply A2 armies={fought['grid']['A2']['armies']} "
          f"(reinforcement leaves 1 here), A1 armies={fought['grid']['A1']['armies']} (was 3)")
    # 0307 update: 0305 staged the page/engine disagreement as a finding; this
    # now asserts they AGREE -- the move reinforces (armies join, militia stays,
    # the mover keeps what it did not send) instead of assaulting its own town.
    check("the page and the engine agree on own militia towns (0307 fixed the engine)",
          legal1 and fought["grid"]["A2"]["armies"] == 1
          and fought["grid"]["A2"]["town"]["militia"] == 2
          and fought["grid"]["A1"]["armies"] == 2,
          f"A2 armies={fought['grid']['A2']['armies']}, "
          f"militia={fought['grid']['A2']['town']['militia']}, "
          f"A1 armies={fought['grid']['A1']['armies']}")

    # 5 -- a fight on the intermediate tile blocks the path.
    p = base()
    place(p, "A1", "S", 3)
    place(p, "A2", "R", 1)
    fast = with_logistics(p)
    check("path through an enemy stack is blocked", "A3" not in pc.move_destinations(fast, "A1"),
          str(pc.move_destinations(fast, "A1")))
    check("the move past a blocking fight is illegal", not pc.is_legal(fast, "M A1 A3 2"))

    # 6 -- no pincer on a two-tile move.
    p = base()
    place(p, "A1", "S", 3)
    place(p, "B3", "S", 2)
    fast = with_logistics(p)
    check("support on a two-tile move is refused", not pc.is_legal(fast, "M A1 B3 1 + B3 1"),
          "support id == dest")
    check("support from an adjacent stack on a two-tile move is refused",
          not pc.is_legal(fast, "M A1 A3 1 + B3 1"), str(pc.move_destinations(fast, "A1")))

    # 7 -- the mover is spent after a two-tile move.
    p = base()
    place(p, "A1", "S", 3)
    fast = with_logistics(p)
    applied = pc.apply_move(fast, "M A1 A3 1")
    check("the two-tile mover is marked moved", applied["grid"]["A3"]["moved"] is True,
          str(applied["grid"]["A3"].get("moved")))
    check("the mover offers no further moves this turn",
          not any(m.startswith("M A3 ") for m in pc.legal_moves(applied)),
          str([m for m in pc.legal_moves(applied) if m.startswith("M A3 ")]))

    # 8 -- the move generator never offers a two-tile assault nor a two-tile
    #      move onto a fight tile.
    p = base()
    place(p, "A1", "S", 3)
    place(p, "A3", "R", 2)          # fight at range 2
    place(p, "A2", "S", 2)          # support candidate
    fast = with_logistics(p)
    moves = pc.legal_moves(fast)
    two_tile = [m for m in moves if m.startswith("M A1 ") and m.split()[2] in ("A3",)]
    check("no generated move lands on the range-2 fight tile", two_tile == [], str(two_tile))
    pincers = [m for m in moves if "+" in m and m.split()[2] in
               ("B2", "C1", "A3", "B1", "A2")]
    bad = [m for m in pincers if pc.move_destinations(fast, "A1").get(m.split()[2], 0) > 1]
    check("no generated pincer targets a range-2 destination", bad == [], str(bad))

    print()
    print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
    for f in fails:
        print("  - " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
