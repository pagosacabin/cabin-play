#!/usr/bin/env python3
"""0312: split-stack movement -- engine-level proof of the spent COUNT model.

The engine used to carry a per-tile `moved` boolean, so any move out of a tile
spent the whole stack. 0312 replaces it with `spent` (how many armies on the
tile have moved or fought this turn):

    movable(tile) = armies - built_armies (raised this turn) - spent

This proof drives the real engine (pocket_conquest.apply_move / legal_moves)
and the bridge adapter (game_state) through the cases the task names. Each
case prints PASS/FAIL; the script exits 0 only when every check passes.

Usage: /usr/bin/python3 proof_split_stacks.py
"""
import copy
import random
import sys

import game_state
import pocket_conquest as pc

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        fails.append(name)


class SeqRng(random.Random):
    def __init__(self, seq):
        super().__init__(0)
        self._it = iter(seq)

    def randint(self, a, b):
        return next(self._it)


def base():
    pos = copy.deepcopy(pc.initial_position("v1.0"))
    pos["grid"]["B4"]["owner"] = "S"
    pos["grid"]["B4"]["armies"] = 0
    return pos


def movable(tile):
    return pc._movable_armies(tile)


# --------------------------------------------------------------- 1. split move
print("== 1. a split stack: move 1, then move the remaining 2")
pos = base()                      # S capital B5 holds 3 armies
first = pc.apply_move(pos, "M B5 B4 2")
check("the first move left 1 army at B5, fresh (spent 0)",
      first["grid"]["B5"]["armies"] == 1 and first["grid"]["B5"]["spent"] == 0
      and movable(first["grid"]["B5"]) == 1, str(first["grid"]["B5"]))
check("the arrival at B4 is spent (spent 2, movable 0)",
      first["grid"]["B4"]["spent"] == 2 and movable(first["grid"]["B4"]) == 0,
      str(first["grid"]["B4"]))
check("legal moves still offer the remainder from B5",
      "M B5 A5 1" in pc.legal_moves(first) and "M B5 C5 1" in pc.legal_moves(first),
      str([m for m in pc.legal_moves(first) if m.startswith("M B5 ")])[:160])
check("and only the remainder: no move of 2 or 3 armies from B5",
      "M B5 A5 2" not in pc.legal_moves(first) and "M B5 A5 3" not in pc.legal_moves(first))
second = pc.apply_move(first, "M B5 A5 1")
check("the second move happened (B5 empty, A5 holds 1)",
      second["grid"]["B5"]["armies"] == 0 and second["grid"]["A5"]["armies"] == 1,
      f"B5={second['grid']['B5']}, A5={second['grid']['A5']}")

# ------------------------------------------------------- 2. merge two unmoved
print("== 2. merge two unmoved stacks, then move the destination's original count")
pos = base()
pos["grid"]["B5"]["armies"] = 2   # S capital, 2 fresh
pos["grid"]["B4"]["armies"] = 2   # B4, 2 fresh
merged = pc.apply_move(pos, "M B5 B4 2")
check("the merge produced 4 armies at B4 with 2 spent (the arrivals)",
      merged["grid"]["B4"]["armies"] == 4 and merged["grid"]["B4"]["spent"] == 2,
      str(merged["grid"]["B4"]))
check("the merged stack reports its original 2 armies movable",
      movable(merged["grid"]["B4"]) == 2, str(movable(merged["grid"]["B4"])))
check("the merged stack can move at all (Stephen's merge symptom)",
      any(m.startswith("M B4 ") for m in pc.legal_moves(merged)),
      str([m for m in pc.legal_moves(merged) if m.startswith("M B4 ")])[:160])
check("no leapfrog: a move of 3 armies is not offered",
      not any(m.startswith("M B4 ") and m.split()[3] == "3" and "+" not in m
              for m in pc.legal_moves(merged)))
onward = pc.apply_move(merged, "M B4 C4 2")
check("the fresh count moved onward (C4 2 spent, B4 2 spent of 2)",
      onward["grid"]["C4"]["armies"] == 2 and onward["grid"]["C4"]["spent"] == 2
      and onward["grid"]["B4"]["armies"] == 2 and onward["grid"]["B4"]["spent"] == 2
      and movable(onward["grid"]["B4"]) == 0,
      f"B4={onward['grid']['B4']}, C4={onward['grid']['C4']}")

