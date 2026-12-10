# 0392 step 1 — audit of the shipped bridge

Read against `origin/main` @ `ea89841` (bridge tree unchanged since 0328).
Every claim cites the file and function it comes from.

## Where it runs

| Item | Value | Source |
|---|---|---|
| Process | `python3 server.py`, `ThreadingHTTPServer`, one thread per request | `server.py:39`, `main()` |
| Live instance | user unit `pocket-conquest-bridge.service`, port **8767** | `pocket-conquest-bridge.service` |
| Preview instance | user unit `pocket-conquest-preview.service`, port **8768**, mount prefixes `/pocket-conquest-preview,/pocket-conquest` | `pocket-conquest-preview.service` (`PC_BRIDGE_PORT=8768`) |
| Deployed copy | `~/.local/share/pocket-conquest-preview/app` (preview) | unit `WorkingDirectory` |
| Bind address | `127.0.0.1` — loopback only, reached from outside through Tailscale Serve | `server.py:56` `BIND` |
| Public reachability today | `https://home.tail2bff3f.ts.net/pocket-conquest-preview` — Stephen's laptop, behind the tailnet | `bridgeBaseDefault()` in `pocket-conquest-page/index.html` |
| Model upstream | `https://api.deepseek.com/v1/chat/completions`, bearer key from `~/.hermes/.env` via `run.sh` | `server.py:59`, `ask_model()` |

## Endpoints the page calls

Routing is `route()` (`server.py:173`); the mount prefix is stripped first (`_strip_mount()`),
so each path answers both bare and prefixed.

| Method | Path | Handler | Payload | Auth today |
|---|---|---|---|---|
| POST | `/` or `/pocket-conquest-move` | `do_POST` kind `move` (`server.py:617`) | `{"position": {...}, "moves": [...]}` (`parse_request`, `server.py:340`) | **none** |
| POST | `/games` | kind `games` (`server.py:621`) | full page state: `board` (30 tiles), `gold`, `turn`, optional `you`/`capitals` | **none**; `CREATE_LIMITER` only |
| POST | `/games/{id}/move` | kind `game_move` (`server.py:632`) | full page state, resolved through `engine_position_from_page()` | **none** — the id is the whole credential |
| GET | `/games/{id}` | `do_GET` kind `game` (`server.py:549`) | returns `page_state_from_engine(position)` — the *unfiltered* board | **none** — the id is the whole credential |
| GET | `/health`, `/pocket-conquest/health` | `server.py:545` | `{"ok": true, "version": "1.1"}` | none (no state) |

Body handling: `Transfer-Encoding` refused (`:597`), `Content-Length` required and capped at
`MAX_BODY = 16384` (`:69`, `:606`), non-JSON refused (`_json_body`, `:707`).

## Session storage

`GameStore` (`game_state.py:413`), one per process, keyed by a 16-hex-character id minted by
`secrets.token_hex(8)` (`create()`, `:543`) — 64 bits, unguessable in practice but the id *is*
the credential.

* Bounded: `MAX_GAMES = 500`, `GAME_TTL_SECONDS = 6h`, pruned on every mutation
  (`_prune_locked`, `:535`).
* Persisted across restarts when `state_path` is set (`PC_BRIDGE_STATE_FILE`, else the unit's
  `StateDirectory` → `games.json`): atomic temp+fsync+`os.replace`, mode 0600 (`_save_locked`,
  `:507`). A failed write rolls the mutation back and answers 503 (`StoreWriteError`).
* **No secrets are stored today.** The entry is `{position, capitals, touched, moves}` — the
  state file is therefore not yet a credential store; 0392's seat tokens will make it one.
* Restart survival is real and proven for the page's own flow: an unknown id is re-created by
  `adopt()` from the page's full-state POST (`:564`), which is also the PC-03 defect below.

## Token generation / entropy

Only the game id: `secrets.token_hex(8)` = 64 bits (`game_state.py:548-550`). No seat token, no
session cookie, no signature — every caller holding the id is fully authorised.

