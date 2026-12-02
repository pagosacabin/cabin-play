# pocket-conquest-bridge

An agent endpoint for the Pocket Conquest page. The page POSTs the current
position and the legal moves it knows about; the endpoint answers with one legal
move chosen by DeepSeek (the same key and model Hermes uses), or with an error so
the page falls back to its built-in computer.

```
POST /pocket-conquest-move
     {"position": {...}, "moves": ["M B5 B4 2", ...]}
  -> 200 {"move": "M C5 C4 5"}
  -> 400 {"error": "..."}      malformed or unknown position (fail-closed)
  -> 429 {"error": "..."}      rate limit
  -> 500 {"error": "..."}      the model produced no legal move (page falls back)

POST /games                 {"game": "pocket-conquest", "mode": "juno", "state": {...}}
  -> 200 {"id": "<16 hex>", "game": "pocket-conquest", "state": {...}}
POST /games/{id}/move       {"game": "pocket-conquest", "state": {...}}   # ember's turn
  -> 200 {"id": ..., "move": "M E1 D1 3", "state": {...}}                 # state.turn = "nord"
  -> 400 {"error": "..."}      malformed state, or a state older than the stored game
  -> 500 {"error": "..."}      the model produced no legal move (page falls back)
GET /games/{id}             -> 200 {"id": ..., "state": {...}}            # the page's poll
  -> 404 {"error": "no such game"}

GET /health -> 200 {"ok": true}
```

Nothing is installed beyond the Python 3 standard library (3.11+). The DeepSeek
key is read from `DEEPSEEK_API_KEY` (or from `~/.hermes/.env` via `run.sh`) and
never written to a file, logged, or echoed.

## Files

| File | Purpose |
|---|---|
| `pocket_conquest.py` | Rules engine: legal-move generation, move validation, combat, income, turn handoff, `--selftest` |
| `agent_core.py` | Prompt builder (rules + board + gold + armies + legal list + tactics hints), reply parser, retrying `pick_legal` |
| `game_state.py` | Adapter between the page's state shape (`board`/`nord`/`ember`/`ready`) and the engine's (`grid`/`S`/`R`/`moved`) + the bounded in-memory game table |
| `server.py` | The HTTP service: validation, one deadline for the whole request, rate limits, worker pool, journal, the `/games` routes |
| `proof.py` | End-to-end check of the single-move endpoint; every returned move is re-validated by the engine |
| `proof_games.py` | End-to-end check of the `/games` flow, the CORS preflight, the legacy endpoints and the input caps |
| `run.sh` | Foreground start |
| `pocket-conquest-bridge.service` | systemd user unit for the deployed copy |

## Position JSON schema

```json
{
  "side": "S",
  "gold": {"S": 10, "R": 10},
  "turn": 1,
  "grid": {
    "B5": {"terrain": "capital", "owner": "S", "town": null, "capital": "S",
           "armies": 3, "moved": false, "built_armies": 0},
    "...": {}
  },
  "captured_this_turn": []
}
```

- `side`: `"S"` (Nordhold) or `"R"` (Ember Court) — the side to move.
- `gold`: `{"S": int, "R": int}`, or a single int for the side to move.
- `turn`: positive integer; increments when `"R"` ends a turn.
- `grid`: all 30 tiles keyed `"A1"`..`"F5"`.
  - `terrain`: `"plain" | "hill" | "town" | "capital"`.
  - `owner`: `"S" | "R" | null`.
  - `town`: `null`, or `{"name": str, "militia": int}`.
  - `capital`: `null`, or `"S" | "R"`.
  - `armies`: non-negative integer of occupying armies (`0` if empty).
  - `moved`: true if the stack here already moved/attacked this turn.
  - `built_armies`: how many armies here were raised this turn — only those are
    immobile. `built` is accepted as a legacy flag and means `built_armies = armies`.
  - `treasure`: `null`, or `{"kind": "gold" | "armies" | "relic", "bonus":
    "attack" | "defense" | null}` (0285). Placement is the page's:
    3-4 plain tiles carry a treasure (2-3 in a v1.0 6x5 game), each at least 2
    spaces (Manhattan) from any capital or town. The bridge only bounds-checks
    the shape it acts on — it never second-guesses a placement with a 400.
- `captured_this_turn`: tiles captured by the side that just moved (no building
  there until next turn).
- `winner` (optional): `"S"` or `"R"` once a capital has been taken.

`normalise_position(raw)` also accepts `"board"` as an alias for `"grid"`, a 5x6
row-major list of cells, and cells written in the compact diagram form: `.`
(plain), `H` (hill), `T2` (neutral town, militia 2), `S3*` (a stack of 3 on its
capital), `R2T` (a stack on its own town), trailing `~` for moved/just-built.
Anything else raises `ValueError`, which the service turns into a 400.

## Move string grammar

Moves are single-space-delimited ASCII strings:

| Move | Meaning |
|---|---|
| `B B5 2` | build 2 armies at B5 (5 gold each; capital or an owned town only) |
| `M B5 B4 3` | move 3 armies orthogonally from B5 to B4 |
| `M B5 B4 3 + C3 2` | the same attack with C3 contributing 2 armies as pincer support |
| `END` | end the turn: collect income, clear the moved/built flags, hand over |

A side is never forced to move, so `END` is always legal and is how a turn
finishes. Combat is resolved in the engine only to validate a move; the page
keeps the authoritative board.

A malformed or illegal move string gives `is_legal(position, move) == False`, and
`apply_move` raises `ValueError`.

## Treasure tiles (0285)

A tile may carry one treasure. Moving a stack onto it is what claims it, and an
assault that takes the tile is such a move (a failed assault claims nothing):

| kind | claim | afterwards |
|---|---|---|
| `gold` | +10 gold to the claiming side | treasure removed; the tile is an ordinary owned plain |
| `armies` | +3 armies on the arriving stack | treasure removed; the tile is an ordinary owned plain |
| `relic` | none — it stays | the relic belongs to the tile's owner and changes hands when the tile is captured |

A relic adds **+2** to its holder's combat total while the fight is on its tile:
an `attack` relic when the holder attacks from the tile (the attacking stack
stands on it), a `defense` relic when the holder defends it (the tile being
attacked). The bonus is part of the round's totals, so it shifts the margin and
therefore the loser's losses. It follows the tile: capture the tile and the +2
belongs to the new owner from the next fight on it.

## What the model is told, every move

`agent_core.build_prompt()` sends the condensed but complete rules, a strategy
line, the board, whose turn it is, both sides' gold and army totals, a `TREASURES:`
line naming every treasure left on the board (and whose relic it is), a `TACTICS:`
line naming any capital-taking, treasure-claiming or clearly favourable attack,
and the numbered list of legal moves. It asks for exactly one entry from that
list and nothing else. A reply is accepted only if it is in the list — a bare list number, a
quoted move, or a move inside a sentence all parse; anything else is retried once
with the error appended, and then the endpoint answers 500 so the page uses its
own computer. It never answers a random legal move.

Measured on 2026-11-27 with deepseek-flash (`thinking: disabled`): 384-756 prompt
tokens (0-512 of them cache hits) and 1-9 completion tokens per move, 0.6-0.8 s
round trip over 12 logged calls.

## Run it

```bash
~/.local/share/pocket-conquest-bridge/app/run.sh          # foreground
systemctl --user start|stop|restart pocket-conquest-bridge.service
journalctl --user -u pocket-conquest-bridge.service -f
```