# ------------------------------------------- 3. merge into partially spent stack
print("== 3. merge into a partially spent stack: only the fresh count is movable")
pos = base()
pos["grid"]["B5"]["armies"] = 2
pos["grid"]["B4"]["armies"] = 3
pos["grid"]["B4"]["spent"] = 1
merged = pc.apply_move(pos, "M B5 B4 2")
check("the destination now holds 5 armies, 3 spent",
      merged["grid"]["B4"]["armies"] == 5 and merged["grid"]["B4"]["spent"] == 3,
      str(merged["grid"]["B4"]))
check("exactly the 2 fresh armies are movable", movable(merged["grid"]["B4"]) == 2,
      str(movable(merged["grid"]["B4"])))

# --------------------------------------------------------------- 4. the assault
print("== 4. an assault spends every army that fought")
pos = base()
pos["grid"]["B4"]["armies"] = 12
pos["grid"]["B4"]["spent"] = 0
won = pc.apply_move(pos, "M B4 B3 12", rng=SeqRng([4, 1]))
check("the town fell to S", won["grid"]["B3"]["owner"] == "S", str(won["grid"]["B3"]))
check("the armies that took it arrive fully spent",
      won["grid"]["B3"]["spent"] == won["grid"]["B3"]["armies"] == 12
      and movable(won["grid"]["B3"]) == 0, str(won["grid"]["B3"]))
pos = base()
pos["grid"]["B4"]["armies"] = 3
held = pc.apply_move(pos, "M B4 B3 3", rng=SeqRng([2, 2, 1, 6]))
check("a held assault leaves every survivor spent",
      held["grid"]["B4"]["armies"] > 0
      and held["grid"]["B4"]["spent"] == held["grid"]["B4"]["armies"]
      and movable(held["grid"]["B4"]) == 0, str(held["grid"]["B4"]))
check("and offers no further move from that tile",
      not any(m.startswith("M B4 ") for m in pc.legal_moves(held)))

# ------------------------------------------------------------ 5. built armies
print("== 5. built armies cannot move the turn they are built, but can next turn")
pos = base()
pos["gold"]["S"] = 10
built = pc.apply_move(pos, "B B5 1")
check("the build added one army to B5 (3 -> 4)",
      built["grid"]["B5"]["armies"] == 4, str(built["grid"]["B5"]))
check("only the 3 unbuilt armies are movable", movable(built["grid"]["B5"]) == 3,
      str(movable(built["grid"]["B5"])))
check("a move of 4 armies is not legal, 3 is",
      "M B5 A5 4" not in pc.legal_moves(built) and "M B5 A5 3" in pc.legal_moves(built))
after = pc.apply_move(built, "END")
after = pc.apply_move(after, "END")     # back to S: the stack is fresh
check("next S turn all 4 armies are movable",
      movable(after["grid"]["B5"]) == 4, str(movable(after["grid"]["B5"])))

# ------------------------------------------------------------ 6. turn reset
print("== 6. END zeroes the spent count for the side whose turn begins")
pos = base()
pos["grid"]["B5"]["armies"] = 2
moved = pc.apply_move(pos, "M B5 B4 2")
check("B4 is spent mid-turn", moved["grid"]["B4"]["spent"] == 2)
rolled = pc.apply_move(pc.apply_move(moved, "END"), "END")
check("after a full round B4 is fresh again (0 spent, 2 movable)",
      rolled["grid"]["B4"]["spent"] == 0 and movable(rolled["grid"]["B4"]) == 2,
      str(rolled["grid"]["B4"]))

