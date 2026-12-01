#!/usr/bin/env python3
"""Balance-study simulation harness for Pocket Conquest v1.1 (task 0302).

Runs randomised matches on the RULES ENGINE (`pocket_conquest.py`) — not the
page — so every move is validated by the same code the bridge serves.

What it does
------------
* Builds randomised v1.1 boards with the page's own placement rules
  (`randomLayout`, `placeTreasures`, `placeCamps` in pocket-conquest-page/
  index.html): capitals one in rows 1-2 and one in rows 6-7, Manhattan >= 5,
  never on a hill; four towns on plains; 3-4 treasures on plains >= 2 from any
  capital or town; three camps >= 3 from both capitals and >= 2 apart.
* Plays every personality against every other, on both seats: each board is
  played once as generated and once rotated 180 degrees, which swaps the two
  starting positions while keeping move order (S first) fixed. Comparing the
  two halves is what separates "moves first" from "the north half is better".
* Runs a second condition with the Ember seat starting on +5 gold, the outside
  measurement's proposed handicap.
* Records telemetry per setup: wins, duration, combat losses, town ownership,
  tech adoption, treasure claims, and games that hit the turn bound (stalemates)
  or raised an engine exception (wedged) — counted separately, never dropped.

Personalities
-------------
  baseline  the page's built-in computer strategy (aiTakeTurn), ported
  rush      build every turn, drive at the enemy capital, attack only at 2x
  turtle    hold towns and the capital, attack only at 2.5x
  tech      research whenever affordable, then play the baseline line
  treasure  detour to any reachable treasure, then play the baseline line

Fog: each personality decides from `pc.view_for(position, side)` — its own
masked view — and every chosen move is re-validated against the true position
before it is applied, so a bot can be surprised by a hidden stack exactly as a
player can. Bots are otherwise deterministic given their RNG seed.

Usage
-----
    python3 balance_study.py --boards 25 --seed 302 --out results/

Outputs `results.json` (every match row) and `report.md` (the tables this
task's reply quotes).
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import statistics
import sys
from collections import Counter, defaultdict

import pocket_conquest as pc

COLS = "ABCDEFG"
ROWS = "1234567"
HILLS = set(pc.BOARDS["v1.1"]["hills"])
CAMP_COUNT = pc.BARBARIAN_CAMPS
CAMP_ARMIES = pc.BARBARIAN_ARMIES
TREASURE_KINDS = ("gold", "armies", "relic")
PERSONALITIES = ("baseline", "rush", "turtle", "tech", "treasure")

ARMY_COST = pc.BUILD_COST
TURN_BOUND = 60  # a match still running at turn 60 is a stalemate
MAX_ACTIONS_PER_TURN = 60


def manhattan(a: str, b: str) -> int:
    return abs(COLS.index(a[0]) - COLS.index(b[0])) + abs(int(a[1:]) - int(b[1:]))


def all_tiles() -> list[str]:
    return [f"{c}{r}" for r in ROWS for c in COLS]


# --------------------------------------------------------------------------
# Board generation (ports of the page's randomLayout / placeTreasures /
# placeCamps, which are the authority for v1.1 placement)
# --------------------------------------------------------------------------

def random_layout(rng: random.Random) -> dict:
    """Port of index.html randomLayout() for the 7x7 shape."""
    top, bottom, plains_all = [], [], []
    for r in ROWS:
        for c in COLS:
            tile = f"{c}{r}"
            plains_all.append(tile)
            if tile in HILLS:
                continue
            if int(r) <= 2:
                top.append(tile)
            if int(r) >= 6:
                bottom.append(tile)

    sides = ["S", "R"]
    rng.shuffle(sides)
    top_side, bottom_side = sides

    capitals = None
    for _ in range(500):
        tp = rng.choice(top)
        bp = rng.choice(bottom)
        if manhattan(tp, bp) >= 5:
            capitals = {top_side: tp, bottom_side: bp}
            break
    if capitals is None:
        for tp in rng.sample(top, len(top)):
            for bp in rng.sample(bottom, len(bottom)):
                if manhattan(tp, bp) >= 5:
                    capitals = {top_side: tp, bottom_side: bp}
                    break
            if capitals:
                break
    if capitals is None:  # pragma: no cover - the fixed board always qualifies
        raise RuntimeError("no capital pair found")

    used = set(capitals.values())
    plains = [t for t in plains_all if t not in HILLS and t not in used]
    rng.shuffle(plains)
    town_defs = [("Northford", 1), ("Crossroads", 2), ("Southmere", 1), ("Millbrook", 1)]
    rng.shuffle(town_defs)
    towns = {plains[i]: {"name": town_defs[i][0], "militia": town_defs[i][1]} for i in range(4)}
    return {"capitals": capitals, "towns": towns}


def place_treasures(tiles: dict, layout: dict, rng: random.Random) -> None:
    """Port of index.html placeTreasures()."""
    strongholds = list(layout["capitals"].values()) + list(layout["towns"])
    eligible = [
        name for name, t in tiles.items()
        if t["terrain"] == "plain" and t["owner"] is None
        and all(manhattan(name, s) >= 2 for s in strongholds)
    ]
    rng.shuffle(eligible)
    base = 3  # 7x7
    count = min(len(eligible), base + (1 if rng.random() < 0.5 else 0))
    for name in eligible[:count]:
        kind = rng.choice(TREASURE_KINDS)
        tiles[name]["treasure"] = {
            "kind": kind,
            "bonus": rng.choice(("attack", "defense")) if kind == "relic" else None,
        }


def place_camps(tiles: dict, layout: dict, rng: random.Random) -> None:
    """Port of index.html placeCamps()."""
    caps = list(layout["capitals"].values())
    eligible = [
        name for name, t in tiles.items()
        if t["terrain"] == "plain" and not t.get("treasure")
        and all(manhattan(c, name) >= 3 for c in caps)
    ]
    rng.shuffle(eligible)
    chosen: list[str] = []
    for name in eligible:
        if len(chosen) >= CAMP_COUNT:
            break
        if any(manhattan(c, name) < 2 for c in chosen):
            continue
        chosen.append(name)
    for name in chosen:
        tiles[name]["camp"] = True
        tiles[name]["barbarians"] = CAMP_ARMIES


def build_position(layout: dict, rng: random.Random, ember_bonus: int = 0) -> dict:
    """A fresh v1.1 position on `layout`, mirroring the page's newState()."""
    capital_of = {side: tile for side, tile in layout["capitals"].items()}
    tiles: dict[str, dict] = {}
    for name in all_tiles():
        tiles[name] = {
            "terrain": "hill" if name in HILLS else "plain",
            "owner": None,
            "town": None,
            "capital": None,
            "armies": 0,
            "moved": False,
            "built_armies": 0,
            "treasure": None,
            "camp": False,
            "barbarians": 0,
        }
    for side, tile in capital_of.items():
        tiles[tile].update({"terrain": "capital", "owner": side, "capital": side, "armies": 3})
    for tile, town in layout["towns"].items():
        tiles[tile].update({"terrain": "town", "owner": None, "town": dict(town), "armies": 0})
    place_treasures(tiles, layout, rng)
    place_camps(tiles, layout, rng)

    reveal = set()
    for tile in capital_of.values():
        reveal.add(tile)
        reveal.update(pc._neighbors_in(tiles, tile))

    raw = {
        "side": "S",
        "turn": 1,
        "gold": {"S": 10, "R": 10 + ember_bonus},
        "grid": tiles,
        "fog": {"S": sorted(reveal), "R": sorted(reveal)},
    }
    pos = pc.normalise_position(raw)
    return pos


