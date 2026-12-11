# Pocket Conquest

A two-player strategy board game that plays on paper or in the browser: build your kingdom, discover hidden treasures, command your armies, conquer the crown. Two holds — Emberhold and Nordhold — face off on a tile board (6×5, 7×7 or 8×8) with fog of war, banking, research, and dice combat. Every rule runs on dice, tokens, and simple arithmetic; the browser version keeps no hidden state the paper game doesn't have.

## Play it

- **Live:** https://nordtronics.io/pocket-conquest/ (v0.8)
- **Preview:** https://nordtronics.io/pocket-conquest-preview/ (current development build)
- **Offline:** build the single file (`python3 pocket-conquest-page/tools/build_standalone.py`, output `dist/pocket-conquest-standalone.html`) and open it in any browser. Solo vs computer and pass-and-play work from `file://`; the standalone embeds every script, style and art file, so one file is the whole game.

Friend play online runs through the bridge (below): start an online game, send your friend the join link, and turns sync automatically. Parked games resume exactly where you left them from the games shelf.

## Repository layout

```
pocket-conquest-page/    The game page — split runtime sources + a standalone build
  index.html             HTML shell: markup + css/app.css + the js/ modules, in order
  css/app.css            styles; art referenced as ../art/<name>.<hash>.webp
  js/01..10-*.js         code modules, loaded in document order (shared global scope)
  art/                   art sources, content-hashed filenames (immutable cache keys)
  tools/build_runtime.py     builds dist/runtime/ for deploy: hashed css/js URLs + manifest
  tools/build_standalone.py  assembles dist/pocket-conquest-standalone.html (single file)
  tools/deploy_preview.sh    assets-first deploy; the shell flips with one atomic rename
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

### Module load order is load-bearing

The ten `js/` files are plain classic scripts in one shared global scope, loaded in the order the shell lists them. Top-level declarations in the page are only `var` and `function`, so this reproduces the single-file page's semantics exactly with no bundler. It also means an earlier module may not use anything defined in a later one: `js/10-wireup.js` is last because it calls `render`, `renderShelf`, `bootScreens`, `applyProductVersion` and friends, all defined above it. When adding a module, put it where its dependencies already exist, and add it to the shell's script list in the same position.

## Testing

The proof scripts drive the real page in a browser (Playwright) and assert engine behavior end-to-end — combat math, fog masking, undo, shelf resume, friend view, bot personalities. Each prints `PASS`/`FAIL` lines.

```sh
cd pocket-conquest-page
python3 -m http.server 8995 --bind 127.0.0.1 &
python3 tests/proof_0351_engine.py http://127.0.0.1:8995/index.html
```

`run_regressions_0361.sh` (and `run_regressions_i2.sh`) run the current suite against a new page with an older page as comparison base; both pick free ports at runtime, so nothing else on the machine needs to be free. The comparison base is the `PC_BASE_PAGE_DIR` variable at the top of each runner. Requires Python 3 and Playwright (`pip install playwright && playwright install chromium`).

## Deploy

The preview deploys as a runtime tree: `index.html` shell, `css/app.<hash>.css`, `js/<name>.<hash>.js` and `art/<name>.<hash>.webp`. Every URL is content-addressed, so a deploy only adds files and then swaps the shell with one atomic rename — a reader can never get a shell and assets from different builds.

```sh
python3 pocket-conquest-page/tools/build_runtime.py     # dist/runtime/ + manifest.json
pocket-conquest-page/tools/deploy_preview.sh            # uploads assets, checks the manifest, flips the shell
```

nginx serves the hashed asset directories with `Cache-Control: public, max-age=31536000, immutable` and the shell and manifest with `no-cache` (revalidate). A code-only update re-downloads the shell plus the modules that changed; art stays in the browser cache.

The live 0.8 page is still a single static file and is untouched by this. Promotion to live is one file copy on the maintainer's word, never automatic.

## Rules

`pocket-conquest-bridge/rules.md` is the paper rulebook (v1.1). If the page and the rulebook ever disagree, the rulebook is the design intent and the page has a bug.