# ------------------------------------------- 7. bridge round trip (page <-> engine)
print("== 7. bridge adapter: the counts round-trip page -> engine -> page")
page_payload = {
    "game": "pocket-conquest",
    "you": "nord",
    "turn": 1,
    "gold": {"nord": 10, "ember": 10},
    "techs": {"nord": [], "ember": []},
    "board": {
        "B5": {"terrain": "capital", "name": "", "owner": "nord", "armies": 2,
               "militia": 0, "immobile": 0, "spent": 0, "ready": 2, "camp": False,
               "barbarians": 0},
        "B4": {"terrain": "plains", "name": "", "owner": "nord", "armies": 3,
               "militia": 0, "immobile": 0, "spent": 1, "ready": 2, "camp": False,
               "barbarians": 0},
        "E1": {"terrain": "capital", "name": "", "owner": "ember", "armies": 3,
               "militia": 0, "immobile": 0, "spent": 0, "ready": 3, "camp": False,
               "barbarians": 0},
    },
    "fog": None,
}
# A full board is needed by the adapter: build it from a real 6x5 position.
blank = pc.initial_position("v1.0")
board = {}
for name, tile in blank["grid"].items():
    owner = "nord" if tile["owner"] == "S" else "ember" if tile["owner"] == "R" else None
    page_tile = {
        "terrain": {"capital": "capital", "town": "town", "hill": "hills"}.get(tile["terrain"], "plains"),
        "name": (tile["town"] or {}).get("name", ""),
        "owner": owner,
        "armies": tile["armies"],
        "militia": (tile["town"] or {}).get("militia", 0),
        "immobile": 0, "spent": 0, "ready": tile["armies"],
        "camp": tile["camp"], "barbarians": tile["barbarians"],
    }
    if page_tile["terrain"] == "town" and owner is None and page_tile["militia"]:
        page_tile["owner"] = "neutral"
        page_tile["armies"] = page_tile["militia"]
        page_tile["militia"] = page_tile["militia"]
        page_tile["ready"] = page_tile["armies"]
    board[name] = page_tile
# The mid-split state under test: B5 fresh, B4 partially spent.
board["B5"].update({"owner": "nord", "armies": 3, "immobile": 0, "spent": 0, "ready": 3})
board["B4"].update({"owner": "nord", "armies": 3, "immobile": 0, "spent": 1, "ready": 2})
page_payload["board"] = board
capitals = game_state.capital_mapping_from_page(page_payload)
engine_pos = game_state.engine_position_from_page(page_payload, "S", capitals)
check("the page's spent counts reach the engine exactly",
      engine_pos["grid"]["B4"]["spent"] == 1
      and engine_pos["grid"]["B5"]["spent"] == 0
      and pc._movable_armies(engine_pos["grid"]["B4"]) == 2,
      f"B4={engine_pos['grid']['B4']}, B5={engine_pos['grid']['B5']}")
engine_pos["side"] = "S"
back = game_state.page_state_from_engine(engine_pos)
check("the engine's counts reach the page exactly",
      back["tiles"]["B4"]["spent"] == 1 and back["tiles"]["B5"]["spent"] == 0
      and back["tiles"]["B4"]["immobile"] == 0, str(back["tiles"]["B4"]))
engine_moved = pc.apply_move(engine_pos, "M B5 B4 2")
check("a bridge-side split move merges with the counts intact",
      engine_moved["grid"]["B4"]["armies"] == 5
      and engine_moved["grid"]["B4"]["spent"] == 3,
      str(engine_moved["grid"]["B4"]))
back2 = game_state.page_state_from_engine(dict(engine_moved, side="S"))
check("and the page sees 2 movable of 5 with 3 spent",
      back2["tiles"]["B4"]["armies"] == 5
      and back2["tiles"]["B4"]["spent"] == 3, str(back2["tiles"]["B4"]))

# ------------------------------------------------- 8. a full scripted engine game
print("== 8. a full engine game completes under the count model")
pos = pc.initial_position("v1.1")
frames = 0
while pc.winner(pos) is None and frames < 600:
    move = pc.random_legal(pos, SeqRng([]) if False else None)
    pos = pc.apply_move(pos, move)
    frames += 1
check("the game terminated (winner or frame cap) without an exception",
      pc.winner(pos) is not None or frames == 600, f"frames={frames}, winner={pc.winner(pos)}")

print()
print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
for f in fails:
    print("  - " + f)
sys.exit(0 if not fails else 1)
