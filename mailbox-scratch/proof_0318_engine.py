#!/usr/bin/env python3
"""0318 regression proof — ENGINE half.

Co-occupied town (militia 2 + barbarians 2), strong and weak attackers.
Invariants required by the task:
  * the tile is captured only when both groups are cleared;
  * no owned tile ever carries barbarians;
  * normalise_position accepts every outcome.

Run from pocket-conquest-bridge/:  python3 .../proof_0318_engine.py
"""
import sys

import pocket_conquest as pc

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""))
    if not cond:
        fails.append(name)


def cooccupied():
    pos = pc.initial_position()
    c5 = pos["grid"]["C5"]
    c5["barbarians"] = 2
    c5["town"] = {"name": c5["town"]["name"], "militia": 2}
    c5["owner"] = None
    c5["armies"] = 0
    # a nord stack next door, fresh
    pos["grid"]["B5"].update({"owner": "S", "armies": 20, "built_armies": 0,
                              "spent": 0, "moved": False})
    return pos


print("== setup")
pos = cooccupied()
c5 = pos["grid"]["C5"]
check("co-occupied tile is a town with militia 2 and barbarians 2",
      c5["town"]["militia"] == 2 and c5["barbarians"] == 2,
      "militia %s barbarians %s" % (c5["town"]["militia"], c5["barbarians"]))

print()
print("== strong attacker (20) x 300 seeded runs")
captures = 0
bad = []
for seed in range(300):
    p = cooccupied()
    out = pc.apply_move(p, "M B5 C5 20", rng=__import__("random").Random(seed))
    t = out["grid"]["C5"]
    if t["owner"] == "S":
        captures += 1
        if t["barbarians"] != 0 or (t.get("town") and t["town"]["militia"] != 0):
            bad.append((seed, t["barbarians"], t.get("town")))
    # no owned tile carries barbarians, ever
    for name, tile in out["grid"].items():
        if tile["owner"] is not None and tile.get("barbarians", 0) > 0:
            bad.append((seed, name, "owned tile with barbarians"))
    pc.normalise_position(out)  # must accept every outcome
check("every capture cleared both groups and no owned tile carried barbarians",
      not bad, "%d captures in 300 runs; %d violations" % (captures, len(bad)))
check("a strong attacker captures in most runs", captures > 200, "%d/300" % captures)

print()
print("== weak attacker (1) x 300 seeded runs")
weak_caps = 0
weak_bad = []
for seed in range(300):
    p = cooccupied()
    out = pc.apply_move(p, "M B5 C5 1", rng=__import__("random").Random(seed))
    t = out["grid"]["C5"]
    if t["owner"] == "S":
        weak_caps += 1
        if t["barbarians"] != 0 or (t.get("town") and t["town"]["militia"] != 0):
            weak_bad.append((seed, t["barbarians"], t.get("town")))
    for name, tile in out["grid"].items():
        if tile["owner"] is not None and tile.get("barbarians", 0) > 0:
            weak_bad.append((seed, name))
    pc.normalise_position(out)
# A 1-army attacker can still win a run of lucky rounds under the margin rule
# (measured 3/300); what matters is that a capture always clears both groups.
check("every weak-attacker capture cleared both groups", not weak_bad,
      "%d captures in 300 runs; %d violations" % (weak_caps, len(weak_bad)))

print()
print("== the occupied town does not grow militia in the engine")
p = cooccupied()
# engine growth happens at turn start; advance two full turns and watch the tile
grown = []
for turn in range(1, 4):
    p = pc.apply_move(p, "END")
    grown.append(p["grid"]["C5"]["town"]["militia"])
# starts at 2; a growing town would be 3/4/4 by turn 3, the occupied one stays put
check("engine growth leaves an occupied town's militia unchanged", grown == [2, 2, 2], str(grown))

print()
print("RESULT: " + ("ALL PASS" if not fails else "%d FAILURES" % len(fails)))
sys.exit(1 if fails else 0)