def rotate_layout(layout: dict) -> dict:
    """Rotate every square on the 7x7 board 180 degrees (a1 <-> g7)."""

    def rot(name: str) -> str:
        return f"{COLS[6 - COLS.index(name[0])]}{8 - int(name[1])}"

    return {
        "capitals": {side: rot(tile) for side, tile in layout["capitals"].items()},
        "towns": {rot(tile): dict(town) for tile, town in layout["towns"].items()},
    }


def build_position_from_layout(layout: dict, rng: random.Random, ember_bonus: int) -> dict:
    return build_position(layout, rng, ember_bonus)


# --------------------------------------------------------------------------
# Bot helpers
# --------------------------------------------------------------------------

def movable(tile: dict) -> int:
    return pc._movable_armies(tile)


def defense_of(tile: dict) -> int:
    """The page's defenseOf(): armies + militia, +1 on a hill."""
    value = tile.get("armies", 0)
    town = tile.get("town")
    if isinstance(town, dict):
        value += town.get("militia", 0)
    if tile.get("terrain") == "hill":
        value += 1
    return value


def neighbors(grid: dict, name: str) -> list[str]:
    return pc._neighbors_in(grid, name)


def own_sites(grid: dict, side: str) -> list[str]:
    return [
        name for name, t in grid.items()
        if t["owner"] == side and t["terrain"] in ("capital", "town")
    ]


