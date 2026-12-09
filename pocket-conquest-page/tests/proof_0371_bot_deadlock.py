#!/usr/bin/env python3
"""0371 proof -- the fog-on bot deadlock, pinned.

The deadlock (measured at d72ddb2, the 0370 tip): the Advanced bot plans a
two-tile Logistics march with `moveDestinationsView`, which is fog-honest and
cannot see a hidden garrison. `doMove` then refuses the plan (the engine knows
the tile is held) and the old code returned unconditionally, so the stack stood
still -- every ply re-planned the same illegal jump and abandoned its turn. The
mass never advanced, the frontier stayed thin, and two Advanced commanders could
sit on 1000+ armies each until the ply cap.

R1  the ten seeds that stalled pre-fix (7 on 8x8, 3 on 7x7, fog on, both sides
    Advanced/balanced) all reach a winner inside the 400-ply cap;
R2  no ply abandons a stack after a refused plan: if a stack's move attempt is
    refused and it still has movable armies, a successful move from that tile
    follows in the same ply (or the tile is gone).

Usage: /usr/bin/python3 tests/proof_0371_bot_deadlock.py [page_url] [--base URL]
The optional --base URL runs the same checks against an earlier build as a
negative control; R1/R2 are expected to FAIL there.
"""
import sys

from playwright.sync_api import sync_playwright

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8998/index.html"
BASE = None
if "--base" in sys.argv:
    i = sys.argv.index("--base")
    if i + 1 < len(sys.argv):
        BASE = sys.argv[i + 1]

STALLED = [(8, 8370), (8, 8407), (8, 8592), (8, 8888), (8, 9665), (8, 10849), (8, 11367),
           (7, 11293), (7, 12255), (7, 12329)]

JS_SEEDS = r"""(spec) => {
  var out = [];
  spec.forEach(function (s) {
    var cols = s[0], rows = s[1], seed = s[2];
    window.__seed = seed;
    Math.random = function () { window.__seed = (window.__seed * 1103515245 + 12345) % 2147483648; return window.__seed / 2147483648; };
    S = newState(randomLayout({cols: cols, rows: rows}));
    S.winner = null; S.fogOn = true;
    if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
    var plies = 0;
    while (!S.winner && plies < 400) { aiTakeTurn(S.turn, "advanced", "balanced"); plies++; if (!S.winner) endPly(); }
    out.push({cols: cols, seed: seed, winner: S.winner, plies: plies});
  });
  return out;
}"""

# R2 instrument: every doMove call is recorded per ply; a refused plan must not
# be the tile's last word for the turn.
JS_ABANDON = r"""(args) => {
  var games = args.games, cols = args.cols, rows = args.rows, base = args.base;
  var abandoned = [];
  for (var g = 0; g < games; g++) {
    var seed = base + g * 37;
    window.__seed = seed;
    Math.random = function () { window.__seed = (window.__seed * 1103515245 + 12345) % 2147483648; return window.__seed / 2147483648; };
    S = newState(randomLayout({cols: cols, rows: rows}));
    S.winner = null; S.fogOn = true;
    if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
    var _dm = window.doMove;
    var failed = {}, ok = {};
    window.doMove = function (side, from, to, count, support) {
      var r = _dm.apply(this, arguments);
      if (r) ok[from] = (ok[from] || 0) + 1; else failed[from] = (failed[from] || 0) + 1;
      return r;
    };
    var plies = 0;
    while (!S.winner && plies < 120) {
      failed = {}; ok = {};
      var side = S.turn;
      var movableBefore = {};
      Object.keys(S.tiles).forEach(function (id) { var t = S.tiles[id]; if (t.owner === side && movable(t) > 0) movableBefore[id] = movable(t); });
      aiTakeTurn(side, "advanced", "balanced");
      Object.keys(failed).forEach(function (id) {
        if (ok[id]) return;                                  // a later move carried the turn
        var t = S.tiles[id];
        if (!t || t.owner !== side) return;                   // tile lost/taken
        if (movable(t) <= 0) return;                          // nothing left to move
        abandoned.push({seed: seed, ply: S.ply, side: side, tile: id, movable: movable(t), refused: failed[id]});
      });
      plies++;
      if (!S.winner) endPly();
    }
    window.doMove = _dm;
  }
  return abandoned;
}"""

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def run(pw, url, tag):
    b = pw.chromium.launch()
    pg = b.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url, wait_until="load")
    pg.wait_for_timeout(300)
    res = {}
    seeds = pg.evaluate(JS_SEEDS, [[c, c, s] for c, s in STALLED])
    res["seeds"] = seeds
    for c, r in ((8, 8), (7, 7)):
        res["abandon_%d" % c] = pg.evaluate(JS_ABANDON, {"games": 24, "cols": c, "rows": r, "base": 8000 + (0 if c == 8 else 5000)})
    res["errors"] = errs
    b.close()
    return res


def report(res, tag, expect_pass):
    stalled = [s for s in res["seeds"] if not s["winner"]]
    worst = max(s["plies"] for s in res["seeds"])
    detail = "resolved %d/%d, max plies %d, stalls %s" % (
        len(res["seeds"]) - len(stalled), len(res["seeds"]), worst, [s["seed"] for s in stalled][:4])
    if expect_pass:
        check("R1 the ten pre-fix stall seeds all reach a winner (%s)" % tag, not stalled, detail)
        for dim in ("abandon_8", "abandon_7"):
            ab = res[dim]
            check("R2 %s: no stack abandoned after a refused plan (%s)" % (dim[-1] + "x" + dim[-1], tag),
                  len(ab) == 0, "%d abandoned stacks%s" % (len(ab), (" e.g. " + str(ab[:2])) if ab else ""))
    else:
        print("CONTROL (%s): resolved %d/%d, stalls %s, abandoned 8x8=%d 7x7=%d"
              % (tag, len(res["seeds"]) - len(stalled), len(res["seeds"]), [s["seed"] for s in stalled][:4],
                 len(res["abandon_8"]), len(res["abandon_7"])), flush=True)
        return not stalled and not res["abandon_8"] and not res["abandon_7"]


with sync_playwright() as pw:
    res = run(pw, PAGE, "new")
    report(res, PAGE, True)
    if res["errors"]:
        print("PAGE ERRORS:", res["errors"][:3])
    if BASE:
        bres = run(pw, BASE, "base")
        ok = report(bres, BASE, False)
        check("R0 negative control: the same checks fail on the base build", not ok)

print("")
print("%d checks, %d failed" % (TOTAL[0], len(fails)))
sys.exit(1 if fails else 0)
