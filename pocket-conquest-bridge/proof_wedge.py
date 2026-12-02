#!/usr/bin/env python3
"""0300 targeted proofs: the three defects, one scenario each, plus the invariant.

Each scenario builds a board, runs the engine, and re-validates the result with
`normalise_position` -- the wedge was a state the engine produced and then
refused, so "the result validates" is part of every assertion.

    python3 proof_wedge.py
"""

import copy
import random

import pocket_conquest as pc

FAILS = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


def validates(pos):
    try:
        pc.normalise_position(pos)
        return True, ""
    except ValueError as exc:
        return False, str(exc)


def board():
    """A fresh v1.1 board with the barbarian camps removed, so scenarios are exact."""
    pos = pc.initial_position()
    for tile in pos["grid"].values():
        tile["barbarians"] = 0
        tile["camp"] = False
    return pos


def scenario_assault_on_occupied_town():
    """(a) militia + barbarians in one town: both must be fought, owner only after both fall."""
    pos = board()
    # Southmere's tile: find the town with militia 1 and use it as the contested one.
    town_names = [n for n, t in pos["grid"].items() if t["town"] is not None]
    town = sorted(town_names)[0]
    t = pos["grid"][town]
    t["owner"] = None
    t["armies"] = 0
    t["town"]["militia"] = 3
    t["barbarians"] = 2
    # put an attacker next to it
    nb = [n for n in pc._neighbors_in(pos["grid"], town) if pos["grid"][n]["terrain"] != "capital"]
    src = nb[0]
    pos["grid"][src]["owner"] = "S"
    pos["grid"][src]["armies"] = 7
    pos["grid"][src]["moved"] = False
    pos["side"] = "S"
    ok, why = validates(pos)
    check("scenario board is valid before the assault", ok, why)

    out = pc.apply_move(pos, f"M {src} {town} 6")
    ok, why = validates(out)
    dst = out["grid"][town]
    check("assault on a militia+barbarian town leaves a valid state", ok, why)
    check(
        "the town is not owned while barbarians still hold it",
        not (dst["owner"] is not None and dst["barbarians"] > 0),
        f"owner={dst['owner']} barbs={dst['barbarians']} militia={dst['town']['militia']}",
    )
    check(
        "the militia is fought first, then the barbarians (militia 0 afterwards)",
        dst["town"]["militia"] == 0,
        f"militia={dst['town']['militia']} barbs={dst['barbarians']}",
    )
    return out, town


def scenario_weak_attacker():
    """A stack that cannot clear the barbarians must not take the town."""
    pos = board()
    town = sorted(n for n, t in pos["grid"].items() if t["town"] is not None)[0]
    t = pos["grid"][town]
    t["owner"] = None
    t["armies"] = 0
    t["town"]["militia"] = 0
    t["barbarians"] = 4
    nb = [n for n in pc._neighbors_in(pos["grid"], town) if pos["grid"][n]["terrain"] != "capital"]
    src = nb[0]
    pos["grid"][src]["owner"] = "S"
    pos["grid"][src]["armies"] = 2
    pos["side"] = "S"
    out = pc.apply_move(pos, f"M {src} {town} 1")
    ok, why = validates(out)
    dst = out["grid"][town]
    check("a hopeless assault on an occupied town leaves a valid state", ok, why)
    check(
        "the town stays ownerless with its barbarians",
        dst["owner"] is None and dst["barbarians"] > 0,
        f"owner={dst['owner']} barbs={dst['barbarians']}",
    )


def scenario_partial_clear():
    """Militia falls but the barbarians hold: the tile must stay ownerless, and valid.

    Sweeps seeds because the die decides how far the assault gets; every produced
    state must validate, and at least one seed must reach the partial-clear state
    (militia 0, barbarians > 0, no owner) -- the exact branch the original bug
    mishandled.
    """
    partial = 0
    invalid = 0
    for seed in range(40):
        pos = board()
        town = sorted(n for n, t in pos["grid"].items() if t["town"] is not None)[0]
        t = pos["grid"][town]
        t["owner"] = None
        t["armies"] = 0
        t["town"]["militia"] = 3
        t["barbarians"] = 6
        nb = [n for n in pc._neighbors_in(pos["grid"], town) if pos["grid"][n]["terrain"] != "capital"]
        src = nb[0]
        pos["grid"][src]["owner"] = "S"
        pos["grid"][src]["armies"] = 5
        pos["side"] = "S"
        out = pc.apply_move(pos, f"M {src} {town} 5", random.Random(seed))
        ok, why = validates(out)
        if not ok:
            invalid += 1
            if invalid == 1:
                print(f"   first invalid: seed {seed}: {why}")
        dst = out["grid"][town]
        if dst["owner"] is None and dst["town"]["militia"] == 0 and dst["barbarians"] > 0:
            partial += 1
    check("an assault that clears the militia but not the barbarians stays valid", invalid == 0,
          f"{invalid}/40 invalid")
    check("at least one seed reached the militia-cleared / barbarians-holding state", partial > 0,
          f"{partial}/40 reached it")


def scenario_growth():
    """(b) an occupied town does not grow; a free one does."""
    pos = board()
    towns = sorted(n for n, t in pos["grid"].items() if t["town"] is not None)
    occ, free = towns[0], towns[1]
    pos["grid"][occ]["owner"] = None
    pos["grid"][occ]["armies"] = 0
    pos["grid"][occ]["town"]["militia"] = 0
    pos["grid"][occ]["barbarians"] = 2
    pos["grid"][free]["town"]["militia"] = 1
    pos["turn"] = 3
    before_occ = pos["grid"][occ]["town"]["militia"]
    before_free = pos["grid"][free]["town"]["militia"]
    pc._grow_towns(pos)
    check(
        "an occupied town does not grow militia",
        pos["grid"][occ]["town"]["militia"] == before_occ,
        f"{before_occ} -> {pos['grid'][occ]['town']['militia']}",
    )
    check(
        "a free town still grows militia",
        pos["grid"][free]["town"]["militia"] == before_free + 1,
        f"{before_free} -> {pos['grid'][free]['town']['militia']}",
    )
    ok, why = validates(pos)
    check("the grown board validates", ok, why)


def scenario_barbarian_attack_on_neutral_town():
    """(c) barbarians that do not wipe a neutral town's militia leave no armies on it."""
    hits = 0
    owners_bad = 0
    for seed in range(60):
        pos = board()
        town = sorted(n for n, t in pos["grid"].items() if t["town"] is not None)[0]
        t = pos["grid"][town]
        t["owner"] = None
        t["armies"] = 0
        t["town"]["militia"] = 3
        nb = [n for n in pc._neighbors_in(pos["grid"], town) if pos["grid"][n]["terrain"] != "capital"]
        src = nb[0]
        pos["grid"][src]["barbarians"] = 2
        pos["grid"][src]["camp"] = True
        pc._barbarians_attack(pos, src, town, random.Random(seed))
        ok, why = validates(pos)
        if not ok:
            owners_bad += 1
            if owners_bad == 1:
                print(f"   first invalid: seed {seed}: {why}")
        hits += 1 if pos["grid"][town]["barbarians"] > 0 else 0
    check(
        "a barbarian attack on a neutral militia town never leaves armies on it",
        owners_bad == 0,
        f"{owners_bad}/60 invalid",
    )


def main():
    scenario_assault_on_occupied_town()
    scenario_weak_attacker()
    scenario_partial_clear()
    scenario_growth()
    scenario_barbarian_attack_on_neutral_town()
    print(f"\nproof_wedge failures: {len(FAILS)}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
