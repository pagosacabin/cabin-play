"""Pure-stdlib rules engine for Pocket Conquest."""

from __future__ import annotations

import copy
import hashlib
import json
import random
import re
import sys

import shared_rng

# Boards. v1.1 (task 0292) is 7x7 with seven fixed hills; v1.0 is the 6x5 board
# that shipped first and that old share codes still carry. Both shapes load; a
# position's own tile names decide which one it is.
COLS = "ABCDEFG"
ROWS = "1234567"
TILE_NAMES = [f"{col}{row}" for row in ROWS for col in COLS]
TILE_SET = frozenset(TILE_NAMES)

BOARDS = {
    "v1.1": {
        "cols": "ABCDEFG",
        "rows": "1234567",
        "hills": frozenset(("B1", "C2", "D4", "F1", "A5", "D6", "G3")),
        # Northford, Crossroads, Southmere, Millbrook in that name order, each
        # with its starting militia. The page re-places them per game; these are
        # the fixed board's spots.
        "towns": {
            "D1": ("Northford", 1),
            "G5": ("Crossroads", 2),
            "C5": ("Southmere", 1),
            "E3": ("Millbrook", 1),
        },
        # One capital in rows 1-2, one in rows 6-7, Manhattan >= 5, never on a hill.
        # 0322: Nordhold (S) always moves first, so Ember (R) is the second player
        # and starts with 4 armies to Nordhold's 3 as the tempo compensation.
        "capitals": {
            "B2": ("S", 3),
            "F6": ("R", 4),
        },
    },
    "v1.0": {
        "cols": "ABCDEF",
        "rows": "12345",
        "hills": frozenset(("B1", "C2", "D4", "F1", "A5")),
        "towns": {
            "D1": ("Northford", 1),
            "B3": ("Crossroads", 2),
            "E5": ("Southmere", 1),
        },
        "capitals": {
            "B5": ("S", 3),
            "E1": ("R", 3),
        },
    },
}
DEFAULT_BOARD = "v1.1"

# A board must be a full rectangle in the top-left corner of the 7x7 grid.
BOARD_SHAPES = frozenset({(7, 7), (6, 5)})
BOARD_SIZES = frozenset({49, 30})

HILLS = BOARDS[DEFAULT_BOARD]["hills"]
INITIAL_TOWNS = BOARDS[DEFAULT_BOARD]["towns"]
INITIAL_CAPITALS = BOARDS[DEFAULT_BOARD]["capitals"]

SIDES = ("S", "R")
TERRAINS = frozenset(("plain", "hill", "town", "capital"))

BUILD_COST = 5
TOWN_GROWTH_TURNS = 3
TOWN_GROWTH_MAX = 4
INCOME_CAPITAL = 5
INCOME_TOWN = 4
INCOME_LAND = 2

# Treasures (rules.md, Treasures section decided 2026-11-28): a few plain tiles
# per board carry one. Gold and armies pay out once, the first time a stack moves
# onto the tile, and the tile then becomes an ordinary owned plain; a relic stays
# on its tile, belongs to the tile's owner, and adds +2 to that holder's combat
# total on the tile (attack relic when it attacks from the tile, defense relic
# when it defends the tile).
# Tech tree (v1.1, task 0292b; ordering relaxed by task 0297). Flat, no
# prerequisites, six techs (Siege 0336, Cartography 0335). At any point in your own turn, before you end it,
# you may research at most one, paying its gold cost immediately. Both sides can
# research. Every effect is paper-playable: a token on a small chart, plus
# arithmetic.
TECHS = {
    "smithing": {"cost": 10, "name": "Smithing"},
    "fortification": {"cost": 10, "name": "Fortification"},
    "logistics": {"cost": 15, "name": "Logistics"},
    "banking": {"cost": 15, "name": "Banking"},
    # 0336: +2 to the attacker when the target is a town or a capital.
    "siege": {"cost": 10, "name": "Siege"},
    # 0335: capital fog + Cartography (the page gates it to fog-on 7x7 games).
    "cartography": {"cost": 10, "name": "Cartography"},
}
TECH_NAMES = tuple(TECHS)
# 0340: the page (0335) added Cartography -- a reveal aid with NO combat or
# movement effect, so the engine models nothing for it and its AI never
# researches it (TECH_NAMES above is what legal moves and the prompt offer).
# A friend post from the page carries it, so the page->engine conversion must
# accept and preserve it instead of rejecting the whole board.
PAGE_ONLY_TECHS = frozenset({"cartography"})
KNOWN_TECHS = frozenset(TECHS) | PAGE_ONLY_TECHS
TECH_COST = {name: spec["cost"] for name, spec in TECHS.items()}
TECH_SMITHING_BONUS = 1
TECH_FORTIFICATION_BONUS = 1
TECH_BANKING_BONUS = 1
TECH_LOGISTICS_RANGE = 2
TECH_SIEGE_BONUS = 2

TREASURE_KINDS = frozenset(("gold", "armies", "relic"))
RELIC_BONUSES = frozenset(("attack", "defense"))
TREASURE_GOLD = 10
TREASURE_ARMIES = 3
RELIC_BONUS = 2

# Fog of war and barbarians (v1.1, task 0292c). Towns, treasures and camps
# start face-down; capitals, hills and plains are always visible. A tile flips
# when a player stack moves adjacent to it, and stays revealed. Three barbarian
# camps of two armies each sit hidden on plains; after every player's turn each
# REVEALED barbarian stack steps one tile toward the nearest player stack or
# town (ties broken by the lower tile name, so it is paper-computable).
BARBARIAN_CAMPS = 3
BARBARIAN_ARMIES = 2
# Deterministic v1.1 placement: plains tiles at least 2 away from both capitals
# and not adjacent to one, so the setup reveal never flips a camp.
CAMP_TILES = ("A4", "G1", "D7")
# Terrain that is visible without being revealed (fog only hides contents).
ALWAYS_VISIBLE_TERRAIN = frozenset(("capital", "hill"))


_TILE_RE = re.compile(r"^[A-G][1-7]$")
_POS_INT_RE = re.compile(r"^[1-9][0-9]*$")


def _coords(tile: str) -> tuple[int, int]:
    """Return zero-based (col_idx, row_idx) for a valid tile name."""
    return COLS.index(tile[0]), ROWS.index(tile[1])


def _neighbors(tile: str) -> list[str]:
    """Return orthogonally adjacent tile names in deterministic row-major order."""
    c, r = _coords(tile)
    out: list[str] = []
    for dc, dr in ((0, -1), (-1, 0), (1, 0), (0, 1)):
        nc, nr = c + dc, r + dr
        if 0 <= nc < len(COLS) and 0 <= nr < len(ROWS):
            out.append(f"{COLS[nc]}{ROWS[nr]}")
    return out


_NEIGHBORS = {name: tuple(_neighbors(name)) for name in TILE_NAMES}


def board_names(grid: dict) -> list[str]:
    """Return a board's tile names in row-major order, taken from the board itself.

    v1.0 positions carry 30 names and v1.1 positions 49, so nothing may iterate
    the module-level TILE_NAMES when it means "every tile of this position".
    """
    return [f"{col}{row}" for row in ROWS for col in COLS if f"{col}{row}" in grid]


def _neighbors_in(grid: dict, tile: str) -> list[str]:
    """Return the tile's orthogonal neighbours that actually exist on this board."""
    return [name for name in _NEIGHBORS[tile] if name in grid]


def board_shape(names: object) -> tuple[int, int] | None:
    """Return (cols, rows) for a full rectangle board, else None."""
    if not isinstance(names, (set, frozenset)) or len(names) not in BOARD_SIZES:
        return None
    cols = sorted({n[0] for n in names})
    rows = sorted({n[1] for n in names})
    if cols != list(COLS[: len(cols)]) or rows != list(ROWS[: len(rows)]):
        return None
    if len(names) != len(cols) * len(rows):
        return None
    if (len(cols), len(rows)) not in BOARD_SHAPES:
        return None
    return len(cols), len(rows)


def _other_side(side: str) -> str:
    """Return the opposing faction identifier."""
    return "R" if side == "S" else "S"


def _is_strict_int(value: object) -> bool:
    """Return True if value is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _deterministic_rng(payload: object) -> "shared_rng.SharedRng":
    """Deterministic dice stream seeded from a JSON-serialisable object.

    PC-02: the stream is the shared 32-bit generator (``shared_rng``), not
    ``random.Random``, so the page can reproduce it exactly. Every *combat*
    site seeds through ``shared_rng.dice_rng`` instead (board + move), and this
    helper remains for the non-combat callers (move selection) and for tests.
    """
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return shared_rng.SharedRng(shared_rng.fnv1a32(encoded))


def initial_position(board: str = DEFAULT_BOARD) -> dict:
    """Return a fresh initial position dictionary for Pocket Conquest."""
    layout = BOARDS[board]
    names = [f"{col}{row}" for row in layout["rows"] for col in layout["cols"]]
    grid: dict[str, dict] = {}
    for name in names:
        if name in layout["capitals"]:
            cap_side, armies = layout["capitals"][name]
            grid[name] = {
                "terrain": "capital",
                "owner": cap_side,
                "town": None,
                "capital": cap_side,
                "armies": armies,
                "moved": False,
                "spent": 0,
                "built": False,
                "built_armies": 0,
                "treasure": None,
            }
        elif name in layout["towns"]:
            town_name, militia = layout["towns"][name]
            grid[name] = {
                "terrain": "town",
                "owner": None,
                "town": {"name": town_name, "militia": militia},
                "capital": None,
                "armies": 0,
                "moved": False,
                "spent": 0,
                "built": False,
                "built_armies": 0,
                "treasure": None,
            }
        elif name in layout["hills"]:
            grid[name] = {
                "terrain": "hill",
                "owner": None,
                "town": None,
                "capital": None,
                "armies": 0,
                "moved": False,
                "spent": 0,
                "built": False,
                "built_armies": 0,
                "treasure": None,
            }
        else:
            grid[name] = {
                "terrain": "plain",
                "owner": None,
                "town": None,
                "capital": None,
                "armies": 0,
                "moved": False,
                "spent": 0,
                "built": False,
                "built_armies": 0,
                "treasure": None,
            }
    for tile in grid.values():
        tile.setdefault("camp", False)
        tile.setdefault("barbarians", 0)
    if board == "v1.1":
        for name in CAMP_TILES:
            grid[name]["camp"] = True
            grid[name]["barbarians"] = BARBARIAN_ARMIES
    position = {
        "side": "S",
        "gold": {"S": 10, "R": 10},
        "turn": 1,
        "grid": grid,
        "captured_this_turn": [],
        "techs": {"S": [], "R": []},
        "researched_this_turn": [],
    }
    if board == "v1.1":
        # v1.1 starts under fog; v1.0 games keep the old open board so a share
        # code from before the fog existed still plays exactly as it did.
        position["fog"] = {"S": [], "R": []}
        for side in SIDES:
            position["fog"][side] = _capital_ring(grid, side)
    return position


def _capital_ring(grid: dict, side: str) -> list[str]:
    """Tiles revealed at setup: every capital tile and its neighbours (both sides').

    Keeping both capitals' rings visible means neither side starts blind, and a
    capital's neighbours are visible terrain anyway (capitals, hills, plains).
    """
    out: list[str] = []
    for name in board_names(grid):
        tile = grid[name]
        if tile["terrain"] == "capital":
            for near in [name] + _neighbors_in(grid, name):
                if near not in out:
                    out.append(near)
    return [n for n in board_names(grid) if n in out]


def revealed_tiles(position: dict, side: str) -> set[str]:
    """Return the tiles `side` has revealed (all of them when the game has no fog)."""
    fog = position.get("fog")
    if not isinstance(fog, dict):
        return set(position["grid"])
    return set(fog.get(side, []))


def reveal_for(position: dict, side: str) -> None:
    """Reveal every tile holding a `side` stack and every tile adjacent to one.

    Called after each action and at end of turn. A revealed tile stays revealed,
    so this only ever adds names. No-op for games without fog.
    """
    fog = position.get("fog")
    if not isinstance(fog, dict):
        return
    grid = position["grid"]
    seen = set(fog.get(side, []))
    for name in board_names(grid):
        tile = grid[name]
        if tile["owner"] == side and tile["armies"] > 0:
            seen.add(name)
            seen.update(_neighbors_in(grid, name))
    fog[side] = [n for n in board_names(grid) if n in seen]


def view_for(position: dict, side: str) -> dict:
    """Return the position as `side` may see it: hidden tiles carry no contents.

    The served state never leaks a hidden camp, town, treasure or enemy stack --
    a hidden tile is returned as bare plain/hill terrain. Capital and hill
    terrain is always visible, so it is preserved.
    """
    view = copy.deepcopy(position)
    fog = view.get("fog")
    if not isinstance(fog, dict):
        return view
    seen = revealed_tiles(view, side)
    for name, tile in view["grid"].items():
        if name in seen:
            continue
        terrain = tile["terrain"]
        keep = "hill" if terrain == "hill" else "capital" if terrain == "capital" else "plain"
        masked = dict(tile)
        masked.update(
            {
                "terrain": keep,
                "owner": None,
                "town": None,
                "capital": tile["capital"] if keep == "capital" else None,
                "armies": 0,
                "moved": False,
                "spent": 0,
                "built": False,
                "built_armies": 0,
                "treasure": None,
                "camp": False,
                "barbarians": 0,
            }
        )
        view["grid"][name] = masked
    view["fog"] = {side: fog.get(side, [])}
    return view


def _normalise_treasure(name: str, raw: object) -> dict | None:
    """Validate one tile's `treasure` field: {kind, bonus} or None.

    The page owns placement (3-4 plain tiles carry a treasure, 2-3 in a v1.0
    6x5 game, each at least 2 spaces from every capital and town); the bridge
    validates only the shape it must act on, so a placement the page decides is
    never second-guessed with a 400.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"Tile {name} treasure must be an object or null")
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind.strip().lower() not in TREASURE_KINDS:
        raise ValueError(f"Tile {name} treasure kind must be gold, armies or relic")
    kind = kind.strip().lower()
    bonus = raw.get("bonus")
    if bonus is not None:
        if not isinstance(bonus, str) or bonus.strip().lower() not in RELIC_BONUSES:
            raise ValueError(f"Tile {name} treasure bonus must be attack, defense or null")
        bonus = bonus.strip().lower()
    if kind == "relic":
        if bonus is None:
            raise ValueError(f"Tile {name} relic must say whether it is attack or defense")
    elif bonus is not None:
        raise ValueError(f"Tile {name} {kind} treasure cannot carry a bonus")
    return {"kind": kind, "bonus": bonus}