def enemy_capital(grid: dict, side: str) -> str | None:
    for name, t in grid.items():
        if t["terrain"] == "capital" and t["capital"] not in (None, side):
            return name
    return None


def try_apply(position: dict, move: str, rng: random.Random) -> tuple[dict, str, bool]:
    """Apply `move` if the TRUE position allows it, else a random legal one.

    Returns (new_position, move_applied, fell_back).
    """
    if pc.is_legal(position, move):
        return pc.apply_move(position, move, rng), move, False
    fallback = pc.random_legal(position, rng)
    return pc.apply_move(position, fallback, rng), fallback, True


def attack_option(view: dict, side: str, name: str, threshold: float) -> tuple[str, int, str | None] | None:
    """Best adjacent attack target for the stack on `name`, if strong enough."""
    grid = view["grid"]
    tile = grid[name]
    mine = movable(tile)
    best = None
    for n in neighbors(grid, name):
        target = grid[n]
        if not pc._is_attack_target(target, side):
            continue
        support, support_tile = 0, None
        for m in neighbors(grid, n):
            if m == name:
                continue
            other = grid[m]
            if other["owner"] == side and movable(other) > support:
                support, support_tile = movable(other), m
        if mine + support > defense_of(target) * threshold:
            margin = mine + support - defense_of(target)
            if best is None or margin > best[0]:
                best = (margin, n, support_tile)
    if best is None:
        return None
    return best[1], mine, best[2]


def step_toward(grid: dict, start: str, goal: str, side: str, *, avoid_attack: bool = True) -> str | None:
    """The neighbour that most reduces the Manhattan distance to `goal`."""
    best, best_score = None, None
    for n in neighbors(grid, start):
        tile = grid[n]
        if avoid_attack and pc._is_attack_target(tile, side):
            continue
        score = manhattan(n, goal) * 10 + (3 if tile["owner"] == side else 0) + (0 if tile["owner"] else 1)
        if best_score is None or score < best_score:
            best, best_score = n, score
    return best


def spend_gold(position: dict, side: str, view: dict, rng: random.Random, prefer: str) -> dict:
    """Build armies one at a time; `prefer` = 'front' or 'towns'."""
    grid = view["grid"]
    for _ in range(20):
        if position["gold"][side] < ARMY_COST:
            break
        sites = own_sites(grid, side)
        if not sites:
            break
        goal = enemy_capital(grid, side)
        if prefer == "front" and goal:
            sites.sort(key=lambda s: manhattan(s, goal))
        else:
            sites.sort(key=lambda s: (0 if grid[s]["terrain"] == "town" else 1, -manhattan(s, goal or s)))
        position = pc.apply_move(position, f"B {sites[0]} 1", rng)
    return position


def maybe_research(position: dict, side: str, order: tuple[str, ...], rng: random.Random) -> dict:
    for tech in order:
        ok, _ = pc.can_research(position, side, tech)
        if ok:
            return pc.apply_move(position, f"T {tech}", rng)
    return position


# --------------------------------------------------------------------------
# Personalities — each returns a move string for the side to move, or 'END'
# --------------------------------------------------------------------------

