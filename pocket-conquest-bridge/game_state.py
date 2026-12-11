"""Page <-> engine game-state adapter for the /games API.

The Pocket Conquest page sends its own state shape (`statePayload()` in
index.html): a `board` of 30 tiles keyed by grid name, each
{terrain, name, owner, armies, ready}, plus `gold: {nord, ember}` and a numeric
`turn` (= ceil(ply/2)). It polls `GET /games/{id}` and adopts the reply when
`state.turn === "nord"`, copying per tile `owner`, `armies`, `immobile` and
`acquiredPly`, plus `gold`, `ply` and `winner` (`adoptState()`).

The rules authority is `pocket_conquest.py`, which speaks sides S/R on a `grid`
with explicit town/capital metadata and `moved`/`built_armies` flags. This
module is the only place the two shapes meet, and it keeps the page's own
vocabulary at the wire:

  * terrain  page "plains"/"hills"  <->  engine "plain"/"hill"
  * owner    page "nord"/"ember"    <->  engine "S"/"R"
             page "neutral"         <->  engine owner None + town militia
  * mobility page `ready` (movable armies)  <->  engine `moved`/`built_armies`
             immobile = armies - ready, so a partially spent stack stays
             partially movable instead of being flattened to "ready or not".
  * ply      page ply = 2*turn-1 on nord's turn, 2*turn on ember's.
  * capital  the engine's `capital` field is the tile's ORIGINAL side (it is
             how `winner()` detects a captured capital), so it is taken from
             the board definition, never from the current owner.

Nothing here trusts the caller: every field is type- and range-checked, unknown
tiles are rejected, and the whole board must be present. A rejected state is a
400, which the page already treats as "use the computer".
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time

import pocket_conquest as pc

MAX_GAMES = 500
GAME_TTL_SECONDS = 6 * 60 * 60

# 0392 PC-01: the two seats a game has. A seat token is the only credential a
# player holds (Stephen: link + token is the whole login), so it is minted with
# `secrets.token_hex` at the same entropy as the game id and compared in
# constant time. Tokens live in the game entry, which is written to the state
# file 0600 -- that file is the credential store, so it is never served.
SEATS = ("nord", "ember")
SEAT_TOKEN_BYTES = 16


class StoreWriteError(RuntimeError):
    """The table could not be written to its state file.

    Raised so the caller fails closed: a mutation that cannot be persisted is
    rolled back and reported, rather than answered 200 while the game exists only
    in memory (Copilot review, 0328 pass 1)."""
MAX_ID_LEN = 32
MAX_NAME_LEN = 40
MAX_ARMIES = 999
MAX_GOLD = 9999
MAX_TURN = 9999

PAGE_TERRAIN_TO_ENGINE = {
    "plains": "plain",
    "hills": "hill",
    "plain": "plain",
    "hill": "hill",
    "town": "town",
    "capital": "capital",
}
ENGINE_TERRAIN_TO_PAGE = {"plain": "plains", "hill": "hills", "town": "town", "capital": "capital"}
PAGE_OWNER_TO_ENGINE = {"nord": "S", "ember": "R"}
ENGINE_OWNER_TO_PAGE = {"S": "nord", "R": "ember"}
# The engine tile fields fog hides (0392 PC-04): terrain/name/capital stay public.
HIDDEN_TILE_KEYS = ("owner", "town", "armies", "moved", "spent", "built", "built_armies",
                    "treasure", "camp", "barbarians")
# The DEFAULT board's capitals (index.html CAPITALS). The engine needs each
# capital tile's ORIGINAL side even after it has been captured, and the page may
# now randomise the layout, so the authoritative map is the one recorded per game
# at creation (`capital_mapping_from_page` + `GameStore.create`). This constant is
# only the fallback for a game id this service adopted rather than created, whose
# map was never seen.
DEFAULT_CAPITAL_SIDE = {"B5": "S", "E1": "R"}
# Backwards-compatible name (0279 modules/tests referenced CAPITAL_SIDE).
CAPITAL_SIDE = DEFAULT_CAPITAL_SIDE
DEFAULT_TOWN_NAMES = {"D1": "Northford", "B3": "Crossroads", "E5": "Southmere"}


class StaleState(RuntimeError):
    """The stored game moved past the revision the caller quoted (PC-07)."""


class GameStateError(ValueError):
    """A payload that cannot be turned into a legal position."""


def _int(value, field, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        raise GameStateError("%s must be an integer" % field)
    if value < minimum or value > maximum:
        raise GameStateError("%s must be between %d and %d" % (field, minimum, maximum))
    return value


def _owner(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise GameStateError("%s must be a string or null" % field)
    key = value.strip().lower()
    if key == "neutral":
        return "neutral"
    if key not in PAGE_OWNER_TO_ENGINE:
        raise GameStateError("%s is not nord, ember or neutral" % field)
    return key


def _board_names(board, field="state.board"):
    """Return a page board's tile names, validating that it is a whole board.

    v1.1 pages send 49 tiles (7x7) and v1.0 share codes still send 30 (6x5); the
    shape is read from the payload, and anything ragged or unknown is refused.
    """
    if not isinstance(board, dict):
        raise GameStateError("%s must be an object" % field)
    upper = {}
    for key, value in board.items():
        if not isinstance(key, str) or key.upper() not in pc.TILE_SET:
            raise GameStateError("%s has an unknown tile %r" % (field, key[:8]))
        upper[key.upper()] = value
    if pc.board_shape(frozenset(upper)) is None:
        raise GameStateError("%s must hold all 49 tiles (7x7) or all 30 tiles (6x5)" % field)
    return upper


def _capital_map_arg(capitals):
    """Validate a per-game capital map: {tile: "S"|"R"}; None means the default."""
    if capitals is None:
        return DEFAULT_CAPITAL_SIDE
    if not isinstance(capitals, dict) or not capitals:
        raise GameStateError("capital map must be a non-empty object")
    out = {}
    for name, side in capitals.items():
        if not isinstance(name, str) or name.upper() not in pc.TILE_SET:
            raise GameStateError("capital map has an unknown tile")
        if side not in ("S", "R"):
            raise GameStateError("capital map sides must be S or R")
        out[name.upper()] = side
    return out


def _treasure(value, name):
    """Validate a page tile's `treasure`: {kind, bonus} or None (0285).

    The page decides placement (3-4 plain tiles carry a treasure, 2-3 in a v1.0
    6x5 game, each at least 2 spaces from any capital or town); this only
    bounds-checks the shape the bridge acts on.
    The engine owns the validation so the two shapes cannot drift: this wrapper
    only turns its ValueError into the 400 the adapter raises.
    """
    if value is None:
        return None
    try:
        return pc._normalise_treasure(name, value)
    except ValueError as exc:
        raise GameStateError(str(exc))


def capital_mapping_from_page(raw):
    """Freeze each capital tile's ORIGINAL side from a creation-time payload.

    At game creation a capital's owner IS its original side, so POST /games calls
    this once and the GameStore keeps the result: after a capture the owner no
    longer says which side the capital belongs to, and `winner()` needs the
    original. Later moves resolve capital tiles through the stored map instead of
    a hardcoded layout, so a randomised board works.
    """
    if not isinstance(raw, dict):
        raise GameStateError("state must be an object")
    board = _board_names(raw.get("board"))
    capitals = {}
    for name in pc.board_names(board):
        cell = board.get(name)
        if not isinstance(cell, dict):
            raise GameStateError("tile %s must be an object" % name)
        terrain_raw = cell.get("terrain")
        if not isinstance(terrain_raw, str):
            raise GameStateError("tile %s has an unknown terrain" % name)
        terrain = PAGE_TERRAIN_TO_ENGINE.get(terrain_raw)
        if terrain is None:
            raise GameStateError("tile %s has an unknown terrain" % name)
        if terrain != "capital":
            continue
        owner_page = _owner(cell.get("owner"), "tile %s owner" % name)
        side = PAGE_OWNER_TO_ENGINE.get(owner_page) if owner_page in PAGE_OWNER_TO_ENGINE else None
        if side is None:
            raise GameStateError("capital %s must be owned by nord or ember" % name)
        capitals[name] = side
    if not capitals:
        raise GameStateError("state.board has no capital tiles")
    return capitals


def engine_position_from_page(raw, side, capitals=None):
    """Convert one page state payload into a canonical engine position.

    `side` is the side that is about to act ("S" for nord, "R" for ember).
    `capitals` is the per-game {tile: original side} map recorded at creation;
    when it is None (a game id this service adopted) the default board's map is
    used, so pre-0283 games keep working.
    Raises GameStateError on anything malformed or inconsistent.
    """
    if side not in ("S", "R"):
        raise GameStateError("side must be S or R")
    if not isinstance(raw, dict):
        raise GameStateError("state must be an object")
    board = _board_names(raw.get("board"))
    if capitals is None:
        # No stored map (a game id this service adopted, or a first sighting): a
        # capital's owner at that moment IS its original side, which is exactly
        # what capital_mapping_from_page records at creation.
        capital_sides = {}
        for name, cell in board.items():
            if not isinstance(cell, dict):
                continue
            if PAGE_TERRAIN_TO_ENGINE.get(cell.get("terrain")) != "capital":
                continue
            owner_page = cell.get("owner")
            owner_page = owner_page.lower() if isinstance(owner_page, str) else None
            if owner_page not in PAGE_OWNER_TO_ENGINE:
                raise GameStateError("capital %s must be owned by nord or ember" % name)
            capital_sides[name.upper()] = PAGE_OWNER_TO_ENGINE[owner_page]
        if not capital_sides:
            raise GameStateError("state.board has no capital tiles")
        fixed = {frozenset(layout["capitals"]) for layout in pc.BOARDS.values()}
        if frozenset(capital_sides) not in fixed:
            # 0283's rule: a randomised board must carry its creation-time map,
            # because after a capture the owner no longer says which side the
            # capital belongs to, and the win condition depends on it.
            raise GameStateError(
                "a randomised board needs its capital map (POST /games records it)"
            )
    else:
        capital_sides = _capital_map_arg(capitals)

    raw_gold = raw.get("gold")
    if not isinstance(raw_gold, dict):
        raise GameStateError("state.gold must be an object")
    gold = {
        "S": _int(raw_gold.get("nord"), "gold.nord", 0, MAX_GOLD),
        "R": _int(raw_gold.get("ember"), "gold.ember", 0, MAX_GOLD),
    }

    turn = _int(raw.get("turn"), "turn", 1, MAX_TURN)

    grid = {}
    for name in pc.board_names(board):
        cell = board.get(name)
        if not isinstance(cell, dict):
            raise GameStateError("tile %s must be an object" % name)
        terrain_raw = cell.get("terrain")
        if not isinstance(terrain_raw, str):
            raise GameStateError("tile %s has an unknown terrain" % name)
        terrain = PAGE_TERRAIN_TO_ENGINE.get(terrain_raw)
        if terrain is None:
            raise GameStateError("tile %s has an unknown terrain" % name)

        owner_page = _owner(cell.get("owner"), "tile %s owner" % name)
        owner = PAGE_OWNER_TO_ENGINE.get(owner_page) if owner_page in PAGE_OWNER_TO_ENGINE else None
        armies = _int(cell.get("armies", 0), "tile %s armies" % name, 0, MAX_ARMIES)

        town = None
        capital = None
        if terrain == "town":
            town_name = cell.get("name") or DEFAULT_TOWN_NAMES.get(name) or name
            if not isinstance(town_name, str) or not town_name.strip():
                raise GameStateError("tile %s town name is invalid" % name)
            town_name = town_name.strip()[:MAX_NAME_LEN]
            militia = 0
            if owner is None or owner == "neutral":
                # The page puts neutral militia in `armies` with owner
                # "neutral"; the engine keeps them in town.militia and requires
                # a neutral town to carry no owner and no standing army.
                militia = armies
                armies = 0
                owner = None
            else:
                # PC-02: a player-held town keeps a militia garrison too, and the
                # engine grows it every third turn (rules.md). The page tracks it
                # in `militia`; dropping the field left the posted board at 0
                # against the replay's grown value and refused a legitimate turn.
                militia = _int(cell.get("militia", 0), "tile %s militia" % name, 0, MAX_ARMIES)
            town = {"name": town_name, "militia": militia}
        elif terrain == "capital":
            capital = capital_sides.get(name)
            if capital is None:
                raise GameStateError("capital %s is not in this game's capital map" % name)
            if owner is None:
                raise GameStateError("capital %s cannot be ownerless" % name)
        elif owner is None and armies > 0:
            raise GameStateError("tile %s has armies without an owner" % name)

        ready = cell.get("ready", armies)
        ready = _int(ready, "tile %s ready" % name, 0, armies) if armies else 0
        # 0312: spent is a count of armies, per tile. A page that sends it (and
        # `immobile`, the armies raised this turn) maps exactly; an older page
        # that sends only `ready` keeps the old inference: ready 0 means the
        # stack had moved, otherwise the immobile armies were the built ones.
        if cell.get("spent") is None and cell.get("immobile") is None:
            immobile = armies - ready
            moved = bool(armies > 0 and ready == 0)
            spent = armies if moved else 0
            built_armies = 0 if moved else immobile
        else:
            immobile = _int(cell.get("immobile", 0), "tile %s immobile" % name, 0, armies) if armies else 0
            spent = _int(cell.get("spent", 0), "tile %s spent" % name, 0, armies) if armies else 0
            if immobile + spent > armies:
                raise GameStateError(
                    "tile %s has immobile %d + spent %d > armies %d" % (name, immobile, spent, armies)
                )
            built_armies = immobile
            moved = spent > 0

        grid[name] = {
            "terrain": terrain,
            "owner": owner,
            "town": town,
            "capital": capital,
            "armies": armies,
            "moved": moved,
            "spent": spent,
            "built": built_armies > 0,
            "built_armies": built_armies,
            "treasure": _treasure(cell.get("treasure"), name),
            "camp": bool(cell.get("camp", False)),
            "barbarians": _int(cell.get("barbarians", 0), "tile %s barbarians" % name, 0, MAX_ARMIES),
        }

    payload = {
        "side": side,
        "gold": gold,
        "turn": turn,
        "grid": grid,
        "captured_this_turn": [],
    }
    # 0309: the page has sent `techs` since the v1.1 tech tree landed; without
    # carrying them in, the bridge reconstructed a position with no research and
    # re-offered a tech Juno already owned, so its legal list (and the prompt)
    # were wrong from the second tech purchase onward.
    raw_techs = raw.get("techs")
    if isinstance(raw_techs, dict):
        carried = {}
        for page_side, engine_side in PAGE_OWNER_TO_ENGINE.items():
            names = raw_techs.get(page_side, [])
            if not isinstance(names, list):
                raise GameStateError("techs.%s must be a list of tech names" % page_side)
            carried[engine_side] = [str(n) for n in names if isinstance(n, str)]
        payload["techs"] = carried
    raw_fog = raw.get("fog")
    if isinstance(raw_fog, dict):
        # The page's own vocabulary at the wire: nord/ember -> S/R.
        fog = {}
        for page_side, engine_side in PAGE_OWNER_TO_ENGINE.items():
            names = raw_fog.get(page_side, [])
            if not isinstance(names, list):
                raise GameStateError("fog.%s must be a list of tile ids" % page_side)
            fog[engine_side] = [str(n).upper() for n in names if isinstance(n, str)]
        payload["fog"] = fog
    try:
        return pc.normalise_position(payload)
    except ValueError as exc:
        raise GameStateError(str(exc))


def merge_unseen_tiles(posting_seat, stored, posted, unknown=()):
    """Restore the contents of tiles `posting_seat` cannot see from `stored`.

    0392 review fix (PC-04 follow-on). The friend protocol is still
    client-authoritative for the board (PC-02 is the server-authority work), so
    a seat echoes the board it holds back on its move. A seat's reply is now its
    own fogged view, which zeroes tiles it has not revealed -- so without this
    merge the first fogged round trip would erase the opponent's hidden armies
    from the stored game. Only tiles the seat has revealed may change; every
    other tile keeps the stored value. With no fog on the game the posted board
    is returned untouched, which is the pre-0392 behaviour.

    `posted` is mutated and returned.
    """
    fog = posted.get("fog") if isinstance(posted.get("fog"), dict) else None
    if not fog:
        fog = stored.get("fog") if isinstance(stored.get("fog"), dict) else None
    if not fog:
        return posted
    engine_side = PAGE_OWNER_TO_ENGINE.get(posting_seat)
    if engine_side is None:
        return posted
    revealed = set(fog.get(engine_side, []))
    stored_grid = stored.get("grid") or {}
    for name, tile in (posted.get("grid") or {}).items():
        if not isinstance(tile, dict):
            continue
        # PC-02: a tile the page marks `unknown` was blanked when the online
        # board was built and never adopted (the page reveals a tile locally a
        # poll before it holds its contents). It is not a claim about the board,
        # so the stored value stands even if the fog says the tile is revealed.
        if name in revealed and name not in unknown:
            continue
        keep = stored_grid.get(name)
        if not isinstance(keep, dict):
            continue
        for key in HIDDEN_TILE_KEYS:
            if key in keep:
                tile[key] = keep[key]
    return posted


def tile_signature(tile):
    """The board-relevant contents of one tile, for the PC-02 replay check.

    Deliberately excludes fog bookkeeping, `moved`/`spent`/`built` flags and
    `acquiredPly`: those are per-turn markers that the posted page board does
    not round-trip, and none of them can change a combat result.
    """
    town = tile.get("town")
    return (
        tile.get("terrain"),
        tile.get("owner"),
        int(tile.get("armies") or 0),
        int(tile.get("barbarians") or 0),
        int(tile.get("militia") or 0) if not isinstance(town, dict) else int(town.get("militia") or 0),
        bool(tile.get("camp")),
    )


def unknown_tiles(raw_state):
    """Names of page-board tiles the posting page marks `unknown`.

    Such a tile was blanked when the page built its online board and never
    adopted (the page reveals a tile locally a poll before it holds the
    contents). It carries no claim, so the replay's value stands and it is
    excluded from the comparison.

    Read from the *page* payload, not the converted position: the engine's
    shape has no `unknown` field, and `pc.normalise_position` rebuilds every
    tile from its own key list, so the marker cannot survive conversion.
    """
    board = (raw_state or {}).get("board") if isinstance(raw_state, dict) else None
    if not isinstance(board, dict):
        return set()
    return {
        str(name).upper()
        for name, tile in board.items()
        if isinstance(tile, dict) and tile.get("unknown")
    }


def settle_unknown_tiles(merged, replay, names):
    """Give every `unknown` tile the replay's contents instead of the blank.

    `merged` is mutated. A page cannot widen what it may write by blanking a
    tile: the blank is discarded, not accepted, and the engine's value is kept.
    """
    grid = merged.setdefault("grid", {})
    replay_grid = replay.get("grid") or {}
    for name in names:
        truth = replay_grid.get(name)
        if isinstance(truth, dict):
            grid[name] = copy.deepcopy(truth)
    return merged


def board_diff(posted, replayed, limit=6, ignore=None):
    """Return a short list of "tile: posted != replayed" strings, empty if equal.

    `ignore` names tiles that carry no claim (see ``unknown_tiles``).
    """
    posted_grid = posted.get("grid") or {}
    ignore = set(ignore or ())
    replay_grid = replayed.get("grid") or {}
    out = []
    for name in sorted(set(posted_grid) | set(replay_grid)):
        if name in ignore:
            continue
        a = tile_signature(posted_grid.get(name) or {})
        b = tile_signature(replay_grid.get(name) or {})
        if a != b:
            out.append("%s: posted %r != replayed %r" % (name, a, b))
            if len(out) >= limit:
                break
    return out


def page_state_from_engine(position, seat=None):
    """Convert an engine position into the shape the page's `adoptState()` reads.

    0392 PC-04: with `seat` set ("nord"/"ember") the reply is that seat's own
    view — a tile the seat has not revealed loses the contents the fog rule
    hides (owner, armies, town name, treasure, camp, barbarians) and carries
    `hidden: true`. Without a seat the full board is returned, which is what
    the local (non-networked) page and the existing proofs use.
    """
    side = position["side"]
    ply = 2 * position["turn"] - (1 if side == "S" else 0)
    win = pc.winner(position)
    fog = position.get("fog") if isinstance(position.get("fog"), dict) else None
    revealed = None
    if seat is not None and fog is not None:
        engine_side = PAGE_OWNER_TO_ENGINE.get(seat)
        if engine_side is not None:
            revealed = set(fog.get(engine_side, []))
    tiles = {}
    for name in pc.board_names(position["grid"]):
        tile = position["grid"][name]
        terrain = tile["terrain"]
        owner = tile["owner"]
        armies = tile["armies"]
        immobile = 0
        spent = 0
        if terrain == "town" and owner is None and tile["town"] and tile["town"]["militia"] > 0:
            owner_page = "neutral"
            armies = tile["town"]["militia"]
        else:
            owner_page = ENGINE_OWNER_TO_PAGE.get(owner)
            # 0312: the two reasons an army cannot move travel separately --
            # `immobile` (built this turn) and `spent` (moved or fought).
            immobile = max(0, min(tile.get("built_armies", 0), armies))
            spent = max(0, min(tile.get("spent", 0), armies - immobile))
        tiles[name] = {
            "id": name,
            "terrain": ENGINE_TERRAIN_TO_PAGE.get(terrain, terrain),
            "name": (tile["town"]["name"] if tile["town"] else "") or "",
            "owner": owner_page,
            "armies": armies,
            # PC-02: a town's militia is board state the replay compares, so the
            # seat's view must carry it. Without it the page kept the militia of
            # its own local layout for that tile name, and a board built on a
            # different (randomised) layout posted the wrong garrison.
            "militia": int(tile["town"]["militia"]) if tile["town"] else 0,
            "immobile": immobile,
            "spent": spent,
            "acquiredPly": ply if name in position.get("captured_this_turn", []) else 0,
            "treasure": dict(tile["treasure"]) if tile.get("treasure") else None,
            "camp": bool(tile.get("camp", False)),
            "barbarians": int(tile.get("barbarians", 0) or 0),
        }
        if revealed is not None and name not in revealed:
            # PC-04: a hidden tile keeps its identity and terrain (the board
            # grid is public) and nothing else. The page renders "?" for it
            # from the fog list, so dropping the contents changes no rendering
            # rule — it only stops a caller reading the board off the API.
            tiles[name].update({
                "name": "",
                "owner": None,
                "armies": 0,
                "militia": 0,
                "immobile": 0,
                "spent": 0,
                "acquiredPly": 0,
                "treasure": None,
                "camp": False,
                "barbarians": 0,
                "hidden": True,
            })
    state = {
        "game": "pocket-conquest",
        "turn": ENGINE_OWNER_TO_PAGE.get(side),
        "ply": ply,
        "gold": {"nord": position["gold"]["S"], "ember": position["gold"]["R"]},
        "techs": {
            page_side: list(position.get("techs", {}).get(engine_side, []))
            for page_side, engine_side in PAGE_OWNER_TO_ENGINE.items()
        },
        "winner": ENGINE_OWNER_TO_PAGE.get(win) if win else None,
        "tiles": tiles,
    }
    fog = position.get("fog")
    if isinstance(fog, dict):
        if seat is not None:
            # PC-04: a seat is told its own reveal set only. Sending both would
            # hand it the opponent's map, which is the very thing fog hides.
            engine_side = PAGE_OWNER_TO_ENGINE.get(seat)
            state["fog"] = {seat: list(fog.get(engine_side, []))}
        else:
            state["fog"] = {
                page_side: list(fog.get(engine_side, []))
                for page_side, engine_side in PAGE_OWNER_TO_ENGINE.items()
            }
    return state


class GameStore:
    """Bounded game table, optionally persisted so a restart keeps live games.

    `state_path` is a per-instance JSON file (no secrets: game states and the
    per-game capital maps only). With no path the store is purely in memory, as
    it was before 0328. Every mutation is written atomically (temp file in the
    same directory, fsync, os.replace) and the file is 0600.
    """

    STATE_VERSION = 1

    def __init__(self, max_games=MAX_GAMES, ttl=GAME_TTL_SECONDS, state_path=None):
        self.max_games = max_games
        self.ttl = ttl
        self.lock = threading.Lock()
        self.games = {}
        self.state_path = state_path or None
        self._load()

    # -- persistence -----------------------------------------------------
    def _log(self, message):
        sys.stderr.write("gamestore: %s\n" % message)
        sys.stderr.flush()

    def _sweep_temp(self):
        """Remove temp files a killed writer left behind (atomic writes only ever
        leave debris, never a torn table, because the live file is replaced last)."""
        if not self.state_path:
            return
        directory = os.path.dirname(self.state_path) or "."
        prefix = os.path.basename(self.state_path) + ".tmp-"
        try:
            names = os.listdir(directory)
        except OSError:
            return
        for name in names:
            if not name.startswith(prefix):
                continue
            try:
                os.unlink(os.path.join(directory, name))
            except OSError:
                pass

    def _load(self):
        """Load the saved table. Missing -> empty; corrupt -> aside, then empty."""
        if not self.state_path:
            return
        self._sweep_temp()
        try:
            with open(self.state_path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            aside = "%s.corrupt-%d" % (self.state_path, int(time.time()))
            try:
                os.replace(self.state_path, aside)
                self._log("state file unreadable (%r); preserved as %s, starting empty"
                          % (exc, aside))
            except OSError as move_exc:
                self._log("state file unreadable (%r) and could not be moved aside (%r); "
                          "starting empty without touching it" % (exc, move_exc))
            return
        games = doc.get("games") if isinstance(doc, dict) else None
        if not isinstance(games, dict):
            aside = "%s.corrupt-%d" % (self.state_path, int(time.time()))
            try:
                os.replace(self.state_path, aside)
                self._log("state file has no games map; preserved as %s, starting empty" % aside)
            except OSError:
                pass
            return
        now = time.time()
        loaded = 0
        with self.lock:
            for gid, entry in games.items():
                if not valid_game_id(gid) or not isinstance(entry, dict):
                    continue
                position = entry.get("position")
                capitals = entry.get("capitals")
                if not isinstance(position, dict):
                    continue
                if capitals is not None and not isinstance(capitals, dict):
                    capitals = None
                meta = entry.get("meta")
                seats = entry.get("seats")
                if not isinstance(seats, dict):
                    seats = None
                else:
                    seats = {seat: tok for seat, tok in seats.items()
                             if seat in SEATS and isinstance(tok, str) and tok}
                    seats = seats or None
                self.games[gid] = {
                    "position": position,
                    "capitals": dict(capitals) if capitals else None,
                    "touched": float(entry.get("touched") or now),
                    "moves": int(entry.get("moves") or 0),
                    "meta": dict(meta) if isinstance(meta, dict) else None,
                    "seats": seats,
                    "rev": int(entry.get("rev") or 0),
                }
                loaded += 1
            self._prune_locked(now)
        self._log("loaded %d game(s) from %s" % (loaded, self.state_path))

    def _save_locked(self):
        """Write the whole table atomically.

        Raises StoreWriteError when the write fails, after logging the OS error:
        the caller rolls the mutation back and fails closed, so a game is never
        reported as saved when it exists only in memory (Copilot review, 0328)."""
        if not self.state_path:
            return
        doc = {"version": self.STATE_VERSION, "saved": time.time(), "games": self.games}
        tmp = "%s.tmp-%d" % (self.state_path, os.getpid())
        try:
            directory = os.path.dirname(self.state_path)
            if directory:
                os.makedirs(directory, mode=0o700, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.state_path)
        except OSError as exc:
            self._log("could not write %s: %r" % (self.state_path, exc))
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise StoreWriteError("could not persist the game table: %r" % (exc,))

    def _prune_locked(self, now):
        stale = [gid for gid, entry in self.games.items() if now - entry["touched"] > self.ttl]
        for gid in stale:
            self.games.pop(gid, None)
        while len(self.games) >= self.max_games:
            oldest = min(self.games.items(), key=lambda item: item[1]["touched"])[0]
            self.games.pop(oldest, None)

    # ---- 0340: friend sessions -------------------------------------------
    # A friend game is the same stored position as a Juno game plus a small meta
    # block: which side is to move and one hashed token per side.  Tokens are
    # only ever stored as SHA-256 digests, so neither the state file nor a log
    # can be turned back into a playable link.
    def create_friend(self, position, capitals=None):
        """Mint a friend session; returns (game id, creator token, invite token).

        0340 review (Copilot LOCKED, finding 1): the creator must not receive the
        opponent's play token -- otherwise the link it sends is the opponent's own
        credential and the creator could move for them. So create mints only the
        creator's token plus a single-use INVITE token; the opponent's token is
        issued at join and returned once, to the joiner.
        """
        creator_token = secrets.token_urlsafe(24)
        invite_token = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            before = dict(self.games)
            self._prune_locked(now)
            gid = secrets.token_hex(8)
            while gid in self.games:
                gid = secrets.token_hex(8)
            self.games[gid] = {
                "position": position,
                "capitals": dict(capitals) if capitals else None,
                "touched": now,
                "moves": 0,
                "meta": {
                    "kind": "friend",
                    "ply": 1,
                    "side_to_move": FRIEND_SIDES[0],
                    "tokens": {FRIEND_SIDES[0]: _hash_token(creator_token)},
                    "invite": _hash_token(invite_token),
                },
            }
            try:
                self._save_locked()
            except StoreWriteError:
                self.games = before
                raise
            return gid, creator_token, invite_token

    def friend_state(self, gid):
        """(position, meta) for a friend game, or (None, None).

        0340 review (Copilot LOCKED, item 6): a READ does not touch the entry.
        Updating `touched` here mutated the in-memory record before any
        authorization and without persisting it, so a rejected request still
        changed live state. Only friend_move (a persisted write) refreshes it.
        """
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return None, None
            meta = entry.get("meta")
            if not isinstance(meta, dict) or meta.get("kind") != "friend":
                return None, None
            return entry["position"], dict(meta)

    def friend_join(self, gid, invite):
        """Exchange a single-use invite for the opponent's play token.

        Returns (side, token, meta). The invite is cleared in the same persisted
        write, so a second exchange is refused: the link can be sent on, but only
        the first joiner gets a token. A failed write rolls the entry back.
        """
        now = time.time()
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                # 0392 review fix: an unknown id answers exactly what a bad
                # invite answers, so the join reply is not a session-id oracle.
                raise FriendError(403, "that invite does not belong to this game")
            meta = entry.get("meta")
            if not isinstance(meta, dict) or meta.get("kind") != "friend":
                raise FriendError(403, "that invite does not belong to this game")
            stored = meta.get("invite")
            if not stored:
                raise FriendError(409, "this game has already been joined")
            if not isinstance(invite, str) or not invite or not hmac.compare_digest(str(stored), _hash_token(invite)):
                raise FriendError(403, "that invite does not belong to this game")
            # 0392: the joiner takes the seat NOBODY holds yet. Deriving it from
            # side_to_move gave the joiner the creator's own seat whenever the
            # creator had already taken a turn before the link was opened (the
            # documented order), overwriting the creator's token hash and then
            # failing the first exchange for the joiner's side.
            side = FRIEND_SIDES[1] if FRIEND_SIDES[0] in (meta.get("tokens") or {}) else FRIEND_SIDES[0]
            if side in (meta.get("tokens") or {}):
                raise FriendError(409, "both seats are already taken")
            token = secrets.token_urlsafe(24)
            before = dict(self.games)
            new_meta = dict(meta)
            tokens = dict(meta.get("tokens") or {})
            tokens[side] = _hash_token(token)
            new_meta["tokens"] = tokens
            new_meta.pop("invite", None)
            self.games[gid] = {
                "position": entry["position"],
                "capitals": entry.get("capitals"),
                "touched": now,
                "moves": entry.get("moves", 0),
                "meta": new_meta,
            }
            try:
                self._save_locked()
            except StoreWriteError:
                self.games = before
                raise
            return side, token, dict(new_meta)

    def friend_move(self, gid, token, ply, position):
        """Advance a friend game by one ply, or raise FriendError.

        Everything happens under one lock and one persisted write: the side the
        token belongs to must be the side to move, the ply must advance by
        exactly one, and a failed write rolls the entry back so a caller is
        never told a turn was stored when only memory holds it.
        """
        now = time.time()
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                # 0392 review fix: same reply as a wrong token (no id oracle).
                raise FriendError(403, "that token does not belong to this game")
            meta = entry.get("meta")
            if not isinstance(meta, dict) or meta.get("kind") != "friend":
                raise FriendError(403, "that token does not belong to this game")
            tokens = meta.get("tokens") or {}
            side = friend_side_for_token(meta, token)
            if side is None:
                raise FriendError(403, "that token does not belong to this game")
            if side != meta.get("side_to_move"):
                raise FriendError(409, "it is not that side's turn")
            if ply != meta.get("ply", 0) + 1:
                raise FriendError(409, "expected ply %d" % (int(meta.get("ply", 0)) + 1))
            before = dict(self.games)
            # 0392: a move advances the turn, it does not close the session. The
            # meta is carried forward and only ply/side_to_move change, so the
            # single-use invite survives until someone actually joins: the page
            # tells the creator to "send the link, play your turn, then end turn",
            # and rebuilding meta from four keys dropped the invite on that first
            # move, making every link sent in the documented order answer 409.
            new_meta = dict(meta)
            new_meta["ply"] = ply
            new_meta["side_to_move"] = FRIEND_SIDES[1] if side == FRIEND_SIDES[0] else FRIEND_SIDES[0]
            self.games[gid] = {
                "position": position,
                "capitals": entry.get("capitals"),
                "touched": now,
                "moves": int(entry.get("moves") or 0) + 1,
                "meta": new_meta,
            }
            try:
                self._save_locked()
            except StoreWriteError:
                self.games = before
                raise
            return self.games[gid]["meta"]["side_to_move"]

    # ---- 0392 PC-01: seat tokens for the Juno-mode game ------------------
    @staticmethod
    def mint_seats():
        """A fresh token per seat. Never derived from the game id."""
        return {seat: secrets.token_hex(SEAT_TOKEN_BYTES) for seat in SEATS}

    def create(self, position, capitals=None, seats=None):
        now = time.time()
        with self.lock:
            before = dict(self.games)
            self._prune_locked(now)
            gid = secrets.token_hex(8)
            while gid in self.games:
                gid = secrets.token_hex(8)
            self.games[gid] = {
                "position": position,
                "capitals": dict(capitals) if capitals else None,
                "touched": now,
                "moves": 0,
                # PC-01: the credential. PC-07: `rev` is the CAS counter a
                # caller must echo back on a move (see put()).
                "seats": dict(seats) if seats else self.mint_seats(),
                "rev": 0,
            }
            try:
                self._save_locked()
            except StoreWriteError:
                self.games = before
                raise
            return gid

    def adopt(self, gid, position):
        """Store a state under an id we did not mint.

        The page resends its whole state on every move, so a game is fully
        recoverable after a service restart; the id is re-adopted rather than
        losing the game to a 404. The table stays bounded by _prune_locked.
        """
        now = time.time()
        if not valid_game_id(gid):
            return False
        with self.lock:
            before = dict(self.games)
            self._prune_locked(now)
            if gid in self.games:
                return False
            # PC-03 (0392): an adopted id predates the credential model and has
            # no seat tokens, so it can never be moved -- verify_seat() returns
            # None for it. The server refuses to adopt new ids at all; this path
            # only rehydrates a game the page carried across a restart.
            self.games[gid] = {"position": position, "capitals": None, "touched": now,
                               "moves": 0, "seats": None, "rev": 0}
            try:
                self._save_locked()
            except StoreWriteError:
                self.games = before
                raise
            return True

    def get_capitals(self, gid):
        """The per-game {tile: original side} map, or None when it was never seen.

        None is not an error: the id was adopted from the page rather than minted
        here, so `engine_position_from_page` falls back to the default board.
        """
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return None
            capitals = entry.get("capitals")
            return dict(capitals) if capitals else None

    def get(self, gid):
        now = time.time()
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return None
            entry["touched"] = now
            return entry["position"]

    def put(self, gid, position, expected_rev=None):
        """Store a new position; `expected_rev` makes it a compare-and-swap.

        PC-07 (0392): two clients that both poll the same ply and both submit a
        turn would otherwise last-writer-wins. A caller that quotes the rev it
        read gets StaleState instead of silently overwriting the other move.
        """
        now = time.time()
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return False
            current_rev = int(entry.get("rev") or 0)
            if expected_rev is not None and int(expected_rev) != current_rev:
                raise StaleState("game %s moved on (rev %d, caller had %d)"
                                 % (gid, current_rev, int(expected_rev)))
            before = self.games.get(gid)
            self.games[gid] = {
                "position": position,
                "capitals": entry.get("capitals"),
                "touched": now,
                "moves": int(entry.get("moves") or 0) + 1,
                "seats": entry.get("seats"),
                "rev": current_rev + 1,
            }
            try:
                self._save_locked()
            except StoreWriteError:
                if before is None:
                    self.games.pop(gid, None)
                else:
                    self.games[gid] = before
                raise
            return True

    def seats(self, gid):
        """A copy of the seat tokens, or None when the game has none.

        Only the creator should ever see this; the reply to a create/join is the
        one place a token crosses the wire.
        """
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return None
            tokens = entry.get("seats")
            return dict(tokens) if tokens else None

    def verify_seat(self, gid, token):
        """The seat this token belongs to, or None. Constant-time per seat.

        A missing token, a missing game, a game without tokens (adopted pre-0392
        ids) and a wrong token are all indistinguishable to the caller: None.
        """
        if not isinstance(token, str) or not token:
            return None
        with self.lock:
            entry = self.games.get(gid)
            if entry is None:
                return None
            tokens = entry.get("seats")
            if not isinstance(tokens, dict):
                return None
            for seat in SEATS:
                stored = tokens.get(seat)
                if isinstance(stored, str) and hmac.compare_digest(stored, token):
                    return seat
        return None

    def rev(self, gid):
        with self.lock:
            entry = self.games.get(gid)
            return None if entry is None else int(entry.get("rev") or 0)

    def count(self):
        with self.lock:
            return len(self.games)


FRIEND_SIDES = ("nord", "ember")


class FriendError(Exception):
    """A friend-session rule was broken; the caller maps .status to a 4xx."""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def friend_side_for_token(meta, token):
    """Which side a token belongs to, or None.  Comparison is constant-time."""
    if not isinstance(token, str) or not token:
        return None
    digest = _hash_token(token)
    for name, stored in (meta.get("tokens") or {}).items():
        if stored and hmac.compare_digest(str(stored), digest):
            return name
    return None


def valid_game_id(gid):
    """Accept exactly the shape `create()` mints: 16 lowercase hex characters.

    Anything else is refused, so a caller-supplied id lives in the same 64-bit
    space as a minted one and cannot be used to pre-occupy a short or guessable
    name.
    """
    if not isinstance(gid, str) or len(gid) != 16:
        return False
    return all(ch in "0123456789abcdef" for ch in gid)


def selftest():
    """Round-trip and turn-flow checks; returns the number of failures."""
    failures = []

    def check(name, fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - selftest reports everything
            failures.append("%s: %r" % (name, exc))

    def page_payload(ply, turn_owner):
        pos = pc.initial_position("v1.0")
        if turn_owner == "ember":
            pos["side"] = "R"
            pos["turn"] = 1
        page = page_state_from_engine(pos)
        assert page["ply"] == (2 if turn_owner == "ember" else 1), page["ply"]
        # The page's own payload has no immobile/acquiredPly; feed it its shape.
        board = {
            name: {
                "terrain": page["tiles"][name]["terrain"],
                "name": page["tiles"][name]["name"],
                "owner": page["tiles"][name]["owner"],
                "armies": page["tiles"][name]["armies"],
                "ready": page["tiles"][name]["armies"] - page["tiles"][name]["immobile"],
            }
            for name in pc.board_names(page["tiles"])
        }
        return {
            "game": "pocket-conquest",
            "you": turn_owner,
            "turn": (page["ply"] + 1) // 2,
            "gold": page["gold"],
            "board": board,
        }

    def test_roundtrip_initial():
        payload = page_payload(1, "nord")
        pos = engine_position_from_page(payload, "S")
        assert pos["gold"]["S"] == 10 and pos["gold"]["R"] == 10
        assert pos["grid"]["B5"]["owner"] == "S" and pos["grid"]["B5"]["armies"] == 3
        assert pos["grid"]["E1"]["capital"] == "R"
        for name, militia in (("D1", 1), ("B3", 2), ("E5", 1)):
            assert pos["grid"][name]["owner"] is None
            assert pos["grid"][name]["town"]["militia"] == militia
        back = page_state_from_engine(pos)
        assert back["turn"] == "nord" and back["ply"] == 1
        assert back["tiles"]["D1"]["owner"] == "neutral" and back["tiles"]["D1"]["armies"] == 1

    def test_partial_stack_stays_partly_movable():
        payload = page_payload(3, "nord")
        payload["board"]["B5"] = {"terrain": "capital", "name": "Nordhold",
                                  "owner": "nord", "armies": 5, "ready": 2}
        pos = engine_position_from_page(payload, "S")
        assert pc._movable_armies(pos["grid"]["B5"]) == 2, pos["grid"]["B5"]
        assert not pos["grid"]["B5"]["moved"]
        back = page_state_from_engine(pos)
        assert back["tiles"]["B5"]["immobile"] == 3, back["tiles"]["B5"]

    def test_juno_turn_returns_the_page():
        payload = page_payload(2, "ember")
        pos = engine_position_from_page(payload, "R")
        legal = pc.legal_moves(pos)
        assert legal, "ember must have legal moves"
        move = legal[0]
        pos = pc.apply_move(pos, move)
        pos = pc.apply_move(pos, "END")
        back = page_state_from_engine(pos)
        assert back["turn"] == "nord", back["turn"]
        assert back["ply"] == 3, back["ply"]

    def test_rejects_bad_board():
        payload = page_payload(1, "nord")
        payload["board"].pop("A1")
        try:
            engine_position_from_page(payload, "S")
        except GameStateError:
            return
        raise AssertionError("a 29-tile board was accepted")

    def test_rejects_bad_owner():
        payload = page_payload(1, "nord")
        payload["board"]["A1"]["owner"] = "pirates"
        payload["board"]["A1"]["armies"] = 1
        try:
            engine_position_from_page(payload, "S")
        except GameStateError:
            return
        raise AssertionError("an unknown owner was accepted")

    def test_store_bounded():
        store = GameStore(max_games=3)
        ids = [store.create(pc.initial_position("v1.0")) for _ in range(5)]
        assert store.count() == 3, store.count()
        assert store.get(ids[-1]) is not None

    # --- 0283: a board that is not the default B5/E1 one -------------------

    def randomised_payload():
        """A page payload with capitals and towns that are NOT the default.""" 
        legacy = [f"{c}{r}" for r in pc.BOARDS["v1.0"]["rows"]
                  for c in pc.BOARDS["v1.0"]["cols"]]
        board = {name: {"terrain": "plains", "name": "", "owner": "neutral",
                        "armies": 0, "ready": 0} for name in legacy}
        board["A1"] = {"terrain": "capital", "name": "Ashhold",
                       "owner": "nord", "armies": 3, "ready": 3}
        board["F5"] = {"terrain": "capital", "name": "Emberkeep",
                       "owner": "ember", "armies": 3, "ready": 3}
        board["C3"] = {"terrain": "town", "name": "Mossford",
                       "owner": "neutral", "armies": 2, "ready": 2}
        board["D2"] = {"terrain": "hills", "name": "", "owner": "neutral",
                       "armies": 0, "ready": 0}
        board["E4"] = {"terrain": "town", "name": "Pinewatch",
                       "owner": "neutral", "armies": 1, "ready": 1}
        return {"game": "pocket-conquest", "you": "nord", "turn": 1,
                "gold": {"nord": 10, "ember": 10}, "board": board}

    def test_randomised_board_needs_its_map():
        # The hardcoded layout is gone: without the per-game map a capital
        # outside B5/E1 is refused instead of silently mislabelled.
        payload = randomised_payload()
        try:
            engine_position_from_page(payload, "S")
        except GameStateError:
            return
        raise AssertionError("a randomised board was accepted without a capital map")

    def test_randomised_board_roundtrip():
        payload = randomised_payload()
        capitals = capital_mapping_from_page(payload)
        assert capitals == {"A1": "S", "F5": "R"}, capitals
        pos = engine_position_from_page(payload, "S", capitals)
        assert pos["grid"]["A1"]["capital"] == "S" and pos["grid"]["A1"]["owner"] == "S"
        assert pos["grid"]["F5"]["capital"] == "R" and pos["grid"]["F5"]["owner"] == "R"
        # Towns are derived from each tile's terrain + name, not from a table.
        assert pos["grid"]["C3"]["town"] == {"name": "Mossford", "militia": 2}
        assert pos["grid"]["E4"]["town"] == {"name": "Pinewatch", "militia": 1}
        back = page_state_from_engine(pos)
        assert len(back["tiles"]) == 30
        assert back["tiles"]["C3"]["owner"] == "neutral" and back["tiles"]["C3"]["armies"] == 2
        assert back["tiles"]["A1"]["terrain"] == "capital"
        assert back["winner"] is None
        assert pc.legal_moves(pos), "nord must have legal moves on a randomised board"

    def test_captured_randomised_capital_reports_winner():
        payload = randomised_payload()
        capitals = capital_mapping_from_page(payload)
        # Nord has taken ember's capital: the owner changed, the ORIGINAL side
        # (what winner() compares against) must not.
        payload["board"]["F5"].update({"owner": "nord", "armies": 5, "ready": 5})
        pos = engine_position_from_page(payload, "S", capitals)
        assert pos["grid"]["F5"]["capital"] == "R", pos["grid"]["F5"]
        assert pos["grid"]["F5"]["owner"] == "S"
        assert pc.winner(pos) == "S", pc.winner(pos)
        assert page_state_from_engine(pos)["winner"] == "nord"

    def test_store_remembers_capitals():
        payload = randomised_payload()
        capitals = capital_mapping_from_page(payload)
        pos = engine_position_from_page(payload, "S", capitals)
        store = GameStore()
        gid = store.create(pos, capitals)
        assert store.get_capitals(gid) == capitals
        # An adopted id was never seen at creation, so it has no map and the
        # default board is the fallback.
        store.adopt("0123456789abcdef", pos)
        assert store.get_capitals("0123456789abcdef") is None

    def test_capital_map_argument_is_validated():
        for bad in ({}, {"ZZ": "S"}, {"A1": "blue"}, ["A1"]):
            try:
                _capital_map_arg(bad)
            except GameStateError:
                continue
            raise AssertionError("capital map %r was accepted" % (bad,))

    # --- 0285: treasures carried through the page adapter -------------------

    def test_treasure_roundtrip():
        payload = page_payload(1, "nord")
        payload["board"]["C4"]["treasure"] = {"kind": "gold", "bonus": None}
        payload["board"]["D3"]["treasure"] = {"kind": "relic", "bonus": "attack"}
        pos = engine_position_from_page(payload, "S")
        assert pos["grid"]["C4"]["treasure"] == {"kind": "gold", "bonus": None}
        assert pos["grid"]["D3"]["treasure"] == {"kind": "relic", "bonus": "attack"}
        back = page_state_from_engine(pos)
        assert back["tiles"]["C4"]["treasure"] == {"kind": "gold", "bonus": None}
        assert back["tiles"]["D3"]["treasure"] == {"kind": "relic", "bonus": "attack"}
        assert back["tiles"]["A1"]["treasure"] is None

    def test_treasure_claim_through_the_adapter():
        payload = page_payload(1, "nord")
        payload["board"]["B4"]["treasure"] = {"kind": "armies", "bonus": None}
        pos = engine_position_from_page(payload, "S")
        pos = pc.apply_move(pos, "M B5 B4 2")
        back = page_state_from_engine(pos)
        assert back["tiles"]["B4"]["owner"] == "nord"
        assert back["tiles"]["B4"]["armies"] == 5, back["tiles"]["B4"]
        assert back["tiles"]["B4"]["treasure"] is None

    def test_bad_treasure_is_rejected():
        for bad in (
            {"kind": "gems"},
            {"kind": "relic"},
            {"kind": "gold", "bonus": "attack"},
            {"kind": "relic", "bonus": "speed"},
            "gold",
            5,
        ):
            payload = page_payload(1, "nord")
            payload["board"]["C4"]["treasure"] = bad
            try:
                engine_position_from_page(payload, "S")
            except GameStateError:
                continue
            raise AssertionError("treasure %r was accepted" % (bad,))

    # -- 0392 PC-01 / PC-07: seat credentials and compare-and-swap ----------
    def _store():
        return GameStore(max_games=10, ttl=60)

    def test_seat_tokens_are_minted_and_verified():
        store = _store()
        gid = store.create(pc.initial_position("v1.0"))
        seats = store.seats(gid)
        assert seats is not None
        assert set(seats) == set(SEATS), seats
        assert all(len(t) == 2 * SEAT_TOKEN_BYTES for t in seats.values()), seats
        assert len(set(seats.values())) == 2, "seats must not share a token"
        assert store.verify_seat(gid, seats["nord"]) == "nord"
        assert store.verify_seat(gid, seats["ember"]) == "ember"
        assert store.verify_seat(gid, "0" * 2 * SEAT_TOKEN_BYTES) is None
        assert store.verify_seat(gid, "") is None
        assert store.verify_seat(gid, None) is None
        assert store.verify_seat("0" * 16, seats["nord"]) is None

    def test_seat_tokens_are_not_derived_from_the_game_id():
        store = _store()
        gid = store.create(pc.initial_position("v1.0"))
        seats = store.seats(gid)
        assert seats is not None
        for token in seats.values():
            assert token not in gid and gid not in token, (gid, token)

    def test_adopted_game_has_no_credential():
        store = _store()
        gid = "a" * 16
        assert store.adopt(gid, pc.initial_position("v1.0")) is True
        assert store.seats(gid) is None
        assert store.verify_seat(gid, "anything") is None

    def test_seat_tokens_survive_a_persisted_roundtrip():
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "games.json")
            first = GameStore(max_games=10, ttl=60, state_path=path)
            gid = first.create(pc.initial_position("v1.0"))
            seats = first.seats(gid)
            assert seats is not None
            second = GameStore(max_games=10, ttl=60, state_path=path)
            assert second.seats(gid) == seats
            assert second.verify_seat(gid, seats["ember"]) == "ember"
            assert second.rev(gid) == 0

    def test_friend_invite_survives_the_creator_move():
        """A move must not close the session: the invite is exchanged on join."""
        store = _store()
        pos = pc.initial_position("v1.0")
        gid, creator, invite = store.create_friend(pos)
        # The page's own instruction is "send the link, play your turn, then end
        # turn", so the creator's first move normally happens before the opponent
        # opens the link.
        assert store.friend_move(gid, creator, 2, pos) == "ember"
        side, token, meta = store.friend_join(gid, invite)
        assert side == "ember" and token, (side, bool(token))
        assert meta.get("ply") == 2 and meta.get("side_to_move") == "ember", meta
        # The creator keeps its own seat: the join must not touch nord's token.
        assert store.friend_state(gid)[1]["tokens"].get("nord")
        # Still single-use, and the creator's token still authorises its own turn.
        try:
            store.friend_join(gid, invite)
        except FriendError as exc:
            assert exc.status == 409, exc.status
        else:
            raise AssertionError("the invite was exchanged twice")
        assert store.friend_move(gid, token, 3, pos) == "nord"

    def test_friend_join_side_ignores_the_ply():
        """The joiner takes the free seat whether or not the creator has moved."""
        store = _store()
        pos = pc.initial_position("v1.0")
        gid, creator, invite = store.create_friend(pos)
        side, token, _meta = store.friend_join(gid, invite)
        assert side == "ember" and token
        # A join only ever fills the empty seat; both-taken can only be reached
        # if a caller re-mints a token, so assert the guard's shape directly.
        meta = store.friend_state(gid)[1]
        meta["tokens"] = {"nord": meta["tokens"]["nord"], "ember": meta["tokens"]["ember"]}
        meta["invite"] = meta.get("invite") or _hash_token("x")
        store.games[gid]["meta"] = meta
        try:
            store.friend_join(gid, "x")
        except FriendError as exc:
            assert exc.status == 409, exc.status
        else:
            raise AssertionError("a full session accepted another join")

    def test_put_is_compare_and_swap():
        store = _store()
        pos = pc.initial_position("v1.0")
        gid = store.create(pos)
        assert store.rev(gid) == 0
        assert store.put(gid, pos, expected_rev=0) is True
        assert store.rev(gid) == 1
        try:
            store.put(gid, pos, expected_rev=0)
        except StaleState as exc:
            assert "rev 1" in str(exc), exc
        else:
            raise AssertionError("a stale rev overwrote the newer state")
        assert store.rev(gid) == 1
        # No expected_rev keeps the pre-0392 last-writer-wins behaviour for the
        # legacy single-move endpoint, which never quotes a rev.
        assert store.put(gid, pos) is True
        assert store.rev(gid) == 2

    for name, fn in (
        ("test_roundtrip_initial", test_roundtrip_initial),
        ("test_partial_stack_stays_partly_movable", test_partial_stack_stays_partly_movable),
        ("test_juno_turn_returns_the_page", test_juno_turn_returns_the_page),
        ("test_rejects_bad_board", test_rejects_bad_board),
        ("test_rejects_bad_owner", test_rejects_bad_owner),
        ("test_store_bounded", test_store_bounded),
        ("test_randomised_board_needs_its_map", test_randomised_board_needs_its_map),
        ("test_randomised_board_roundtrip", test_randomised_board_roundtrip),
        ("test_captured_randomised_capital_reports_winner", test_captured_randomised_capital_reports_winner),
        ("test_store_remembers_capitals", test_store_remembers_capitals),
        ("test_capital_map_argument_is_validated", test_capital_map_argument_is_validated),
        ("test_treasure_roundtrip", test_treasure_roundtrip),
        ("test_treasure_claim_through_the_adapter", test_treasure_claim_through_the_adapter),
        ("test_bad_treasure_is_rejected", test_bad_treasure_is_rejected),
        ("test_seat_tokens_are_minted_and_verified", test_seat_tokens_are_minted_and_verified),
        ("test_seat_tokens_are_not_derived_from_the_game_id", test_seat_tokens_are_not_derived_from_the_game_id),
        ("test_adopted_game_has_no_credential", test_adopted_game_has_no_credential),
        ("test_seat_tokens_survive_a_persisted_roundtrip", test_seat_tokens_survive_a_persisted_roundtrip),
        ("test_put_is_compare_and_swap", test_put_is_compare_and_swap),
        ("test_friend_invite_survives_the_creator_move", test_friend_invite_survives_the_creator_move),
        ("test_friend_join_side_ignores_the_ply", test_friend_join_side_ignores_the_ply),
    ):
        check(name, fn)
    for message in failures:
        print("FAIL " + message)
    print("game_state selftest: %d failures" % len(failures))
    return len(failures)


if __name__ == "__main__":
    raise SystemExit(1 if selftest() else 0)