def _normalise_tile(name: str, raw_tile: object) -> dict:
    """Validate and normalise a single tile dictionary."""
    if not isinstance(raw_tile, dict):
        raise ValueError(f"Tile {name} must be a dict")
    terrain = raw_tile.get("terrain")
    if terrain not in TERRAINS:
        raise ValueError(f"Tile {name} has invalid terrain: {terrain!r}")

    owner = raw_tile.get("owner")
    if isinstance(owner, str):
        owner = owner.upper()
    if owner is not None and owner not in SIDES:
        raise ValueError(f"Tile {name} has invalid owner: {owner!r}")

    capital = raw_tile.get("capital")
    if isinstance(capital, str):
        capital = capital.upper()
    if terrain == "capital":
        if capital not in SIDES:
            raise ValueError(f"Capital tile {name} must have capital 'S' or 'R'")
    elif capital is not None:
        raise ValueError(f"Non-capital tile {name} cannot have capital set")

    raw_town = raw_tile.get("town")
    town: dict | None = None
    if terrain == "town":
        if not isinstance(raw_town, dict):
            raise ValueError(f"Town tile {name} must have a town dict")
        t_name = raw_town.get("name")
        militia = raw_town.get("militia")
        if not isinstance(t_name, str) or not t_name.strip():
            raise ValueError(f"Town tile {name} must have a non-empty name")
        if not _is_strict_int(militia) or militia < 0:
            raise ValueError(f"Town tile {name} militia must be a non-negative int")
        town = {"name": t_name, "militia": militia}
    elif raw_town is not None:
        raise ValueError(f"Non-town tile {name} cannot have town metadata")

    armies = raw_tile.get("armies", 0)
    if not _is_strict_int(armies) or armies < 0:
        raise ValueError(f"Tile {name} armies must be a non-negative int")
    if armies > 0 and owner is None:
        raise ValueError(f"Tile {name} has armies without an owner")
    if town is not None and town["militia"] > 0 and owner is None:
        if armies != 0:
            raise ValueError(f"Neutral militia town {name} cannot have armies")

    # `spent` is the canonical per-tile count of armies that have already moved
    # or fought this turn (0312). A legacy payload carries only the `moved`
    # boolean, and a moved stack there was a fully spent one.
    moved = raw_tile.get("moved", False)
    if not isinstance(moved, bool):
        raise ValueError(f"Tile {name} moved flag must be a boolean")
    spent = raw_tile.get("spent")
    if spent is None:
        spent = armies if moved else 0
    if not _is_strict_int(spent) or spent < 0 or spent > armies:
        raise ValueError(f"Tile {name} spent must be an int between 0 and armies")
    # `built_armies` is how many of the armies standing here were raised this
    # turn: the RULES make only those immobile, not the whole stack. `built` is
    # kept as the derived boolean so older payloads and the renderer still work.
    built_armies = raw_tile.get("built_armies")
    if built_armies is None:
        built = raw_tile.get("built", False)
        if not isinstance(built, bool):
            raise ValueError(f"Tile {name} built flag must be a boolean")
        built_armies = armies if built else 0
    if not _is_strict_int(built_armies) or built_armies < 0 or built_armies > armies:
        raise ValueError(f"Tile {name} built_armies must be an int between 0 and armies")

    treasure = _normalise_treasure(name, raw_tile.get("treasure"))

    raw_camp = raw_tile.get("camp", False)
    if not isinstance(raw_camp, bool):
        raise ValueError(f"Tile {name} camp flag must be a boolean")
    barbarians = raw_tile.get("barbarians", 0)
    if not _is_strict_int(barbarians) or barbarians < 0:
        raise ValueError(f"Tile {name} barbarians must be a non-negative int")
    if barbarians > 0:
        if owner is not None:
            raise ValueError(f"Tile {name} carries barbarians and cannot have an owner")
        if terrain == "capital":
            raise ValueError(f"Barbarians may never stand on a capital tile ({name})")
    if raw_camp and barbarians == 0:
        raise ValueError(f"Camp tile {name} must still hold its barbarian stack")

    return {
        "terrain": terrain,
        "owner": owner,
        "town": town,
        "capital": capital,
        "armies": armies,
        "moved": spent > 0,  # derived: this tile has spent armies this turn
        "spent": spent,
        "built": built_armies > 0,
        "built_armies": built_armies,
        "treasure": treasure,
        "camp": raw_camp,
        "barbarians": barbarians,
    }


def _tile_from_cell(name: str, cell: object) -> dict:
    """Accept the compact diagram notation for a cell and expand it to a tile dict.

    The page's own renderer draws the board as ". H T1 R3* S3*" strings, so a
    payload may hand us those instead of objects: "." empty plain, "H" hill,
    "T<n>" neutral town with militia n, "<S|R><n>" a stack, "<S|R><n>*" that
    side's capital, and an optional trailing "T" (own town) or "~" (moved or
    just built). Already-expanded dicts are passed through untouched.
    """
    if isinstance(cell, dict):
        return cell
    if not isinstance(cell, str):
        raise ValueError(f"Tile {name} must be a dict or a cell string")
    text = cell.strip()
    if text in ("", ".", "-"):
        return {"terrain": "plain"}
    if text.upper() == "H":
        return {"terrain": "hill"}
    town = re.match(r"^[Tt]([0-9]+)$", text)
    if town:
        return {"terrain": "town", "town": {"name": name, "militia": int(town.group(1))}}
    stack = re.match(r"^([SsRr])([0-9]+)([*Tt~]?)$", text)
    if stack:
        side = stack.group(1).upper()
        armies = int(stack.group(2))
        flag = stack.group(3)
        tile = {"terrain": "capital" if flag == "*" else "plain", "owner": side, "armies": armies}
        if flag == "*":
            tile["capital"] = side
        elif flag in ("T", "t"):
            tile["terrain"] = "town"
            tile["town"] = {"name": name, "militia": 0}
        if flag == "~":
            tile["spent"] = armies  # "~" means the whole stack is spent
        return tile
    raise ValueError(f"Tile {name} has an unreadable cell value: {cell!r}")