def fast_view(position: dict, side: str) -> dict:
    """A read-only fog view for the bots.

    Same masking rule as `pc.view_for`, without its deepcopy: revealed tiles are
    shared by reference (the bots never mutate tiles), hidden ones get a masked
    copy. Replaces ~13 s of deepcopy per 1 000 actions.
    """
    grid = position["grid"]
    seen = pc.revealed_tiles(position, side)
    masked = {}
    for name, tile in grid.items():
        if name in seen:
            masked[name] = tile
            continue
        hidden = dict(tile)
        terrain = tile["terrain"]
        keep = "hill" if terrain == "hill" else "capital" if terrain == "capital" else "plain"
        hidden.update({
            "terrain": keep,
            "owner": None,
            "town": None,
            "capital": tile["capital"] if keep == "capital" else None,
            "armies": 0,
            "moved": False,
            "built": False,
            "built_armies": 0,
            "treasure": None,
            "camp": False,
            "barbarians": 0,
        })
        masked[name] = hidden
    return {"grid": masked, "gold": position["gold"], "side": side, "turn": position["turn"]}


def bot_baseline(position: dict, side: str, view: dict, rng: random.Random) -> str:
    """The page's aiTakeTurn(): research the paying techs, spend down at the
    stronghold nearest the enemy capital, then attack where stronger and
    otherwise funnel toward the enemy capital."""
    order = ("banking", "logistics", "smithing", "fortification")
    for tech in order:
        ok, _ = pc.can_research(position, side, tech)
        if ok:
            return f"T {tech}"

    if position["gold"][side] >= ARMY_COST:
        sites = own_sites(view["grid"], side)
        if sites:
            goal = enemy_capital(view["grid"], side)
            sites.sort(key=lambda s: manhattan(s, goal) if goal else 0)
            return f"B {sites[0]} 1"

    grid = view["grid"]
    stacks = sorted(
        (n for n, t in grid.items() if t["owner"] == side and movable(t) > 0),
        key=lambda n: -grid[n]["armies"],
    )
    for name in stacks:
        option = attack_option(view, side, name, 1.0)
        if option:
            target, count, support = option
            return f"M {name} {target} {count}" + (f" + {support} {movable(grid[support])}" if support else "")
        goal = enemy_capital(grid, side)
        if not goal:
            continue
        dest = step_toward(grid, name, goal, side)
        if dest and manhattan(dest, goal) < manhattan(name, goal):
            return f"M {name} {dest} {movable(grid[name])}"
    return "END"


def bot_rush(position: dict, side: str, view: dict, rng: random.Random) -> str:
    """Build every turn, drive at the enemy capital, attack only at 2x."""
    if position["gold"][side] >= ARMY_COST:
        sites = own_sites(view["grid"], side)
        goal = enemy_capital(view["grid"], side)
        if sites:
            sites.sort(key=lambda s: manhattan(s, goal) if goal else 0)
            return f"B {sites[0]} 1"
    grid = view["grid"]
    goal = enemy_capital(grid, side)
    stacks = sorted(
        (n for n, t in grid.items() if t["owner"] == side and movable(t) > 0),
        key=lambda n: -grid[n]["armies"],
    )
    for name in stacks:
        option = attack_option(view, side, name, 2.0)
        if option:
            target, count, support = option
            return f"M {name} {target} {count}" + (f" + {support} {movable(grid[support])}" if support else "")
        if not goal:
            continue
        dest = step_toward(grid, name, goal, side)
        if dest and manhattan(dest, goal) < manhattan(name, goal):
            return f"M {name} {dest} {movable(grid[name])}"
    # A stack already adjacent to the capital with no 2x edge still sits tight.
    return "END"


