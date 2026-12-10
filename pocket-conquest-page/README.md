# Pocket Conquest

A two-player strategy board game that plays on paper or in the browser: build your kingdom, discover hidden treasures, command your armies, conquer the crown. Two holds — Emberhold and Nordhold — face off on a tile board (6×5, 7×7 or 8×8) with fog of war, banking, research, and dice combat. Every rule runs on dice, tokens, and simple arithmetic; the browser version keeps no hidden state the paper game doesn't have.

## Play it

- **Live:** https://nordtronics.io/pocket-conquest/ (v0.8)
- **Preview:** https://nordtronics.io/pocket-conquest-preview/ (current development build)
- **Offline:** open `pocket-conquest-page/index.html` in any browser. Solo vs computer and pass-and-play work standalone; the art is embedded in the file on purpose, so the single file is the whole game.

Friend play online runs through the bridge (below): start an online game, send your friend the join link, and turns sync automatically. Parked games resume exactly where you left them from the games shelf.

## Repository layout

```
pocket-conquest-page/    The game page — one self-contained index.html
  index.html             Engine, AI, UI, styles, and embedded art (single file by design)
  art/                   Source art (.webp) that gets embedded into index.html
  tests/                 Playwright regression proofs and proofs (see Testing)
    proof_*.py, verify_*.py, screens_0351.py
  proof-logs/            Proof run output (generated, gitignored)
pocket-conquest-bridge/  Online-play server + agent opponent
  server.py              HTTP bridge the page talks to for online games
  pocket_conquest.py     Game engine (server-side mirror of the page rules)
  agent_core.py          Agent opponent plumbing
  rules.md               The paper rules (v1.1) — the page implements these
```

## Run it locally

Page only (solo/pass-and-play):

```sh
cd pocket-conquest-page
python3 -m http.server 8000
# open http://127.0.0.1:8000/index.html
```

With online play, also start the bridge:

```sh
cd pocket-conquest-bridge
./run.sh        # serves on port 8767 (live) — preview instance uses 8768
```

The page finds the bridge on the same host; bridge endpoints have no `/api` prefix. The "vs Juno" / "vs Agent" modes route moves through the bridge's agent endpoint (`agent_core.py`); with no bridge running those modes simply stay unavailable and everything else works.

## Testing

The proof scripts drive the real page in a browser (Playwright) and assert engine behavior end-to-end — combat math, fog masking, undo, shelf resume, friend view, bot personalities. Each prints `PASS`/`FAIL` lines.

```sh
cd pocket-conquest-page
python3 -m http.server 8995 --bind 127.0.0.1 &
python3 tests/proof_0351_engine.py http://127.0.0.1:8995/index.html
```

`run_regressions_0361.sh` (and `run_regressions_i2.sh`) run the current suite against a new page with an older page as comparison base; both pick free ports at runtime, so nothing else on the machine needs to be free. The comparison base is the `PC_BASE_PAGE_DIR` variable at the top of each runner. Requires Python 3 and Playwright (`pip install playwright && playwright install chromium`).

## Deploy

The page deploys as a single static file. Preview builds land at `/pocket-conquest-preview/` first and are playtested there; promotion to live is one file copy on the maintainer's word, never automatic. Verify the deployed file's md5 against the repo build after every deploy.

## Rules

`pocket-conquest-bridge/rules.md` is the paper rulebook (v1.1). If the page and the rulebook ever disagree, the rulebook is the design intent and the page has a bug.