def normalise_position(raw: object) -> dict:
    """Validate and normalise a raw position payload into canonical wire format."""
    if not isinstance(raw, dict):
        raise ValueError("Position must be a dict")

    side = raw.get("side")
    if isinstance(side, str):
        side = side.upper()
    if side not in SIDES:
        raise ValueError(f"Invalid side: {side!r}")

    raw_gold = raw.get("gold")
    if _is_strict_int(raw_gold):
        # A page that only tracks the player's purse sends one number.
        raw_gold = {side: raw_gold, _other_side(side): 0}
    if not isinstance(raw_gold, dict):
        raise ValueError("Missing or invalid gold")
    gold: dict[str, int] = {}
    for s in SIDES:
        val = raw_gold.get(s)
        if not _is_strict_int(val) or val < 0:
            raise ValueError(f"Gold for {s} must be a non-negative int")
        gold[s] = val

    turn = raw.get("turn", 1)
    if not _is_strict_int(turn) or turn < 1:
        raise ValueError(f"Turn must be an int >= 1, got {turn!r}")

    raw_captured = raw.get("captured_this_turn", [])
    if not isinstance(raw_captured, list):
        raise ValueError("captured_this_turn must be a list")
    captured: list[str] = []
    for item in raw_captured:
        if not isinstance(item, str):
            raise ValueError("captured_this_turn items must be strings")
        norm_item = item.upper()
        if norm_item not in TILE_SET:
            raise ValueError(f"Invalid tile in captured_this_turn: {item!r}")
        if norm_item not in captured:
            captured.append(norm_item)

    raw_grid = raw.get("grid")
    if raw_grid is None and "board" in raw:
        raw_grid = raw["board"]
    if raw_grid is None:
        raise ValueError("Position must include 'grid' or 'board'")

    grid_map: dict[str, object] = {}
    if isinstance(raw_grid, list):
        # A list grid may be either board shape: 7 rows of 7 (v1.1) or 5 of 6 (v1.0).
        height = len(raw_grid)
        width = len(raw_grid[0]) if height and isinstance(raw_grid[0], list) else 0
        if (width, height) not in BOARD_SHAPES:
            raise ValueError(
                f"List grid must be 7x7 (v1.1) or 6x5 (v1.0), got {width}x{height}"
            )
        for r_idx, row in enumerate(raw_grid):
            if not isinstance(row, list) or len(row) != width:
                raise ValueError(f"Grid row {r_idx + 1} must have {width} cells")
            for c_idx, cell in enumerate(row):
                grid_map[f"{COLS[c_idx]}{ROWS[r_idx]}"] = cell
    elif isinstance(raw_grid, dict):
        for k, v in raw_grid.items():
            if not isinstance(k, str):
                raise ValueError("Grid keys must be strings")
            uk = k.upper()
            if uk not in TILE_SET:
                raise ValueError(f"Unknown grid key: {k!r}")
            if uk in grid_map:
                raise ValueError(f"Duplicate grid key: {k!r}")
            grid_map[uk] = v
        shape = board_shape(frozenset(grid_map))
        if shape is None:
            raise ValueError(
                f"Grid must be a full 7x7 or 6x5 board, got {len(grid_map)} tiles"
            )
    else:
        raise ValueError("Grid must be a dict of tiles or a list of rows")

    grid = {
        name: _normalise_tile(name, _tile_from_cell(name, grid_map[name]))
        for name in [f"{col}{row}" for row in ROWS for col in COLS if f"{col}{row}" in grid_map]
    }
    out = {
        "side": side,
        "gold": gold,
        "turn": turn,
        "grid": grid,
        "captured_this_turn": captured,
    }
    raw_techs = raw.get("techs", {"S": [], "R": []})
    if not isinstance(raw_techs, dict):
        raise ValueError("techs must be an object of side -> list of tech names")
    techs: dict[str, list[str]] = {}
    for s in SIDES:
        val = raw_techs.get(s, [])
        if not isinstance(val, list):
            raise ValueError(f"techs for {s} must be a list")
        seen: list[str] = []
        for item in val:
            if not isinstance(item, str) or item.strip().lower() not in KNOWN_TECHS:
                raise ValueError(f"Unknown tech for {s}: {item!r}")
            name = item.strip().lower()
            if name in seen:
                raise ValueError(f"Tech {name} listed twice for {s}")
            seen.append(name)
        techs[s] = seen
    out["techs"] = techs

    raw_researched = raw.get("researched_this_turn", [])
    if not isinstance(raw_researched, list):
        raise ValueError("researched_this_turn must be a list")
    researched: list[str] = []
    for item in raw_researched:
        if not isinstance(item, str) or item.strip().lower() not in KNOWN_TECHS:
            raise ValueError(f"Unknown tech in researched_this_turn: {item!r}")
        name = item.strip().lower()
        if name not in researched:
            researched.append(name)
    out["researched_this_turn"] = researched

    if "fog" in raw:
        raw_fog = raw["fog"]
        if not isinstance(raw_fog, dict):
            raise ValueError("fog must be an object of side -> list of revealed tiles")
        fog: dict[str, list[str]] = {}
        for s in SIDES:
            val = raw_fog.get(s, [])
            if not isinstance(val, list):
                raise ValueError(f"fog for {s} must be a list of tile names")
            names: list[str] = []
            for item in val:
                if not isinstance(item, str):
                    raise ValueError("fog tile names must be strings")
                up = item.upper()
                if up not in grid:
                    raise ValueError(f"Invalid tile in fog for {s}: {item!r}")
                if up not in names:
                    names.append(up)
            fog[s] = [n for n in board_names(grid) if n in names]
        out["fog"] = fog
    if "winner" in raw:
        win = raw["winner"]
        if isinstance(win, str):
            win = win.upper()
        if win is not None and win not in SIDES:
            raise ValueError(f"Invalid winner: {win!r}")
        out["winner"] = win
    return out


def winner(position: dict) -> str | None:
    """Return the winning side ('S' or 'R') if a capital was taken, else None."""
    explicit = position.get("winner")
    if explicit in SIDES:
        return explicit
    for tile in position["grid"].values():
        cap = tile.get("capital")
        if cap in SIDES and tile.get("owner") in SIDES and tile["owner"] != cap:
            return tile["owner"]
    return None


def _is_attack_target(tile: dict, side: str | None) -> bool:
    """Return True if moving into tile triggers combat for side.

    A town's militia is the town's own garrison: it fights a side other than
    the town's owner, so your OWN militia town takes a reinforcing move instead
    of an assault (0307, 0305 finding F1 -- the page already worked this way).
    A neutral town has no owner, so its militia fights anyone, and a barbarian
    attacker (`side` is None) is always foreign.
    """
    if tile["owner"] not in (None, side) and tile["armies"] > 0:
        return True
    if tile.get("barbarians", 0) > 0:
        return True
    if tile["town"] is not None and tile["town"]["militia"] > 0:
        owner = tile["owner"]
        if owner is None or side is None or owner != side:
            return True
    return False


def _movable_armies(tile: dict) -> int:
    """Armies on this tile that may move this turn (0312).

    The stack minus the armies raised this turn (built) and minus the armies
    already spent this turn (moved or fought). Splitting a stack therefore
    spends only the armies that moved, never the whole tile.
    """
    return max(0, tile["armies"] - tile.get("built_armies", 0) - tile.get("spent", 0))


def _set_spent(tile: dict, value: int) -> None:
    """Set a tile's spent count, clamped to its armies, keeping `moved` in step."""
    tile["spent"] = max(0, min(int(value), int(tile["armies"])))
    tile["moved"] = tile["spent"] > 0


def has_tech(position: dict, side: str, tech: str) -> bool:
    """Return True if side has researched tech."""
    return tech in position.get("techs", {}).get(side, [])


def can_research(position: dict, side: str, tech: str) -> tuple[bool, str]:
    """Return (ok, reason) for researching tech at any point in side's own turn.

    0297 relaxed the ordering: research used to be the turn's first action, so
    that a stack move or a build locked it out. It is now allowed anywhere in
    your turn before you end it; the one-per-turn cap, the own-turn rule and the
    immediate gold cost are unchanged.
    """
    if winner(position) is not None:
        return False, "game over"
    if position.get("side") != side:
        return False, "not your turn"
    if tech not in TECHS:
        return False, "unknown tech"
    # 0335: Cartography is a map of a fogged board; a v1.0 game has no fog and
    # the page never offers it there, so the referee must not offer it either.
    if tech == "cartography" and not (
        position.get("fog") and _is_seven_board(position)
    ):
        return False, "cartography needs a fog game on the 7x7 board"
    if has_tech(position, side, tech):
        return False, "already researched"
    if position.get("researched_this_turn"):
        return False, "one tech per turn"
    if position["gold"][side] < TECH_COST[tech]:
        return False, "not enough gold"
    return True, ""


def move_destinations(position: dict, src: str) -> dict[str, int]:
    """Return {tile: distance} reachable by the stack on src this turn.

    Base range is 1. Logistics (a tech, v1.1) opens range 2: every tile at
    Manhattan distance 2 with an unblocked orthogonal path. The intermediate
    tile must not be occupied by an enemy stack or a militia town -- a stack
    cannot walk through a fight -- and a two-tile move may never end on one
    (a stack that moves two tiles cannot attack that turn).
    """
    grid = position["grid"]
    side = position["side"]
    out: dict[str, int] = {}
    firsts = _neighbors_in(grid, src)
    for dst in firsts:
        out[dst] = 1
    if not has_tech(position, side, "logistics"):
        return out
    for mid in firsts:
        if _is_attack_target(grid[mid], side):
            continue  # the path is blocked by a fight
        for dst in _neighbors_in(grid, mid):
            if dst == src or dst in out:
                continue
            if _is_attack_target(grid[dst], side):
                continue  # cannot attack after a two-tile move
            out[dst] = 2
    return out


def _parse_move(move: object) -> tuple | None:
    """Parse a move string into a structured tuple or return None if malformed."""
    if not isinstance(move, str) or not move or move != move.strip():
        return None
    parts = move.split(" ")
    if parts == ["END"]:
        return ("END",)
    if parts[0] == "T" and len(parts) == 2:
        tech = parts[1]
        if tech in TECHS:
            return ("T", tech)
        return None
    if parts[0] == "B" and len(parts) == 3:
        tile, count_str = parts[1], parts[2]
        if _TILE_RE.match(tile) and _POS_INT_RE.match(count_str):
            return ("B", tile, int(count_str))
        return None
    if parts[0] == "M" and len(parts) == 4:
        src, dst, count_str = parts[1], parts[2], parts[3]
        if _TILE_RE.match(src) and _TILE_RE.match(dst) and _POS_INT_RE.match(count_str):
            return ("M", src, dst, int(count_str), None, 0)
        return None
    if parts[0] == "M" and len(parts) == 7 and parts[4] == "+":
        src, dst, count_str, sup, sup_str = parts[1], parts[2], parts[3], parts[5], parts[6]
        if (
            _TILE_RE.match(src)
            and _TILE_RE.match(dst)
            and _TILE_RE.match(sup)
            and _POS_INT_RE.match(count_str)
            and _POS_INT_RE.match(sup_str)
        ):
            return ("M", src, dst, int(count_str), sup, int(sup_str))
        return None
    return None


def _is_seven_board(position: dict) -> bool:
    """True for the 7x7 board (v1.1); a v1.0 game is 6 wide.

    The page offers Cartography only on the 7x7 fog board, so the referee keys on
    the board width rather than on the presence of a fog dict alone.
    """
    grid = position.get("grid") or {}
    cols = {name[:1] for name in grid}
    return len(cols) == 7


def legal_moves(position: dict) -> list[str]:
    """Return all legal move strings from position in deterministic order."""
    if winner(position) is not None:
        return []
    side = position["side"]
    grid = position["grid"]
    gold = position["gold"][side]
    captured = set(position["captured_this_turn"])
    moves: list[str] = []

    # Research is listed first for readability only; since 0297 it is legal at
    # any point in the turn, so this ordering is not a rule.
    for tech in TECH_NAMES:
        ok, _reason = can_research(position, side, tech)
        if ok:
            moves.append(f"T {tech}")

    max_build = gold // BUILD_COST
    if max_build >= 1:
        for name in board_names(grid):
            tile = grid[name]
            if (
                tile["owner"] == side
                and tile["terrain"] in ("capital", "town")
                and name not in captured
            ):
                for count in range(1, max_build + 1):
                    moves.append(f"B {name} {count}")

    movable = [
        name
        for name in board_names(grid)
        if grid[name]["owner"] == side
        and _movable_armies(grid[name]) > 0
    ]
    movable_set = set(movable)

    for src in movable:
        armies = _movable_armies(grid[src])
        dests = move_destinations(position, src)
        for dst, dist in dests.items():
            for count in range(1, armies + 1):
                moves.append(f"M {src} {dst} {count}")
            if dist > 1:
                continue  # a two-tile move cannot attack (Logistics)
            if _is_attack_target(grid[dst], side):
                for sup in _neighbors_in(grid, dst):
                    if sup == src or sup not in movable_set:
                        continue
                    sup_armies = _movable_armies(grid[sup])
                    for count in range(1, armies + 1):
                        for sup_count in range(1, sup_armies + 1):
                            moves.append(f"M {src} {dst} {count} + {sup} {sup_count}")

    moves.append("END")
    return moves