## Rate limits and concurrency (what exists)

| Bound | Value | Source |
|---|---|---|
| Global POST bucket | 60/min, burst 10 | `RATE_LIMIT_PER_MIN`/`RATE_BURST`, `LIMITER` |
| Game creation bucket | 20/min, burst 5 | `CREATE_LIMITER`, `server.py:242` |
| Concurrency | 4 handler slots, 0.25 s wait | `MAX_CONCURRENCY`, `SLOTS`, `server.py:73` |
| Body size | 16 KiB | `MAX_BODY` |
| Header size / time | 8 KiB / 5 s | `MAX_HEADER_BYTES`, `HEADER_TIMEOUT` |

Missing, and named by the review as PC-05/PC-06: **GET is unlimited** (`do_GET` never consults a
limiter), the buckets are global rather than per-IP/per-game, and `ThreadingHTTPServer` has no
connection cap other than the 4 POST slots.

## CORS (PC-08)

`cors_headers()` (`server.py:258`) echoes **any** origin when `PC_BRIDGE_ALLOWED_ORIGINS` is
unset, and grants `Access-Control-Allow-Private-Network: true`. That comment is explicit that it
is safe only because the endpoint carries no credentials — which 0392 changes, so the allowlist
must be pinned in the same PR that introduces seat tokens.

## Confirmed defects, mapped to the code

| ID | Finding | Site |
|---|---|---|
| PC-01 | No seat authentication anywhere; the game id authorises both seats | `do_GET` `:549`, `do_POST` `:632` |
| PC-02 | Client-authoritative board: the caller POSTs the whole position and the server only applies the bot's reply | `_game_position()` `:719`, comment at `:640` |
| PC-03 | `GAMES.adopt(gid, position)` accepts a **caller-chosen** 16-hex id and creates it, bypassing `CREATE_LIMITER` and the MAX_GAMES intent | `game_state.py:564`, called at `server.py:644` |
| PC-04 | `GET /games/{id}` returns the full board to any caller — no per-seat fog filtering for human seats | `server.py:561` |
| PC-07 | Move is read-modify-write with no CAS; two concurrent turns are last-writer-wins (the only guard is a ply rewind check, `:639`) | `server.py:632-660`, `GameStore.put` `:609` |

## What this branch changes (iteration 6, first worker pass)

`game_state.py` gains the Phase-1 primitives the server and page will enforce next:

* `SEATS = ("nord", "ember")`, `GameStore.mint_seats()` — `secrets.token_hex(16)` per seat
  (128 bits), minted at `create()` and stored in the entry, never derived from the game id.
* `GameStore.seats(gid)` — copy of the tokens, for the create/join reply only.
* `GameStore.verify_seat(gid, token)` — the seat, or `None`; constant-time compare
  (`hmac.compare_digest`), and no distinction between "wrong token", "no such game" and "adopted
  pre-0392 game" so the caller learns nothing.
* `GameStore.put(..., expected_rev=)` + `StaleState` + `rev` counter — the CAS for PC-07. A caller
  that omits `expected_rev` keeps the old last-writer-wins behaviour, so the legacy single-move
  endpoint is unaffected.
* The state file round-trips `seats`/`rev`; an adopted id has `seats: None` and can never be
  moved (`verify_seat` → `None`), which is the PC-03 fix at the store level.

Five new selftest cases cover minting, non-derivation, the adopted-id case, persistence and CAS
(`python3 game_state.py` → `0 failures`, 19 checks).

**Not in this commit (next passes, same branch):** server enforcement of the token on
`/games/{id}/move` and `/games/{id}` (PC-01), the page-side token plumbing (create → store →
`X-Seat-Token` on move and poll, join link carrying the ember token), removal of the `adopt`
path for unknown ids (PC-03 at the endpoint), per-seat filtered views (PC-04), per-IP/per-game
GET limits and CORS pinning (PC-05/PC-08), VPS systemd+nginx hosting, and the two-device public
join proof. The task stays in `active/` until those land.