The unit is a **user** unit, but `astroboy` has lingering enabled (`Linger=yes`),
so the user manager `user@1000.service` is started by PID 1 at boot and the unit
starts without anyone logging in: `user@1000` has been up since this boot
(2026-11-18 13:36:53) while the graphical login session is a later, separate
session. So no manual restart should be needed after a reboot — **mechanism
verified, reboot not performed** (this host's reboot belongs to 0262/0264).

## Tailscale Serve

The page is HTTPS, so the endpoint must be too. Serve config on this host belongs
to root; the one command that publishes the service on the tailnet is

```bash
sudo tailscale serve --bg --https=443 --set-path /pocket-conquest http://127.0.0.1:8767
```

giving `https://home.tail2bff3f.ts.net/pocket-conquest`. A worker run cannot write
serve config (`Access denied: serve config denied`), so that is Stephen's command.

**Paste into the page's agent box:** `https://home.tail2bff3f.ts.net/pocket-conquest`

`tailscale serve --set-path` keeps the mount prefix in the forwarded path (proven
on the chess bridge, where the upstream sees `/chese-move/chess-move`), so the
service accepts the POST at the mount root (`/pocket-conquest`), with a trailing
slash, at `/pocket-conquest/pocket-conquest-move`, and at the bare
`/pocket-conquest-move` for a direct localhost call. `GET` health answers at
`/health` and `/pocket-conquest/health`. The `/games` routes take the same prefix,
so the page's `POST /pocket-conquest/games` and
`GET /pocket-conquest/games/{id}` reach the service; the prefix is stripped before
routing.

## The `/games` game-state API (Juno mode)

The page's Juno mode is asynchronous: it creates a game, plays its own turn
locally, POSTs the finished turn, then polls `GET /games/{id}` every 4 s until
`state.turn` reads `"nord"`, at which point `adoptState()` copies each tile's
`owner`, `armies`, `immobile` and `acquiredPly` plus `gold`, `ply` and `winner`.

* `POST /games` seeds a game from the page's state and returns its id. The board
  is the page's; the service never invents one.
* `POST /games/{id}/move` converts the posted board to an engine position with
  Ember to move, asks DeepSeek for one legal move (`agent_core.pick_legal`),
  applies it, applies `END` (income + handover), and returns the whole new state
  in the page's shape.
* `GET /games/{id}` returns the stored state for the poll.

**Browser prerequisite (proven, and it is what the "Failed to fetch" really was).**
Chrome blocks a public-origin page (`https://nordtronics.io`) from fetching a
private address (`home.tail2bff3f.ts.net`) under its Local Network Access policy:
the request never leaves the browser and the page reports "Failed to fetch",
whether or not the API exists. Two things follow:

* the service answers the CORS preflight with `Access-Control-Allow-Private-Network:
  true` (needed by the older Private Network Access path);
* the user must allow the page local-network access once — Chrome shows
  "Allow nordtronics.io to access devices on your local network?" on the first
  Start Juno game. With that permission granted the full flow works in a real
  browser — create, play, End turn, poll, "Juno replied — your move." (task 0279's
  browser proof).

Details that matter:

- **State conversion is one-way per request, page-authoritative.** `game_state.py`
  rebuilds the engine position from the posted board every time (the page holds
  the truth), so replaying a move cannot corrupt a game from the engine's side; a
  move for an unknown id re-adopts the caller's id instead of 404ing the game, and
  a state whose `ply` is older than the stored game is refused with 400 (no
  rewinding a known id).
- **A restart keeps the table (0328).** The `GameStore` writes the whole table —
  every game plus its creation-time capital map — to `games.json` in the unit's
  `StateDirectory` (`~/.local/state/pocket-conquest-bridge/`, mode 600) on every
  create and every move, and loads it at startup. Writes are atomic (temp file in
  the same directory, `fsync`, `os.replace`), so a kill mid-write leaves the old
  file intact; a temp file a killed writer left behind is swept on the next start.
  A redeploy or restart therefore continues every live game, randomised boards
  included — proven end to end against the real service: create a v1.1 game, move,
  `systemctl --user restart`, move again (proof_0328.py, Part B).
- **A missing state file starts empty; a corrupt one is preserved aside.** No file
  is the first-run case (and what an older deployment looks like after its first
  restart on this code): the store starts empty and new games work. An unparseable
  or malformed file is renamed to `games.json.corrupt-<epoch>` and the service
  starts empty — it never crash-loops on it, and the bad file is kept for
  inspection rather than overwritten.
- **The two instances cannot see each other's games.** The live and preview units
  name different `StateDirectory` values (`pocket-conquest-bridge` /
  `pocket-conquest-preview`), and `PC_BRIDGE_STATE_FILE` overrides the path for a
  one-off instance. Without a state path the store is purely in memory, as before.
- **An adopted id still works.** A move for an unknown id (an older deployment's
  game, or a file that was thrown away as corrupt) is re-adopted from the page's
  own payload: on the fixed board the capital tiles are the board's own, and a
  capital captured *before* that restart is the one thing that cannot be
  re-labelled (its owner no longer says which side it belongs to). On a randomised
  board with no stored map the move is still refused with 400 ("a randomised board
  needs its capital map") — that is the fallback path, not the normal one.
- **`ready` is a count, not a flag.** The page sends movable armies per tile, so a
  partially spent stack (5 armies, 3 of them just built) stays partly movable.
- **Terrain and owner vocabulary differ**: page `plains`/`hills`/`neutral` ↔
  engine `plain`/`hill`/owner `None` + town militia; the engine's `capital` field
  is the tile's original side, which is how a captured capital is detected.
- **The capital map is per game, recorded at creation.** The page may randomise
  the capitals and towns, so `CAPITAL_SIDE` is no longer the source of truth:
  `POST /games` freezes `{tile: original side}` from the posted board (at
  creation a capital's owner *is* its original side) and the `GameStore` keeps it
  beside the position. Later moves resolve capital tiles through that map, and
  towns are derived from each tile's own `terrain` + `name`, so no layout is
  hardcoded. An adopted id has no map, so the capital sides are derived from the
  owners in that request and accepted only when the capital set is one of the
  fixed layouts; anything else (a randomised board) is refused with 400 rather
  than silently mislabelled.
- **The table is bounded** (500 games, 6 h idle TTL) and creation draws from its
  own bucket (20/min, burst 5) so a burst cannot evict live games.
- **The prompt is bounded.** A maximal board offers thousands of legal moves; at
  most `MAX_LEGAL_FOR_PROMPT` (240) reach the model, `END` always among them.

## Self-test

```bash
python3 pocket_conquest.py --selftest   # rules engine (runs agent_core's too)
python3 agent_core.py --selftest        # prompt builder and reply parser
python3 game_state.py                   # page<->engine adapter and game table
python3 proof.py http://127.0.0.1:8767  # end-to-end against a running instance
python3 proof_games.py https://home.tail2bff3f.ts.net/pocket-conquest  # /games flow
python3 proof_variable_board.py https://home.tail2bff3f.ts.net/pocket-conquest
                                        # randomised board + capture, then re-runs
                                        # proof_games.py unchanged for the default board
```