def is_legal(position: dict, move: object) -> bool:
    """Return True if move is well-formed and legal in position."""
    parsed = _parse_move(move)
    if parsed is None or winner(position) is not None:
        return False
    side = position["side"]
    grid = position["grid"]
    kind = parsed[0]

    if kind == "END":
        return True
    if kind == "T":
        ok, _reason = can_research(position, side, parsed[1])
        return ok
    if kind == "B":
        _, tile_name, count = parsed
        tile = grid[tile_name]
        return (
            tile["owner"] == side
            and tile["terrain"] in ("capital", "town")
            and tile_name not in position["captured_this_turn"]
            and count * BUILD_COST <= position["gold"][side]
        )

    _, src_name, dst_name, count, sup_name, sup_count = parsed
    dests = move_destinations(position, src_name)
    if dst_name not in dests:
        return False
    src = grid[src_name]
    if src["owner"] != side or count > _movable_armies(src):
        return False
    if sup_name is None:
        return True
    if dests[dst_name] > 1:
        return False  # no pincer on a two-tile move
    if sup_name == src_name or sup_name not in _neighbors_in(grid, dst_name):
        return False
    if not _is_attack_target(grid[dst_name], side):
        return False
    sup = grid[sup_name]
    return (
        sup["owner"] == side
        and sup_count <= _movable_armies(sup)
    )


def _margin_losses(margin: int) -> int:
    """Loser loses 1 army, plus 1 more for every 3 points of margin (rules.md 2026-11-28)."""
    return 1 + margin // 3


def resolve_attack(
    attacker_armies: int,
    defender_armies: int,
    defender_on_hill: bool,
    attacker_roll: int,
    defender_roll: int,
    support_armies: int = 0,
    attacker_relic_bonus: int = 0,
    defender_relic_bonus: int = 0,
    attacker_tech_bonus: int = 0,
    defender_tech_bonus: int = 0,
) -> dict:
    """Resolve one assault round deterministically: totals, winner, and margin-scaled losses.

    The loser loses 1 army plus 1 more per 3 points of margin; the winner loses none.
    `attacker_relic_bonus` / `defender_relic_bonus` carry a held relic's +2 (a
    relic adds to the holder's total while the fight is on its tile).
    `attacker_tech_bonus` / `defender_tech_bonus` carry the tech tree's +1
    (Smithing for the attacker, Fortification for the defender); a tech bonus
    stacks with a relic on the same tile.
    """
    attacker_total = (
        attacker_armies + support_armies + attacker_roll + attacker_relic_bonus
        + attacker_tech_bonus
    )
    defender_total = (
        defender_armies + defender_roll + (1 if defender_on_hill else 0)
        + defender_relic_bonus + defender_tech_bonus
    )
    if attacker_total > defender_total:
        margin = attacker_total - defender_total
        return {
            "attacker_total": attacker_total,
            "defender_total": defender_total,
            "margin": margin,
            "winner": "attacker",
            "attacker_losses": 0,
            "defender_losses": _margin_losses(margin),
        }
    margin = defender_total - attacker_total
    return {
        "attacker_total": attacker_total,
        "defender_total": defender_total,
        "margin": margin,
        "winner": "defender",
        "attacker_losses": _margin_losses(margin),
        "defender_losses": 0,
    }


def _grow_towns(position: dict) -> None:
    """Grow every town by 1 militia at the start of a turn divisible by 3 (v1.1).

    Turns 3, 6, 9, ... each add one militia to every town on the board, up to
    TOWN_GROWTH_MAX. Paper-playable: whoever is at the table just adds a token.
    """
    if position["turn"] % TOWN_GROWTH_TURNS:
        return
    for tile in position["grid"].values():
        town = tile.get("town")
        if town is None:
            continue
        # 0300: an occupied town does not grow (rules.md: it comes back with 0
        # militia and regrows only once a player stack has cleared the
        # barbarians). Growing it was how a town reached militia 3 while held.
        if tile.get("barbarians", 0) > 0:
            continue
        if town["militia"] < TOWN_GROWTH_MAX:
            town["militia"] += 1


def _compute_income(position: dict, side: str) -> int:
    """Compute end-of-turn gold income for side (Banking: each town you own pays 5 instead of 4)."""
    total = 0
    for tile in position["grid"].values():
        if tile["owner"] != side:
            continue
        terrain = tile["terrain"]
        if terrain == "capital":
            total += INCOME_CAPITAL
        elif terrain == "town":
            total += INCOME_TOWN
            if has_tech(position, side, "banking"):
                total += TECH_BANKING_BONUS
        else:
            total += INCOME_LAND
    return total


def _treasure_of(tile: dict) -> dict | None:
    """Return the tile's treasure, if it still carries one."""
    treasure = tile.get("treasure")
    return treasure if isinstance(treasure, dict) else None


def _relic_bonus(tile: dict, side: str, bonus: str) -> int:
    """+2 when `side` holds a relic of this kind on `tile`, else 0.

    A relic belongs to the tile's owner, so capturing the tile hands the +2 to
    the new holder and the old one loses it with no extra bookkeeping.
    """
    treasure = _treasure_of(tile)
    if treasure is None or treasure["kind"] != "relic" or treasure["bonus"] != bonus:
        return 0
    if tile["owner"] != side:
        return 0
    return RELIC_BONUS


def _claim_treasure(pos: dict, side: str, tile: dict) -> None:
    """Pay out a gold or armies cache a stack has just moved onto.

    Gold and reinforcements are one-shot: the tile becomes an ordinary owned
    plain afterwards. A relic is left alone -- it stays and changes hands with
    the tile.
    """
    treasure = _treasure_of(tile)
    if treasure is None:
        return
    if treasure["kind"] == "gold":
        pos["gold"][side] += TREASURE_GOLD
    elif treasure["kind"] == "armies":
        tile["armies"] += TREASURE_ARMIES
    else:
        return
    tile["treasure"] = None


def apply_move(position: dict, move: str, rng: random.Random | None = None) -> dict:
    """Apply a legal move to a copy of position and return the new position dict."""
    pos = copy.deepcopy(normalise_position(position))
    if not is_legal(pos, move):
        raise ValueError(f"Illegal move: {move!r}")

    parsed = _parse_move(move)
    assert parsed is not None
    side = pos["side"]
    grid = pos["grid"]
    kind = parsed[0]

    if kind == "END":
        pos["gold"][side] += _compute_income(pos, side)
        for tile in grid.values():
            tile["moved"] = False
            tile["spent"] = 0
            tile["built"] = False
            tile["built_armies"] = 0
        pos["captured_this_turn"] = []
        pos["researched_this_turn"] = []
        # Barbarians move after the player's turn ends, before the next side acts.
        if any(tile.get("barbarians", 0) > 0 for tile in grid.values()):
            barbarian_turn(pos)
        win = winner(pos)
        if win is not None:
            pos["winner"] = win
        pos["side"] = _other_side(side)
        if side == "R":
            pos["turn"] += 1
            _grow_towns(pos)
        reveal_for(pos, pos["side"])
        return pos

    if kind == "T":
        tech = parsed[1]
        pos["gold"][side] -= TECH_COST[tech]
        pos["techs"][side].append(tech)
        pos["researched_this_turn"].append(tech)
        return pos

    if kind == "B":
        _, tile_name, count = parsed
        pos["gold"][side] -= count * BUILD_COST
        grid[tile_name]["armies"] += count
        grid[tile_name]["built_armies"] += count
        grid[tile_name]["built"] = True
        return pos

    _, src_name, dst_name, count, sup_name, sup_count = parsed
    src = grid[src_name]
    dst = grid[dst_name]

    if _is_attack_target(dst, side):
        # PC-02: seeded from the board *before* this order and the order's own
        # text, so the page's identical d6 stream reproduces every roll.
        roller = rng if rng is not None else shared_rng.dice_rng(move, pos)
        # 0300: a town can be held by militia AND a barbarian stack at once.
        # The defenders are fought as an ordered list -- militia first, then the
        # barbarians -- and the tile changes hands only when every group is
        # cleared (rules.md: an occupied town yields no income until a player
        # stack defeats the barbarians). Treating the pair as a single
        # militia-only fight left an owned tile still carrying barbarians,
        # which normalise_position rejects.
        militia = dst["town"]["militia"] if dst["town"] is not None else 0
        barbs = dst.get("barbarians", 0)
        groups: list[tuple[str, int]] = []
        if militia > 0:
            # A town with militia is defended by its militia, as it always was;
            # the stack standing on it is not a second defender.
            groups.append(("militia", militia))
        elif barbs == 0:
            groups.append(("armies", dst["armies"]))
        if barbs > 0:
            groups.append(("barbs", barbs))
        remaining = {kind: n for kind, n in groups}
        on_hill = dst["terrain"] == "hill"

        # An assault is fought in rounds: after each round the attacker keeps
        # fighting only while its remaining armies are strictly greater than
        # the defenders' (deterministic stop rule for the AI's moves).
        atk_armies = count
        sup_armies = sup_count if sup_name is not None else 0
        # A held relic adds +2 to its holder's total while the fight is on its
        # tile: the attacker stands on `src`, the defender on `dst`. A captured
        # tile's relic then belongs to the attacker, so the bonus flips sides
        # with the tile on the next fight.
        atk_relic = _relic_bonus(src, side, "attack")
        def_relic = _relic_bonus(dst, _other_side(side), "defense")
        # Tech bonuses (v1.1): Smithing adds +1 to the attacker's total,
        # Fortification +1 to the defender's. They stack with a relic on the
        # same tile -- relic +2 and Smithing +1 is +3 there.
        atk_tech = TECH_SMITHING_BONUS if has_tech(pos, side, "smithing") else 0
        # 0336: Siege adds +2 to the attacker's rounds against a town or a
        # capital only -- not against armies in the open and not against a camp.
        if (
            dst["terrain"] in ("town", "capital")
            and not dst.get("barbarians", 0)
            and has_tech(pos, side, "siege")
        ):
            atk_tech += TECH_SIEGE_BONUS
        def_tech = (
            TECH_FORTIFICATION_BONUS
            if has_tech(pos, _other_side(side), "fortification")
            else 0
        )
        captured = True
        for kind in list(remaining):
            def_armies = remaining[kind]
            while True:
                result = resolve_attack(
                    atk_armies,
                    def_armies,
                    on_hill,
                    roller.randint(1, 6),
                    roller.randint(1, 6),
                    support_armies=sup_armies,
                    attacker_relic_bonus=atk_relic,
                    defender_relic_bonus=def_relic,
                    attacker_tech_bonus=atk_tech,
                    defender_tech_bonus=def_tech,
                )
                if result["winner"] == "attacker":
                    def_armies = max(0, def_armies - result["defender_losses"])
                    if def_armies == 0:
                        break
                else:
                    losses = result["attacker_losses"]
                    main_loss = min(atk_armies, losses)
                    atk_armies -= main_loss
                    sup_armies = max(0, sup_armies - (losses - main_loss))
                    if atk_armies == 0 and sup_armies == 0:
                        break
                if atk_armies + sup_armies <= def_armies:
                    break  # stop rule: break off instead of grinding to the last army
            remaining[kind] = def_armies
            if def_armies:
                captured = False
                break  # this group held the tile: the assault is over

        # Apply the losers' losses to the starting tiles first.
        src["armies"] -= count - atk_armies
        src["built_armies"] = min(src.get("built_armies", 0), src["armies"])
        if sup_name is not None:
            sup = grid[sup_name]
            sup["armies"] -= sup_count - sup_armies
            sup["built_armies"] = min(sup.get("built_armies", 0), sup["armies"])

        # What survived on the defending tile, group by group. A cleared camp
        # becomes an ordinary plain; a militia town whose militia fell but whose
        # barbarians still hold it stays ownerless with 0 militia.
        if "militia" in remaining:
            dst["town"]["militia"] = remaining["militia"]
        if "barbs" in remaining:
            dst["barbarians"] = remaining["barbs"]
            if remaining["barbs"] == 0:
                dst["camp"] = False  # a cleared camp becomes an ordinary plain
        if "armies" in remaining:
            dst["armies"] = remaining["armies"]
        # A surviving built counter must not exceed the stack it belongs to:
        # an assault that reduces the defenders without taking the tile would
        # otherwise leave built_armies > armies, which normalisation rejects.
        dst["built_armies"] = min(dst.get("built_armies", 0), dst["armies"])
        # 0312: defenders that died cannot keep a spent count above what is left.
        dst["spent"] = min(dst.get("spent", 0), dst["armies"])

        if captured:
            src["armies"] -= atk_armies
            src["built_armies"] = min(src.get("built_armies", 0), src["armies"])
            if dst["terrain"] in ("town", "capital") and dst["owner"] != side:
                if dst_name not in pos["captured_this_turn"]:
                    pos["captured_this_turn"].append(dst_name)
            dst["owner"] = side
            # A pincer's support stays put, so a support-only win leaves the tile
            # taken but unoccupied (0 armies) rather than moving the support in.
            dst["armies"] = atk_armies
            _set_spent(dst, dst["armies"])  # the armies that took the tile are spent
            dst["built"] = False
            # Nothing on a captured tile was built by its new owner this turn,
            # so the counter must not carry the old owner's `built_armies`
            # (which could exceed the incoming stack and fail normalisation).
            dst["built_armies"] = 0
            # Moving onto the tile is what claims its treasure, and an assault
            # that takes it is a move onto it (a failed assault claims nothing).
            _claim_treasure(pos, side, dst)
            win = winner(pos)
            if win is not None:
                pos["winner"] = win

        # The assault is the stack's one action for the turn: moved whether it
        # wins and moves in, falls back, or is destroyed.
        _set_spent(src, src["armies"])
        if sup_name is not None:
            _set_spent(grid[sup_name], grid[sup_name]["armies"])
        reveal_for(pos, side)
        return pos

    # Non-combat move into empty or friendly tile
    src["armies"] -= count
    src["built_armies"] = min(src.get("built_armies", 0), src["armies"])
    # Only the armies that left are spent; the ones that stayed are still fresh.
    _set_spent(src, src.get("spent", 0))
    if src["armies"] == 0:
        src["moved"] = False
        src["built"] = False

    if dst["terrain"] in ("town", "capital") and dst["owner"] != side:
        if dst_name not in pos["captured_this_turn"]:
            pos["captured_this_turn"].append(dst_name)
    dst["owner"] = side
    dst["armies"] += count
    # The arrivals are spent; the tile's earlier armies keep their own spent state,
    # so merging cannot give an army a second move.
    _set_spent(dst, dst.get("spent", 0) + count)
    _claim_treasure(pos, side, dst)
    win = winner(pos)
    if win is not None:
        pos["winner"] = win
    reveal_for(pos, side)
    return pos