def bot_turtle(position: dict, side: str, view: dict, rng: random.Random) -> str:
    """Hold the capital and every owned town; attack only at 2.5x, and only
    venture out when no own stronghold is under threat."""
    grid = view["grid"]
    enemy = pc._other_side(side)
    strongholds = own_sites(grid, side)

    def threats() -> list[str]:
        out = []
        for name in strongholds:
            for n in neighbors(grid, name):
                t = grid[n]
                if t["owner"] == enemy and t["armies"] > 0:
                    out.append(name)
                    break
                if t.get("barbarians", 0) > 0:
                    out.append(name)
                    break
        return out

    if position["gold"][side] >= ARMY_COST and strongholds:
        threatened = threats()
        if threatened:
            strongholds.sort(key=lambda s: (0 if s in threatened else 1, -defense_of(grid[s])))
        else:
            goal = enemy_capital(grid, side)
            strongholds.sort(key=lambda s: manhattan(s, goal) if goal else 0)
        return f"B {strongholds[0]} 1"

    stacks = sorted(
        (n for n, t in grid.items() if t["owner"] == side and movable(t) > 0),
        key=lambda n: -grid[n]["armies"],
    )
    for name in stacks:
        option = attack_option(view, side, name, 2.5)
        if option:
            target, count, support = option
            return f"M {name} {target} {count}" + (f" + {support} {movable(grid[support])}" if support else "")

    threatened = threats()
    goal = enemy_capital(grid, side)
    for name in stacks:
        # Reinforce a threatened stronghold; otherwise sit still until the enemy
        # capital is genuinely exposed (nothing of ours is threatened).
        target_set = threatened
        if target_set:
            target_set = sorted(target_set, key=lambda s: manhattan(s, name))
            dest = step_toward(grid, name, target_set[0], side, avoid_attack=False)
            if dest and (grid[dest]["owner"] == side or manhattan(dest, target_set[0]) < manhattan(name, target_set[0])):
                return f"M {name} {dest} {movable(grid[name])}"
        elif goal and movable(grid[name]) >= 3 * max(1, defense_of(grid[goal])) and manhattan(name, goal) <= 3:
            dest = step_toward(grid, name, goal, side)
            if dest and manhattan(dest, goal) < manhattan(name, goal):
                return f"M {name} {dest} {movable(grid[name])}"
    return "END"


def bot_tech(position: dict, side: str, view: dict, rng: random.Random) -> str:
    """Research anything affordable (cheapest first), then play the baseline line."""
    for tech in sorted(pc.TECH_NAMES, key=lambda t: pc.TECH_COST[t]):
        ok, _ = pc.can_research(position, side, tech)
        if ok:
            return f"T {tech}"
    return bot_baseline(position, side, view, rng)


def bot_treasure(position: dict, side: str, view: dict, rng: random.Random) -> str:
    """Detour to any visible treasure a stack can reach, then play the baseline line."""
    grid = view["grid"]
    special = bot_baseline_research_and_build(position, side, view)
    if special:
        return special
    treasures = [n for n, t in grid.items() if t.get("treasure")]
    stacks = sorted(
        (n for n, t in grid.items() if t["owner"] == side and movable(t) > 0),
        key=lambda n: -grid[n]["armies"],
    )
    for name in stacks:
        option = attack_option(view, side, name, 1.0)
        if option:
            target, count, support = option
            return f"M {name} {target} {count}" + (f" + {support} {movable(grid[support])}" if support else "")
        candidates = [t for t in treasures if manhattan(t, name) <= 2]
        candidates.sort(key=lambda t: manhattan(t, name))
        for goal in candidates:
            if grid[goal]["owner"] == side:
                continue
            dest = step_toward(grid, name, goal, side)
            if dest and manhattan(dest, goal) < manhattan(name, goal):
                return f"M {name} {dest} {movable(grid[name])}"
    return bot_baseline_moves(position, side, view)


def bot_baseline_research_and_build(position: dict, side: str, view: dict) -> str | None:
    for tech in ("banking", "logistics", "smithing", "fortification"):
        ok, _ = pc.can_research(position, side, tech)
        if ok:
            return f"T {tech}"
    if position["gold"][side] >= ARMY_COST:
        sites = own_sites(view["grid"], side)
        if sites:
            goal = enemy_capital(view["grid"], side)
            sites.sort(key=lambda s: manhattan(s, goal) if goal else 0)
            return f"B {sites[0]} 1"
    return None


def bot_baseline_moves(position: dict, side: str, view: dict) -> str:
    grid = view["grid"]
    stacks = sorted(
        (n for n, t in grid.items() if t["owner"] == side and movable(t) > 0),
        key=lambda n: -grid[n]["armies"],
    )
    for name in stacks:
        goal = enemy_capital(grid, side)
        if not goal:
            continue
        dest = step_toward(grid, name, goal, side)
        if dest and manhattan(dest, goal) < manhattan(name, goal):
            return f"M {name} {dest} {movable(grid[name])}"
    return "END"


BOTS = {
    "baseline": bot_baseline,
    "rush": bot_rush,
    "turtle": bot_turtle,
    "tech": bot_tech,
    "treasure": bot_treasure,
}


# --------------------------------------------------------------------------
# One match
# --------------------------------------------------------------------------