def random_legal(position: dict, rng: random.Random | None = None) -> str:
    """Return a legal move from position using rng or deterministic selection."""
    moves = legal_moves(position)
    if not moves:
        raise ValueError("No legal moves available")
    chooser = rng if rng is not None else shared_rng.dice_rng("CHOOSE", position)
    return chooser.choice(moves)


def _town_barbs_targets(position: dict) -> list[str]:
    """Tiles a barbarian stack may march on: player stacks and towns."""
    targets: list[str] = []
    for name in board_names(position["grid"]):
        tile = position["grid"][name]
        if tile["terrain"] == "capital":
            continue
        if tile["owner"] in SIDES and tile["armies"] > 0:
            targets.append(name)
            continue
        if tile["terrain"] == "town":
            targets.append(name)
    return targets


def _nearest_target(position: dict, src: str, targets: list[str]) -> str | None:
    """Return the target a barbarian stack marches toward: nearest, then lowest name.

    Distance is Manhattan on the board's own coordinates, so no path search is
    needed -- the same arithmetic a player does at the table.
    """
    if not targets:
        return None
    sc, sr = _coords(src)
    return min(
        targets,
        key=lambda name: (abs(_coords(name)[0] - sc) + abs(_coords(name)[1] - sr), name),
    )


def _step_toward(position: dict, src: str, target: str) -> str | None:
    """Return the neighbour of src that gets closer to target, or None.

    Ties (two orthogonal steps equally near) go to the lower tile name, and a
    capital tile is never entered. A stack that cannot get closer stays put.
    """
    grid = position["grid"]
    tc, tr = _coords(target)
    sc, sr = _coords(src)
    best: str | None = None
    best_key: tuple[int, str] | None = None
    for dst in _neighbors_in(grid, src):
        if grid[dst]["terrain"] == "capital":
            continue
        dc, dr = _coords(dst)
        if dc == sc and dr == sr:
            continue
        if abs(dc - tc) + abs(dr - tr) >= abs(sc - tc) + abs(sr - tr):
            continue
        key = (abs(dc - tc) + abs(dr - tr), dst)
        if best_key is None or key < best_key:
            best, best_key = dst, key
    return best


def _barbarians_attack(position: dict, src: str, dst: str, roller) -> None:
    """A revealed barbarian stack assaults the tile it has stepped onto.

    The barbarians are the attacker under the normal assault rules; there is no
    support, no relic and no tech on their side. A win moves them in: a town is
    left occupied and ownerless (no income for anyone), any other tile becomes
    an ownerless plain holding the surviving stack.
    """
    grid = position["grid"]
    atk_tile = grid[src]
    def_tile = grid[dst]
    atk = atk_tile.get("barbarians", 0)
    if atk <= 0:
        return
    is_militia = def_tile["town"] is not None and def_tile["town"]["militia"] > 0
    if is_militia:
        defenders = def_tile["town"]["militia"]
    else:
        defenders = def_tile["armies"]
    on_hill = def_tile["terrain"] == "hill"
    def_tech = TECH_FORTIFICATION_BONUS if def_tile["owner"] in SIDES and has_tech(
        position, def_tile["owner"], "fortification"
    ) else 0
    def_relic = _relic_bonus(def_tile, def_tile["owner"], "defense") if def_tile["owner"] in SIDES else 0

    while True:
        result = resolve_attack(
            atk,
            defenders,
            on_hill,
            roller.randint(1, 6),
            roller.randint(1, 6),
            defender_relic_bonus=def_relic,
            defender_tech_bonus=def_tech,
        )
        if result["winner"] == "attacker":
            defenders = max(0, defenders - result["defender_losses"])
            if defenders == 0:
                break
        else:
            atk = max(0, atk - result["attacker_losses"])
            if atk == 0:
                break
        if atk <= defenders:
            break

    atk_tile["barbarians"] = atk
    if atk == 0:
        atk_tile["camp"] = False  # a wiped camp's stack is gone for good
    if is_militia:
        # 0300: the surviving militia lives in town["militia"] only. Writing it
        # into `armies` as well put armies on an ownerless tile, which
        # normalise_position rejects ("Neutral militia town ... cannot have armies").
        def_tile["town"]["militia"] = defenders
    else:
        def_tile["armies"] = defenders
    # 0312: a stack that takes losses cannot keep more spent armies than it has.
    def_tile["spent"] = min(def_tile.get("spent", 0), def_tile["armies"])

    if defenders == 0 and atk > 0:
        # The barbarians take the tile.
        def_tile["owner"] = None
        def_tile["armies"] = 0
        def_tile["moved"] = False
        def_tile["spent"] = 0
        def_tile["built_armies"] = 0
        if def_tile["town"] is not None:
            def_tile["town"]["militia"] = 0  # occupied: no income until retaken
        def_tile["barbarians"] = atk
        def_tile["camp"] = False
        atk_tile["barbarians"] = 0
        if atk_tile["camp"]:
            atk_tile["camp"] = False


def barbarian_turn(position: dict, roller=None) -> list[dict]:
    """Move every barbarian stack one tile toward its nearest target.

    Runs after each player's turn. Every stack moves, whether or not either
    seat has revealed it (0392 iteration 8, Stephen's server-computed-END
    decision): the phase must not depend on two clients' fog bookkeeping, and a
    seat's filtered view already hides what it may not see. Each stack steps
    toward the nearest player stack or town and assaults if it lands on one.
    Returns one record per movement for logging; the engine's own state is what
    matters.

    0392: the "revealed only" rule this replaced moved different stacks on the
    page and on the server whenever the two disagreed about a reveal set, which
    refused legitimate end-of-turn boards. The rule is now fog-independent.
    """
    grid = position["grid"]
    # PC-02: the same board-before-the-phase + "BARBARIANS" seed the page uses.
    roller = roller if roller is not None else shared_rng.dice_rng("BARBARIANS", position)
    events: list[dict] = []
    arrived: set[str] = set()  # a stack moves at most once per phase
    for src in board_names(grid):
        tile = grid[src]
        if tile.get("barbarians", 0) <= 0 or src in arrived:
            continue
        targets = _town_barbs_targets(position)
        target = _nearest_target(position, src, targets)
        if target is None:
            break
        dst = _step_toward(position, src, target)
        if dst is None:
            events.append({"from": src, "to": None, "target": target})
            continue
        if grid[dst].get("barbarians", 0) > 0:
            continue  # barbarian stacks do not fight each other
        if _is_attack_target(grid[dst], None) or (
            grid[dst]["town"] is not None and grid[dst]["owner"] in SIDES
        ):
            before = grid[dst].get("barbarians", 0)
            _barbarians_attack(position, src, dst, roller)
            if grid[dst].get("barbarians", 0) > 0:
                arrived.add(dst)  # the surviving stack occupies dst now
            events.append({"from": src, "to": dst, "target": target, "attacked": True,
                           "barbarians_before": before})
            continue
        # Plain step: keep the stack, leave the old tile an ordinary plain.
        count = tile["barbarians"]
        tile["barbarians"] = 0
        tile["camp"] = False
        grid[dst]["barbarians"] = count
        grid[dst]["camp"] = False
        grid[dst]["owner"] = None
        grid[dst]["armies"] = 0
        grid[dst]["spent"] = 0
        grid[dst]["moved"] = False
        arrived.add(dst)
        events.append({"from": src, "to": dst, "target": target})
    return events


def _format_cell(tile: dict, hidden: bool = False) -> str:
    """Format one board cell concisely for text rendering."""
    if hidden:
        return "?"
    barbs = tile.get("barbarians", 0)
    if barbs > 0:
        if tile.get("camp"):
            return f"b{barbs}c"
        if tile["terrain"] == "town":
            return f"b{barbs}t"
        return f"b{barbs}"
    owner = tile["owner"]
    terrain = tile["terrain"]
    armies = tile["armies"]
    suffix = "~" if (tile["moved"] or tile.get("built_armies", 0) > 0) else ""
    if owner is None:
        if terrain == "hill":
            return "H"
        if terrain == "town":
            return f"T{tile['town']['militia']}"
        return "."
    if terrain == "capital":
        cap = tile["capital"]
        tag = "*" if cap == owner else f"*{cap}"
        return f"{owner}{armies}{tag}{suffix}"
    if terrain == "town":
        return f"{owner}{armies}T{suffix}"
    if terrain == "hill":
        return f"{owner}{armies}H{suffix}"
    return f"{owner}{armies}{suffix}"


def describe(position: dict, viewer: str | None = None) -> str:
    """Return a compact text representation of the board for prompts.

    With a `viewer` side, hidden tiles print as "?" -- the model's copy of the
    board is then exactly what that side may see, never the hidden contents.
    """
    grid = position["grid"]
    seen = revealed_tiles(position, viewer) if viewer in SIDES else None
    cols = COLS[: max(COLS.index(n[0]) for n in grid) + 1]
    rows = ROWS[: max(ROWS.index(n[1]) for n in grid) + 1]
    lines = ["   " + " ".join(f"{col:<5}" for col in cols).rstrip()]
    for row in rows:
        cells = []
        for col in cols:
            name = f"{col}{row}"
            hidden = seen is not None and name not in seen
            cells.append(f"{_format_cell(grid[name], hidden):<5}")
        lines.append(f" {row} " + " ".join(cells).rstrip())
    return "\n".join(lines)