def army_totals(grid: dict) -> dict[str, int]:
    totals = {"S": 0, "R": 0}
    for t in grid.values():
        if t["owner"] in totals:
            totals[t["owner"]] += t["armies"]
    return totals


def town_counts(grid: dict) -> dict[str, int]:
    counts = {"S": 0, "R": 0}
    for t in grid.values():
        if t["terrain"] == "town" and t["owner"] in counts:
            counts[t["owner"]] += 1
    return counts


def play_match(position: dict, bots: dict[str, str], seed: int) -> dict:
    rng = random.Random(seed)
    losses = {"S": 0, "R": 0}
    plies = 0
    actions = 0
    towns_over_time = {"5": None, "10": None, "15": None}
    techs = {"S": [], "R": []}
    treasures = {"S": Counter(), "R": Counter()}
    fell_back = 0
    wedged = None

    while True:
        side = position["side"]
        if position.get("winner"):
            break
        if position["turn"] > TURN_BOUND:
            break
        view = fast_view(position, side)
        turn_actions = 0
        while turn_actions < MAX_ACTIONS_PER_TURN:
            try:
                move = BOTS[bots[side]](position, side, view, rng)
            except Exception as exc:  # a bot fault is a harness fault, surface it
                wedged = f"bot {bots[side]}: {type(exc).__name__}: {exc}"
                break
            before_armies = army_totals(position["grid"])
            before_treasure = {
                n: dict(t["treasure"]) if t.get("treasure") else None
                for n, t in position["grid"].items()
            }
            try:
                new_position, applied, fell = try_apply(position, move, rng)
            except Exception as exc:
                wedged = f"engine {type(exc).__name__}: {exc} (move {move!r})"
                break
            if fell:
                fell_back += 1
            after_armies = army_totals(new_position["grid"])
            for s in ("S", "R"):
                losses[s] += max(0, before_armies[s] - after_armies[s])
            for n, prior in before_treasure.items():
                now = new_position["grid"][n].get("treasure")
                if prior and not now and new_position["grid"][n]["owner"] == side:
                    treasures[side][prior["kind"]] += 1
            position = new_position
            turn_actions += 1
            actions += 1
            if position.get("winner"):
                break
            if applied == "END":
                plies += 1
                break
            view = fast_view(position, side)
        if wedged:
            break
        if turn_actions >= MAX_ACTIONS_PER_TURN:
            # The bot never ended its turn: force END so the match can proceed.
            try:
                position = pc.apply_move(position, "END", rng)
            except Exception as exc:
                wedged = f"engine {type(exc).__name__}: {exc} (forced END)"
                break
        for mark in towns_over_time:
            if towns_over_time[mark] is None and position["turn"] >= int(mark):
                towns_over_time[mark] = town_counts(position["grid"])
        for s in ("S", "R"):
            for tech in position.get("techs", {}).get(s, []):
                if tech not in [t for t, _ in techs[s]]:
                    techs[s].append((tech, position["turn"]))

    final_towns = town_counts(position["grid"])
    return {
        "winner": position.get("winner"),
        "turns": position["turn"],
        "plies": plies,
        "actions": actions,
        "losses": losses,
        "towns_end": final_towns,
        "towns_over_time": towns_over_time,
        "techs": {s: [t for t, _ in techs[s]] for s in ("S", "R")},
        "tech_turns": {s: dict(techs[s]) for s in ("S", "R")},
        "treasures": {s: dict(treasures[s]) for s in ("S", "R")},
        "wandered": fell_back,
        "wedged": wedged,
        "stalemate": position.get("winner") is None and position["turn"] > TURN_BOUND,
    }


# --------------------------------------------------------------------------
# Study driver
# --------------------------------------------------------------------------

def run_study(boards: int, seed: int, ember_bonus_condition: bool = True) -> dict:
    rows = []
    for i in range(boards):
        rng = random.Random(seed * 100000 + i)
        layout = random_layout(rng)
        rotated = rotate_layout(layout)
        ember_bonus = 5 if (ember_bonus_condition and i % 2 == 1) else 0
        conditions = [("as-generated", layout, 0)]
        if ember_bonus_condition:
            conditions.append(("ember+5", layout, 5))
        for condition, cond_layout, bonus in conditions:
            for a_idx, a in enumerate(PERSONALITIES):
                for b in PERSONALITIES[a_idx:]:
                    for seat_layout, seat in ((cond_layout, "as-generated"), (rotate_layout(cond_layout), "rotated")):
                        pos = build_position_from_layout(
                            seat_layout, random.Random(rng.randrange(1 << 30)), bonus
                        )
                        bots = {"S": a, "R": b}
                        result = play_match(pos, bots, seed=rng.randrange(1 << 30))
                        rows.append({
                            "board": i,
                            "condition": condition,
                            "seat": seat,
                            "amber_bonus": bonus,
                            "S": a,
                            "R": b,
                            "winner": result["winner"],
                            "turns": result["turns"],
                            "losses": result["losses"],
                            "towns_end": result["towns_end"],
                            "towns_over_time": result["towns_over_time"],
                            "techs": result["techs"],
                            "treasures": result["treasures"],
                            "wedged": result["wedged"],
                            "stalemate": result["stalemate"],
                            "wandered": result["wandered"],
                        })
    return {"rows": rows}


def summarise(rows: list[dict]) -> dict:
    def win_rate(subset: list[dict], side: str) -> tuple[int, int]:
        played = [r for r in subset if not r["wedged"]]
        return sum(1 for r in played if r["winner"] == side), len(played)

    summary = {
        "matches": len(rows),
        "wedged": sum(1 for r in rows if r["wedged"]),
        "stalemates": sum(1 for r in rows if r["stalemate"] and not r["wedged"]),
        "decisive": sum(1 for r in rows if r["winner"] in ("S", "R")),
        "avg_turns": round(statistics.mean([r["turns"] for r in rows if r["winner"] in ("S", "R")]), 2)
        if any(r["winner"] in ("S", "R") for r in rows) else None,
        "by_condition": {},
        "by_personality": defaultdict(dict),
        "by_pair": {},
        "techs": Counter(),
        "treasures": Counter(),
        "losses": {"S": 0, "R": 0},
        "turns_hist": Counter(),
    }
    for cond in sorted({r["condition"] for r in rows}):
        subset = [r for r in rows if r["condition"] == cond]
        s_wins, played = win_rate(subset, "S")
        summary["by_condition"][cond] = {
            "matches": len(subset),
            "S_wins": s_wins,
            "R_wins": sum(1 for r in subset if r["winner"] == "R"),
            "no_winner": sum(1 for r in subset if r["winner"] not in ("S", "R") and not r["wedged"]),
            "S_win_rate": round(100.0 * s_wins / played, 1) if played else None,
            "avg_turns": round(statistics.mean([r["turns"] for r in subset if r["winner"] in ("S", "R")]), 2)
            if any(r["winner"] in ("S", "R") for r in subset) else None,
        }
        for seat in sorted({r["seat"] for r in subset}):
            seat_rows = [r for r in subset if r["seat"] == seat]
            sw, pl = win_rate(seat_rows, "S")
            summary["by_condition"][cond][f"S_win_rate_{seat}"] = round(100.0 * sw / pl, 1) if pl else None

    for p in PERSONALITIES:
        wins = Counter()
        played = 0
        for r in rows:
            if r["wedged"]:
                continue
            for side in ("S", "R"):
                if r[side] == p:
                    played += 1
                    if r["winner"] == side:
                        wins[p] += 1
        summary["by_personality"][p] = {
            "games": played,
            "wins": wins[p],
            "win_rate": round(100.0 * wins[p] / played, 1) if played else None,
        }

    for r in rows:
        key = f"{r['S']} vs {r['R']}"
        bucket = summary["by_pair"].setdefault(key, {"games": 0, "S_wins": 0, "R_wins": 0})
        bucket["games"] += 1
        if r["winner"] == "S":
            bucket["S_wins"] += 1
        elif r["winner"] == "R":
            bucket["R_wins"] += 1
        for s in ("S", "R"):
            for tech in r["techs"][s]:
                summary["techs"][tech] += 1
            for kind, n in r["treasures"][s].items():
                summary["treasures"][kind] += n
            summary["losses"][s] += r["losses"][s]
        summary["turns_hist"][r["turns"]] += 1
    summary["by_personality"] = dict(summary["by_personality"])
    summary["techs"] = dict(summary["techs"])
    summary["treasures"] = dict(summary["treasures"])
    summary["turns_hist"] = dict(sorted(summary["turns_hist"].items()))
    return summary