def treasure_summary(position: dict) -> str:
    """One line naming every treasure still on the board, for the prompt.

    The page marks treasure tiles on its own board; this is so the model can see
    them too, and knows whose relic is whose.
    """
    parts: list[str] = []
    for name in board_names(position["grid"]):
        tile = position["grid"][name]
        treasure = _treasure_of(tile)
        if treasure is None:
            continue
        if treasure["kind"] == "gold":
            parts.append(f"{name} gold cache (+{TREASURE_GOLD} gold on claim)")
        elif treasure["kind"] == "armies":
            parts.append(f"{name} reinforcements (+{TREASURE_ARMIES} armies on claim)")
        else:
            holder = tile["owner"] or "unheld"
            parts.append(
                f"{name} {treasure['bonus']} relic (+{RELIC_BONUS} to its holder's "
                f"{treasure['bonus']} on that tile; held by {holder})"
            )
    if not parts:
        return ""
    return "TREASURES: " + "; ".join(parts) + "."


def selftest() -> int:
    """Run all engine self-tests, print per-scenario results, and return failure count."""
    failures = 0

    def check(name: str, fn) -> None:
        nonlocal failures
        try:
            fn()
            print(f"PASS: {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL: {name} -> {exc}")
        except Exception as exc:
            failures += 1
            print(f"FAIL: {name} -> {type(exc).__name__}: {exc}")

    def test_initial_legal_moves() -> None:
        pos = initial_position("v1.0")
        moves = legal_moves(pos)
        expected = [
            # Research is legal at the start of the turn: 10 gold affords the
            # two 10-gold techs, not the 15-gold ones.
            "T smithing",
            "T fortification",
            "T siege",
            "B B5 1",
            "B B5 2",
            "M B5 B4 1",
            "M B5 B4 2",
            "M B5 B4 3",
            "M B5 A5 1",
            "M B5 A5 2",
            "M B5 A5 3",
            "M B5 C5 1",
            "M B5 C5 2",
            "M B5 C5 3",
            "END",
        ]
        assert moves == expected, f"Expected {expected}, got {moves}"
        assert "B B5 1" in moves and "M B5 A5 1" in moves and "M B5 C5 1" in moves
        assert not any(m.startswith("M E1 ") for m in moves), "Rival E1 moved on S turn"
        rival_pos = apply_move(pos, "END")
        rival_moves = legal_moves(rival_pos)
        assert "M E1 D1 3" in rival_moves, "Expected rival attack from E1 to D1"

    def test_builds_validation() -> None:
        pos = initial_position("v1.0")
        assert not is_legal(pos, "B B5 0")
        assert not is_legal(pos, "B B5 3")
        assert not is_legal(pos, "B A5 1")
        assert not is_legal(pos, "B D1 1")
        assert not is_legal(pos, "B Z9 1")
        assert not is_legal(pos, "BAD MOVE")
        pos2 = apply_move(pos, "B B5 2")
        assert pos2["gold"]["S"] == 0
        assert pos2["grid"]["B5"]["armies"] == 5
        assert pos["gold"]["S"] == 10 and pos["grid"]["B5"]["armies"] == 3

        # Build at owned town
        pos_town = copy.deepcopy(pos)
        pos_town["grid"]["D1"]["owner"] = "S"
        pos_town["grid"]["D1"]["town"]["militia"] = 0
        assert is_legal(pos_town, "B D1 2")
        pos_town2 = apply_move(pos_town, "B D1 2")
        assert pos_town2["grid"]["D1"]["armies"] == 2

    def test_moved_and_built_flags() -> None:
        pos = initial_position("v1.0")
        pos_m = apply_move(pos, "M B5 B4 2")
        # 0312 count model: the two arrivals are spent, the army left behind is not.
        assert pos_m["grid"]["B4"]["spent"] == 2
        assert pos_m["grid"]["B4"]["moved"] is True
        assert pos_m["grid"]["B5"]["spent"] == 0
        assert pos_m["grid"]["B5"]["moved"] is False
        assert not any(m.startswith("M B4 ") for m in legal_moves(pos_m))
        # A split stack's remainder can still move (Stephen's playtest case),
        # and only the remainder: the tile holds 1 fresh army.
        assert "M B5 B4 1" in legal_moves(pos_m)
        assert not any(m in legal_moves(pos_m) for m in ("M B5 B4 2", "M B5 B4 3"))

        pos_b = apply_move(pos, "B B5 1")
        assert pos_b["grid"]["B5"]["built"] is True
        assert pos_b["grid"]["B5"]["built_armies"] == 1
        # Only the army raised this turn is immobile: B5 now holds 4 armies, of
        # which 1 was just built, so moves of 1..3 are still legal and 4 is not.
        moves_b = legal_moves(pos_b)
        assert "M B5 B4 3" in moves_b, moves_b
        assert "M B5 B4 4" not in moves_b, moves_b
        # After END the new army is mobile too.
        pos_after = apply_move(pos_b, "END")
        assert pos_after["grid"]["B5"]["built_armies"] == 0
        pos_r = apply_move(pos_after, "END")
        assert "M B5 B4 4" in legal_moves(pos_r), legal_moves(pos_r)

    def test_captured_town_build_restriction() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["D2"]["owner"] = "S"
        pos["grid"]["D2"]["armies"] = 3
        pos["grid"]["D1"]["town"]["militia"] = 0  # empty neutral town
        pos2 = apply_move(pos, "M D2 D1 2")
        assert pos2["grid"]["D1"]["owner"] == "S"
        assert "D1" in pos2["captured_this_turn"]
        assert not is_legal(pos2, "B D1 1"), "Cannot build at town captured this turn"
        pos_r = apply_move(pos2, "END")
        pos_s_next = apply_move(pos_r, "END")
        assert pos_s_next["captured_this_turn"] == []
        assert is_legal(pos_s_next, "B D1 1"), "Should be able to build at D1 next turn"

    def test_splitting_and_vacating() -> None:
        pos = initial_position("v1.0")
        moves = legal_moves(pos)
        assert all(f"M B5 B4 {k}" in moves for k in (1, 2, 3))
        assert "M B5 B4 4" not in moves
        assert pos["grid"]["D1"]["owner"] is None
        pos_vac = apply_move(pos, "M B5 B4 3")
        assert pos_vac["grid"]["B5"]["armies"] == 0
        assert pos_vac["grid"]["B5"]["owner"] == "S"
        assert pos_vac["grid"]["B4"]["armies"] == 3
        assert pos_vac["grid"]["B4"]["owner"] == "S"
        pos_r = apply_move(pos_vac, "END")
        pos_s2 = apply_move(pos_r, "END")
        s2_moves = legal_moves(pos_s2)
        b4_moves = [m for m in s2_moves if m.startswith("M B4 ")]
        assert "M B4 B3 3" in b4_moves
        pos_one = copy.deepcopy(pos_s2)
        pos_one["grid"]["B4"]["armies"] = 1
        assert is_legal(pos_one, "M B4 A4 1")
        assert not is_legal(pos_one, "M B4 A4 2")

    def test_resolve_attack() -> None:
        # Margin 1 -> loser loses 1
        r1 = resolve_attack(3, 2, False, 4, 4)
        assert r1 == {
            "attacker_total": 7,
            "defender_total": 6,
            "margin": 1,
            "winner": "attacker",
            "attacker_losses": 0,
            "defender_losses": 1,
        }
        # Margin 3 -> loser loses 2 (1 + floor(3/3))
        r2 = resolve_attack(4, 2, False, 5, 4)
        assert r2["margin"] == 3 and r2["winner"] == "attacker" and r2["defender_losses"] == 2
        # Losses scale with the margin: 1 + floor(margin/3)
        for margin, expected in ((1, 1), (2, 1), (3, 2), (5, 2), (6, 3), (9, 4), (12, 5)):
            r = resolve_attack(10 + margin, 10, False, 1, 1)
            assert r["margin"] == margin, (margin, r)
            assert r["defender_losses"] == expected, (margin, r)
        # Tie -> defender wins, attacker loses 1
        r3 = resolve_attack(2, 2, False, 3, 3)
        assert r3["winner"] == "defender" and r3["attacker_losses"] == 1 and r3["defender_losses"] == 0
        # Hill +1 -> tie becomes defender win; margin 3 -> attacker loses 2
        r4 = resolve_attack(2, 2, True, 4, 3)
        assert r4["defender_total"] == 6 and r4["winner"] == "defender" and r4["attacker_losses"] == 1
        r5 = resolve_attack(1, 2, True, 1, 2)
        assert r5["attacker_total"] == 2 and r5["defender_total"] == 5 and r5["attacker_losses"] == 2
        # Support adds to attacker total
        r6 = resolve_attack(2, 3, False, 3, 3, support_armies=2)
        assert r6["attacker_total"] == 7 and r6["defender_total"] == 6 and r6["winner"] == "attacker"

    def test_combat_advance_and_pincer() -> None:
        # Near parity on Crossroads (militia 2): round 1 wins by 1, round 2 loses
        # by 3, then the stop rule breaks the assault off (1 vs 1 is not >).
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["B4"]["owner"] = "S"
        pos["grid"]["B4"]["armies"] = 3
        class FixedRng(random.Random):
            def __init__(self, seq):
                super().__init__(0)
                self._it = iter(seq)
            def randint(self, a, b):
                return next(self._it)

        pos_surv = apply_move(pos, "M B4 B3 3", rng=FixedRng([2, 2, 1, 6]))
        assert pos_surv["grid"]["B3"]["owner"] is None
        assert pos_surv["grid"]["B3"]["town"]["militia"] == 1
        assert pos_surv["grid"]["B4"]["armies"] == 1  # lost 2 in the second round
        # Every army that fought is spent, so the survivor cannot move again.
        assert pos_surv["grid"]["B4"]["spent"] == 1
        assert pos_surv["grid"]["B4"]["moved"] is True
        assert not any(m.startswith("M B4 ") for m in legal_moves(pos_surv))

        # Pincer win: main advances, support stays put and marked moved
        pos_p = copy.deepcopy(initial_position("v1.0"))
        pos_p["grid"]["B4"]["owner"] = "S"
        pos_p["grid"]["B4"]["armies"] = 2
        pos_p["grid"]["C3"]["owner"] = "S"
        pos_p["grid"]["C3"]["armies"] = 2
        pos_win = apply_move(pos_p, "M B4 B3 2 + C3 2", rng=FixedRng([6, 1]))
        assert pos_win["grid"]["B3"]["owner"] == "S"
        assert pos_win["grid"]["B3"]["armies"] == 2
        assert pos_win["grid"]["B4"]["armies"] == 0
        assert pos_win["grid"]["C3"]["armies"] == 2
        assert pos_win["grid"]["C3"]["moved"] is True

    def test_assault_margin_wipe_and_destruction() -> None:
        # A big stack wipes a small garrison in one round and moves in with no losses.
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["B4"]["owner"] = "S"
        pos["grid"]["B4"]["armies"] = 12

        class SeqRng(random.Random):
            def __init__(self, seq):
                super().__init__(0)
                self._it = iter(seq)
            def randint(self, a, b):
                return next(self._it)

        wiped = apply_move(pos, "M B4 B3 12", rng=SeqRng([4, 1]))
        assert wiped["grid"]["B3"]["owner"] == "S"
        assert wiped["grid"]["B3"]["armies"] == 12
        assert wiped["grid"]["B3"]["town"]["militia"] == 0
        assert wiped["grid"]["B4"]["armies"] == 0
        # A vacated tile has no armies left to spend; the taken tile's whole
        # garrison is spent, which is what the count model needs to say.
        assert wiped["grid"]["B4"]["spent"] == 0
        assert wiped["grid"]["B3"]["spent"] == 12
        assert not any(m.startswith("M B3 ") for m in legal_moves(wiped))
        assert wiped["captured_this_turn"] == ["B3"]

        # A hopeless assault is destroyed: the stack is gone and still marked moved.
        pos2 = copy.deepcopy(initial_position("v1.0"))
        pos2["grid"]["B4"]["owner"] = "S"
        pos2["grid"]["B4"]["armies"] = 1
        dead = apply_move(pos2, "M B4 B3 1", rng=SeqRng([1, 6]))
        assert dead["grid"]["B4"]["armies"] == 0
        assert dead["grid"]["B4"]["spent"] == 0  # vacated: nothing left to spend
        assert dead["grid"]["B3"]["town"]["militia"] == 2  # untouched: the attacker lost the round
        assert dead["grid"]["B3"]["owner"] is None

    def test_income_and_turn_handoff() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["A5"]["owner"] = "S"  # hill (+2)
        pos["grid"]["C5"]["owner"] = "S"  # plain (+2)
        pos["grid"]["E5"]["owner"] = "S"  # town (+4)
        pos["grid"]["E5"]["town"]["militia"] = 0
        pos["grid"]["B5"]["moved"] = True
        pos["grid"]["B5"]["built"] = True
        pos["captured_this_turn"] = ["E5"]
        pos_r = apply_move(pos, "END")
        assert pos_r["gold"]["S"] == 10 + 5 + 4 + 2 + 2
        assert pos_r["side"] == "R"
        assert pos_r["turn"] == 1
        assert pos_r["grid"]["B5"]["moved"] is False
        assert pos_r["grid"]["B5"]["built"] is False
        assert pos_r["captured_this_turn"] == []
        pos_s2 = apply_move(pos_r, "END")
        assert pos_s2["side"] == "S"
        assert pos_s2["turn"] == 2
        assert pos_s2["gold"]["R"] == 10 + 5

    def test_win_condition() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["E2"]["owner"] = "S"
        pos["grid"]["E2"]["armies"] = 6
        pos["grid"]["E1"]["armies"] = 1
        # Let's use explicit roll sequence: attacker 6, defender 1 -> 12 vs 2 -> loss 2 -> 0 def
        class SeqRng(random.Random):
            def __init__(self, seq):
                super().__init__(0)
                self._it = iter(seq)
            def randint(self, a, b):
                return next(self._it)

        pos_won = apply_move(pos, "M E2 E1 6", rng=SeqRng([6, 1]))
        assert winner(pos_won) == "S"
        assert legal_moves(pos_won) == []

    def test_bounds_full_turns_and_normalise() -> None:
        pos = initial_position("v1.0")
        for _ in range(2):
            # Full round: S turn then R turn
            s_move = next(m for m in legal_moves(pos) if m.startswith("M "))
            pos = apply_move(pos, s_move)
            pos = apply_move(pos, "END")
            r_move = next(m for m in legal_moves(pos) if m.startswith("M "))
            pos = apply_move(pos, r_move)
            pos = apply_move(pos, "END")
        assert pos["turn"] == 3
        for s in SIDES:
            owned = sum(1 for t in pos["grid"].values() if t["owner"] == s)
            assert owned <= 30
        assert len(pos["grid"]) == 30

        # Normalise from 'board' as a list of rows, in that board's own shape
        cols = sorted({n[0] for n in pos["grid"]})
        rws = sorted({n[1] for n in pos["grid"]})
        rows = [[copy.deepcopy(pos["grid"][f"{c}{r}"]) for c in cols] for r in rws]
        loose = {"side": "s", "gold": pos["gold"], "board": rows}
        norm = normalise_position(loose)
        assert norm["side"] == "S" and len(norm["grid"]) == 30
        try:
            normalise_position({"side": "X", "gold": {"S": 0, "R": 0}, "grid": {}})
            raise AssertionError("Expected ValueError for bad position")
        except ValueError:
            pass

    # --- 0285: treasures (gold, reinforcements, relics) --------------------

    def test_treasure_shape_validation() -> None:
        base = initial_position("v1.0")
        for treasure in (
            {"kind": "gems"},
            {"kind": "gold", "bonus": "attack"},
            {"kind": "relic"},
            {"kind": "relic", "bonus": "speed"},
            {"kind": True},
            "gold",
        ):
            raw = copy.deepcopy(base)
            raw["grid"]["C4"]["treasure"] = treasure
            try:
                normalise_position(raw)
                raise AssertionError(f"{treasure!r} was accepted as a treasure")
            except ValueError:
                pass
        # The three legal shapes survive a normalise round-trip, and case and
        # padding are normalised rather than echoed.
        raw = copy.deepcopy(base)
        raw["grid"]["C4"]["treasure"] = {"kind": " Gold "}
        raw["grid"]["D3"]["treasure"] = {"kind": "armies", "bonus": None}
        raw["grid"]["E2"]["treasure"] = {"kind": "relic", "bonus": "Defense"}
        pos = normalise_position(raw)
        assert pos["grid"]["C4"]["treasure"] == {"kind": "gold", "bonus": None}
        assert pos["grid"]["D3"]["treasure"] == {"kind": "armies", "bonus": None}
        assert pos["grid"]["E2"]["treasure"] == {"kind": "relic", "bonus": "defense"}
        assert pos["grid"]["A1"]["treasure"] is None
        # A tile that never carried one normalises to None, not to a missing key.
        assert "treasure" in pos["grid"]["B5"]

    def test_gold_claim_is_exactly_ten_once() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["B4"]["treasure"] = {"kind": "gold", "bonus": None}
        assert _is_attack_target(pos["grid"]["B4"], "S") is False
        after = apply_move(pos, "M B5 B4 2")
        assert after["gold"]["S"] == 20, after["gold"]
        assert after["gold"]["R"] == 10
        assert after["grid"]["B4"]["terrain"] == "plain"
        assert after["grid"]["B4"]["owner"] == "S" and after["grid"]["B4"]["armies"] == 2
        assert after["grid"]["B4"]["treasure"] is None
        # The tile is an ordinary owned plain now: nothing more to claim.
        later = apply_move(apply_move(after, "END"), "END")
        purse = later["gold"]["S"]
        again = apply_move(later, "M B4 B3 2")
        assert again["gold"]["S"] == purse, (purse, again["gold"])

    def test_armies_claim_joins_the_stack() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["C5"]["treasure"] = {"kind": "armies", "bonus": None}
        after = apply_move(pos, "M B5 C5 2")
        assert after["grid"]["C5"]["owner"] == "S"
        assert after["grid"]["C5"]["armies"] == 5, after["grid"]["C5"]  # 2 moved in + 3
        assert after["grid"]["C5"]["treasure"] is None
        assert after["gold"]["S"] == 10  # reinforcements are armies, not gold

    def test_relic_bonus_shifts_totals_and_margin() -> None:
        # Same armies, same rolls: the +2 is what turns a tie into a win.
        plain = resolve_attack(2, 2, False, 6, 6)
        assert plain["winner"] == "defender" and plain["attacker_losses"] == 1
        with_attack = resolve_attack(2, 2, False, 6, 6, attacker_relic_bonus=RELIC_BONUS)
        assert with_attack["attacker_total"] == plain["attacker_total"] + 2
        assert with_attack["winner"] == "attacker" and with_attack["margin"] == 2
        with_defense = resolve_attack(2, 2, False, 6, 6, defender_relic_bonus=RELIC_BONUS)
        assert with_defense["defender_total"] == plain["defender_total"] + 2
        assert with_defense["winner"] == "defender" and with_defense["margin"] == 2

    def test_attack_relic_changes_a_live_combat() -> None:
        class SeqRng(random.Random):
            def __init__(self, seq):
                super().__init__(0)
                self._it = iter(seq)

            def randint(self, a, b):
                return next(self._it)

        def board(relic: bool) -> dict:
            pos = copy.deepcopy(initial_position("v1.0"))
            pos["grid"]["B4"].update({"owner": "S", "armies": 2})
            pos["grid"]["A4"].update({"owner": "R", "armies": 2})
            if relic:
                pos["grid"]["B4"]["treasure"] = {"kind": "relic", "bonus": "attack"}
            return pos

        rolls = [6, 6, 6, 6]
        without = apply_move(board(False), "M B4 A4 2", rng=SeqRng(rolls))
        assert without["grid"]["A4"]["owner"] == "R", without["grid"]["A4"]
        assert without["grid"]["B4"]["armies"] == 1
        with_relic = apply_move(board(True), "M B4 A4 2", rng=SeqRng(rolls))
        assert with_relic["grid"]["A4"]["owner"] == "S", with_relic["grid"]["A4"]
        # The relic stays put and belongs to whoever holds B4 (still S).
        assert with_relic["grid"]["B4"]["treasure"] == {"kind": "relic", "bonus": "attack"}

    def test_relic_transfers_with_the_tile() -> None:
        class SeqRng(random.Random):
            def __init__(self, seq):
                super().__init__(0)
                self._it = iter(seq)

            def randint(self, a, b):
                return next(self._it)

        pos = copy.deepcopy(initial_position("v1.0"))
        pos["grid"]["A4"].update({"owner": "R", "armies": 1})
        pos["grid"]["A4"]["treasure"] = {"kind": "relic", "bonus": "defense"}
        pos["grid"]["B4"].update({"owner": "S", "armies": 6})
        assert _relic_bonus(pos["grid"]["A4"], "R", "defense") == RELIC_BONUS
        taken = apply_move(pos, "M B4 A4 6", rng=SeqRng([6, 1]))
        assert taken["grid"]["A4"]["owner"] == "S", taken["grid"]["A4"]
        assert taken["grid"]["A4"]["treasure"] == {"kind": "relic", "bonus": "defense"}
        assert _relic_bonus(taken["grid"]["A4"], "R", "defense") == 0
        assert _relic_bonus(taken["grid"]["A4"], "S", "defense") == RELIC_BONUS

        # The next combat on that tile carries the NEW holder's +2: R attacks the
        # stack standing on the relic and loses 2 armies instead of 1.
        after = apply_move(taken, "END")  # the capture was S's action: R is next
        assert after["side"] == "R"

        def counter(with_relic: bool):
            p = copy.deepcopy(after)
            if not with_relic:
                p["grid"]["A4"]["treasure"] = None
            p["grid"]["A3"].update({"owner": "R", "armies": 5})
            return apply_move(p, "M A3 A4 5", rng=SeqRng([1, 1]))

        lost_plain = 5 - counter(False)["grid"]["A3"]["armies"]
        lost_relic = 5 - counter(True)["grid"]["A3"]["armies"]
        assert lost_plain == 1, lost_plain
        assert lost_relic == 2, lost_relic

    def test_treasure_summary_names_every_tile() -> None:
        pos = copy.deepcopy(initial_position("v1.0"))
        assert treasure_summary(pos) == ""
        pos["grid"]["C4"]["treasure"] = {"kind": "gold", "bonus": None}
        pos["grid"]["D3"]["treasure"] = {"kind": "armies", "bonus": None}
        pos["grid"]["E2"]["treasure"] = {"kind": "relic", "bonus": "attack"}
        pos["grid"]["E2"].update({"owner": "R", "armies": 2})
        text = treasure_summary(pos)
        assert "C4 gold cache" in text and "D3 reinforcements" in text
        assert "E2 attack relic" in text and "held by R" in text

    check("initial_legal_moves", test_initial_legal_moves)
    check("builds_validation", test_builds_validation)
    check("moved_and_built_flags", test_moved_and_built_flags)
    check("captured_town_build_restriction", test_captured_town_build_restriction)
    check("splitting_and_vacating", test_splitting_and_vacating)
    check("resolve_attack", test_resolve_attack)
    check("combat_advance_and_pincer", test_combat_advance_and_pincer)
    check("assault_margin_wipe_and_destruction", test_assault_margin_wipe_and_destruction)
    check("income_and_turn_handoff", test_income_and_turn_handoff)
    def test_diagram_cell_input() -> None:
        raw = {
            "side": "S",
            "gold": 10,
            "grid": [
                [".", "H", ".", "T1", "R3*", "H"],
                [".", ".", "H", ".", ".", "."],
                [".", "T2", ".", ".", ".", "."],
                [".", ".", ".", "H", ".", "."],
                ["H", "S3*", ".", ".", "T1", "."],
            ],
        }
        pos = normalise_position(raw)
        assert pos["gold"] == {"S": 10, "R": 0}
        assert pos["grid"]["B5"]["capital"] == "S" and pos["grid"]["B5"]["armies"] == 3
        assert pos["grid"]["B3"]["town"]["militia"] == 2
        assert legal_moves(pos) == legal_moves(initial_position("v1.0"))
        assert is_legal(pos, "M B5 B4 3")

    check("diagram_cell_input", test_diagram_cell_input)
    check("treasure_shape_validation", test_treasure_shape_validation)
    check("gold_claim_is_exactly_ten_once", test_gold_claim_is_exactly_ten_once)
    check("armies_claim_joins_the_stack", test_armies_claim_joins_the_stack)
    check("relic_bonus_shifts_totals_and_margin", test_relic_bonus_shifts_totals_and_margin)
    check("attack_relic_changes_a_live_combat", test_attack_relic_changes_a_live_combat)
    check("relic_transfers_with_the_tile", test_relic_transfers_with_the_tile)
    check("treasure_summary_names_every_tile", test_treasure_summary_names_every_tile)
    # --- 0292: the 7x7 board (v1.1) ---------------------------------------

    def test_v11_board_shape() -> None:
        pos = initial_position()
        grid = pos["grid"]
        assert len(grid) == 49, len(grid)
        assert sorted(grid) == sorted(f"{c}{r}" for r in ROWS for c in COLS)
        hills = {n for n, t in grid.items() if t["terrain"] == "hill"}
        assert hills == {"B1", "C2", "D4", "F1", "A5", "D6", "G3"}, hills
        towns = [(t["town"]["name"], t["town"]["militia"]) for t in grid.values() if t["town"]]
        assert sorted(towns) == sorted(
            [("Northford", 1), ("Crossroads", 2), ("Southmere", 1), ("Millbrook", 1)]
        ), towns
        assert all(t["terrain"] != "hill" for t in grid.values() if t["town"])
        caps = [(n, t["capital"], t["armies"]) for n, t in grid.items() if t["capital"]]
        assert len(caps) == 2, caps
        assert {c[1] for c in caps} == {"S", "R"}
        rows = sorted(int(c[0][1]) for c in caps)
        assert (rows[0] in (1, 2)) and (rows[1] in (6, 7)), rows
        (a, _), (b, _) = [(c[0], c[1]) for c in caps]
        dist = abs(COLS.index(a[0]) - COLS.index(b[0])) + abs(int(a[1]) - int(b[1]))
        assert dist >= 5, dist
        assert all(c[2] == 3 for c in caps)
        assert all(t["terrain"] != "hill" for t in grid.values() if t["capital"])

    def test_v11_neighbours_and_bounds() -> None:
        pos = initial_position()
        assert _neighbors_in(pos["grid"], "G7") == ["G6", "F7"]
        assert _neighbors_in(pos["grid"], "A1") == ["A2", "B1"]
        assert len(_neighbors_in(pos["grid"], "D4")) == 4

    def test_legacy_board_still_loads() -> None:
        old = initial_position("v1.0")
        assert len(old["grid"]) == 30
        norm = normalise_position(copy.deepcopy(old))
        assert len(norm["grid"]) == 30
        # A 6x5 board's corner has an empty neighbourhood on the 7x7 lattice.
        assert _neighbors_in(norm["grid"], "F5") == ["F4", "E5"]
        # ...and every move it offers is well-formed for the v1.1 grammar too.
        assert all(is_legal(norm, m) for m in legal_moves(norm)[:5])
        ragged = copy.deepcopy(old)
        del ragged["grid"]["F5"]
        try:
            normalise_position(ragged)
            raise AssertionError("a 29-tile board was accepted")
        except ValueError:
            pass

    def test_town_growth_on_turn_three() -> None:
        pos = initial_position()
        start = {n: t["town"]["militia"] for n, t in pos["grid"].items() if t["town"]}
        for _ in range(2):  # two full rounds end on turn 3
            pos = apply_move(pos, "END")
            pos = apply_move(pos, "END")
        assert pos["turn"] == 3, pos["turn"]
        after = {n: t["town"]["militia"] for n, t in pos["grid"].items() if t["town"]}
        assert after == {n: min(4, m + 1) for n, m in start.items()}, (start, after)

    def test_town_growth_caps_at_four() -> None:
        pos = initial_position()
        pos["grid"]["D1"]["town"]["militia"] = 4
        for _ in range(2):
            pos = apply_move(pos, "END")
            pos = apply_move(pos, "END")
        assert pos["turn"] == 3
        assert pos["grid"]["D1"]["town"]["militia"] == 4

    # --- 0292b: tech tree -------------------------------------------------

    def test_research_cost_and_one_per_turn() -> None:
        pos = initial_position("v1.1")
        pos["gold"]["S"] = 40
        assert "T banking" in legal_moves(pos)
        after = apply_move(pos, "T banking")
        assert after["gold"]["S"] == 40 - TECH_COST["banking"]
        assert after["techs"]["S"] == ["banking"]
        assert after["researched_this_turn"] == ["banking"]
        # A second tech in the same turn is illegal even with gold to spare.
        try:
            apply_move(after, "T smithing")
            raise AssertionError("a second tech in one turn was accepted")
        except ValueError:
            pass
        assert not any(m.startswith("T ") for m in legal_moves(after))
        # Already-researched techs never reappear, and the ban expires at END.
        nxt = apply_move(after, "END")
        assert "T smithing" in legal_moves(nxt)
        assert "T banking" not in legal_moves(nxt)

    def test_research_any_time_in_turn() -> None:
        # 0297: research is legal after a build and after a move, still once per
        # turn, still paid at once, still only on your own turn.
        pos = initial_position("v1.1")
        pos["gold"]["S"] = 40
        built = apply_move(pos, "B B2 1")
        after_build = apply_move(built, "T smithing")
        assert after_build["techs"]["S"] == ["smithing"]
        assert after_build["gold"]["S"] == 40 - BUILD_COST - TECH_COST["smithing"]
        moved = apply_move(pos, "M B2 B3 1")
        after_move = apply_move(moved, "T banking")
        assert after_move["techs"]["S"] == ["banking"]
        # A second research in the same turn is still refused.
        try:
            apply_move(after_move, "T smithing")
            raise AssertionError("a second tech in one turn was accepted")
        except ValueError:
            pass
        # The other side cannot research on our turn.
        assert can_research(pos, "R", "smithing")[0] is False

    def test_smithing_flips_a_tie_to_a_round_win() -> None:
        # 5 + 4 vs 5 + 4 is a tie: the defender holds. Smithing's +1 wins it.
        plain = resolve_attack(5, 5, False, 4, 4)
        assert plain["winner"] == "defender" and plain["margin"] == 0
        with_tech = resolve_attack(5, 5, False, 4, 4, attacker_tech_bonus=TECH_SMITHING_BONUS)
        assert with_tech["winner"] == "attacker" and with_tech["defender_losses"] == 1

    def test_fortification_flips_a_tie_to_a_hold() -> None:
        plain = resolve_attack(5, 5, False, 4, 4)  # tie -> defender holds
        assert plain["attacker_losses"] == 1
        # A defender with Fortification beats a 1-point attacker margin.
        held = resolve_attack(5, 5, False, 5, 4, defender_tech_bonus=TECH_FORTIFICATION_BONUS)
        assert held["winner"] == "defender" and held["attacker_losses"] == 1

    def test_tech_and_relic_bonuses_stack() -> None:
        both = resolve_attack(
            4, 6, False, 3, 3,
            attacker_relic_bonus=RELIC_BONUS,
            attacker_tech_bonus=TECH_SMITHING_BONUS,
        )
        assert both["attacker_total"] == 4 + 3 + RELIC_BONUS + TECH_SMITHING_BONUS

    def test_logistics_two_tile_move() -> None:
        pos = initial_position("v1.1")  # capital B2, stack 3
        assert "M B2 B4 1" not in legal_moves(pos)
        assert not is_legal(pos, "M B2 B4 1")
        fast = copy.deepcopy(pos)
        fast["techs"]["S"] = ["logistics"]
        fast = normalise_position(fast)
        assert is_legal(fast, "M B2 B4 1"), "logistics did not open range 2"
        moved = apply_move(fast, "M B2 B4 1")
        assert moved["grid"]["B4"]["armies"] == 1
        # The two-tile mover is spent: no assault from it this turn.
        assert not any(m.startswith("M B4 ") for m in legal_moves(moved))
        # A two-tile move never lands on a defended tile.
        assert not is_legal(fast, "M B2 D2 1") or not _is_attack_target(fast["grid"]["D2"], "S")

    def test_banking_raises_town_income() -> None:
        pos = initial_position("v1.1")
        pos["grid"]["D1"]["owner"] = "S"
        pos["grid"]["C5"]["owner"] = "S"
        plain = _compute_income(pos, "S")
        with_bank = copy.deepcopy(pos)
        with_bank["techs"]["S"] = ["banking"]
        assert _compute_income(with_bank, "S") == plain + 2  # two owned towns

    check("win_condition", test_win_condition)
    check("bounds_full_turns_and_normalise", test_bounds_full_turns_and_normalise)
    check("town_growth_on_turn_three", test_town_growth_on_turn_three)
    check("town_growth_caps_at_four", test_town_growth_caps_at_four)
    check("research_cost_and_one_per_turn", test_research_cost_and_one_per_turn)
    check("research_any_time_in_turn", test_research_any_time_in_turn)
    check("smithing_flips_a_tie_to_a_round_win", test_smithing_flips_a_tie_to_a_round_win)
    check("fortification_flips_a_tie_to_a_hold", test_fortification_flips_a_tie_to_a_hold)
    check("tech_and_relic_bonuses_stack", test_tech_and_relic_bonuses_stack)
    check("logistics_two_tile_move", test_logistics_two_tile_move)
    check("banking_raises_town_income", test_banking_raises_town_income)

    try:
        import agent_core  # type: ignore

        print("--- Running agent_core.selftest() ---")
        failures += agent_core.selftest()
    except ImportError:
        pass

    print(f"pocket_conquest selftest total failures: {failures}")
    return failures


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(1 if selftest() > 0 else 0)