def write_report(summary: dict, rows: list[dict], path) -> None:
    lines = []
    lines.append("# Pocket Conquest v1.1 — balance study\n")
    lines.append(f"Matches: **{summary['matches']}** · decisive: {summary['decisive']} · "
                 f"stalemates (turn bound {TURN_BOUND}): {summary['stalemates']} · "
                 f"wedged: {summary['wedged']}\n")
    lines.append(f"Average length (decisive games): **{summary['avg_turns']} turns**\n")

    lines.append("## By condition\n")
    lines.append("| Condition | matches | S wins | R wins | no winner | S win rate | avg turns | S win rate, board as generated | S win rate, board rotated |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for cond, data in summary["by_condition"].items():
        lines.append(
            f"| {cond} | {data['matches']} | {data['S_wins']} | {data['R_wins']} | {data['no_winner']} | "
            f"{data['S_win_rate']}% | {data['avg_turns']} | {data.get('S_win_rate_as-generated')}% | "
            f"{data.get('S_win_rate_rotated')}% |"
        )
    lines.append("")

    lines.append("## By personality\n")
    lines.append("| Personality | games | wins | win rate |")
    lines.append("|---|---|---|---|")
    for p, data in summary["by_personality"].items():
        lines.append(f"| {p} | {data['games']} | {data['wins']} | {data['win_rate']}% |")
    lines.append("")

    lines.append("## Matchups (S personality vs R personality)\n")
    lines.append("| Pairing | games | S wins | R wins |")
    lines.append("|---|---|---|---|")
    for key, data in sorted(summary["by_pair"].items()):
        lines.append(f"| {key} | {data['games']} | {data['S_wins']} | {data['R_wins']} |")
    lines.append("")

    lines.append("## Tech adoption (games in which the tech was researched, any side)\n")
    for tech, n in sorted(summary["techs"].items(), key=lambda kv: -kv[1]):
        lines.append(f"- {tech}: {n}")
    lines.append("")

    lines.append("## Treasure claims (by kind, both sides, all games)\n")
    for kind, n in sorted(summary["treasures"].items(), key=lambda kv: -kv[1]):
        lines.append(f"- {kind}: {n}")
    lines.append("")

    lines.append("## Combat losses (armies lost, both sides, all games)\n")
    lines.append(f"- S: {summary['losses']['S']} · R: {summary['losses']['R']}\n")

    lines.append("## Town ownership at the end (average per decisive game)\n")
    decisive = [r for r in rows if r["winner"] in ("S", "R")]
    if decisive:
        s_towns = statistics.mean([r["towns_end"]["S"] for r in decisive])
        r_towns = statistics.mean([r["towns_end"]["R"] for r in decisive])
        lines.append(f"- S: {s_towns:.2f} · R: {r_towns:.2f}\n")

    lines.append("## Game length distribution (turns)\n")
    for turns, n in summary["turns_hist"].items():
        lines.append(f"- {turns}: {n}")
    lines.append("")

    wedged = [r for r in rows if r["wedged"]]
    if wedged:
        lines.append("## Wedged games (counted, not excluded)\n")
        for r in wedged[:10]:
            lines.append(f"- board {r['board']} {r['condition']} {r['seat']} {r['S']} vs {r['R']}: {r['wedged']}")
        lines.append("")

    with open(path, "w") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boards", type=int, default=25)
    parser.add_argument("--seed", type=int, default=302)
    parser.add_argument("--out", default="balance-results")
    parser.add_argument("--no-ember-bonus", action="store_true")
    args = parser.parse_args()

    import os
    os.makedirs(args.out, exist_ok=True)
    study = run_study(args.boards, args.seed, ember_bonus_condition=not args.no_ember_bonus)
    rows = study["rows"]
    summary = summarise(rows)
    with open(os.path.join(args.out, "results.json"), "w") as handle:
        json.dump({"summary": summary, "rows": rows}, handle, indent=1)
    write_report(summary, rows, os.path.join(args.out, "report.md"))
    print(json.dumps({k: v for k, v in summary.items() if k not in ("turns_hist",)}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
