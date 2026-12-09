#!/usr/bin/env python3
"""0372 Part C: tap-to-paint cost at 1x and 2.5x, before and after.

Usage: /usr/bin/python3 tests/perf_0372_frames.py <page_url> [--label NAME]

Two numbers per zoom level, because they answer two different questions:

* `sync_ms` -- the synchronous work a tap does inside the page (rebuild the DOM,
  bind listeners, lay out). This is what a tap *costs* the main thread and what
  the 0372 incremental renderer changes; it is small enough to read directly.
* `paint_ms` -- tap to the second animation frame (the frame that carries the new
  pixels), measured with the CPU throttled 4x to model a phone-class handset.
  Unthrottled it saturates at two vsyncs (~33 ms) on both builds and hides the
  difference; throttled, a full-page rebuild costs extra frames and shows up.

Same viewport, same state, same tap sequence on both pages, so the two runs are
directly comparable. Median of 12 taps, p90 alongside.
"""
import json
import sys
import statistics

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"
LABEL = "page"
if "--label" in sys.argv:
    LABEL = sys.argv[sys.argv.index("--label") + 1]

TAP_SYNC = """(id) => { var t0 = performance.now(); onTileTap(id); return performance.now() - t0; }"""

TAP_FRAME = """async (id) => {
  var t0 = performance.now();
  onTileTap(id);
  await new Promise(function (r) { requestAnimationFrame(function () { requestAnimationFrame(r); }); });
  return performance.now() - t0;
}"""

SETUP = """(o) => {
  localStorage.removeItem('pc-boardsize'); localStorage.removeItem('pc-save');
  localStorage.setItem('pc-boardsize', '8');
  localStorage.setItem('pc-drama', '1');
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
  S.fogOn = true;
  S.fog.nord = Object.keys(S.tiles); S.fog.ember = Object.keys(S.tiles);
  var ids = Object.keys(S.tiles).filter(function (id) {
    var t = S.tiles[id]; return t.terrain === 'plains' && !t.treasure;
  }).slice(0, 6);
  ids.forEach(function (id) { var t = S.tiles[id]; t.owner = 'nord'; t.armies = 4; t.militia = 0; t.spent = 0; });
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
  return {ids: ids, tiles: document.querySelectorAll('#board [data-tile]').length};
}"""


def stats(xs):
    xs = sorted(xs)
    return {"median": round(statistics.median(xs), 2), "p90": round(xs[int(len(xs) * 0.9)], 2),
            "min": round(xs[0], 2), "max": round(xs[-1], 2)}


def measure(pg, ids, zoom, throttle):
    pg.evaluate("(z) => { if (z > 1) zoomTo(z); else zoomReset(); }", zoom)
    pg.wait_for_timeout(350)
    cdp = pg.context.new_cdp_session(pg)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": throttle})
    # a couple of warm taps so the first measurement is not a cold parse
    for i in range(3):
        pg.evaluate(TAP_SYNC, ids[i % len(ids)])
    sync = [pg.evaluate(TAP_SYNC, ids[i % len(ids)]) for i in range(12)]
    frames = [pg.evaluate(TAP_FRAME, ids[i % len(ids)]) for i in range(12)]
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    cdp.detach()
    return {"sync_ms": stats(sync), "paint_ms": stats(frames)}


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        pg.goto(PAGE)
        pg.wait_for_timeout(900)
        st = pg.evaluate(SETUP, {})
        pg.wait_for_timeout(250)
        res = {"label": LABEL, "url": PAGE, "tiles": st["tiles"],
               "cpu_throttle": 4,
               "one_x": measure(pg, st["ids"], 1, 4),
               "two_five_x": measure(pg, st["ids"], 2.5, 4)}
        print(json.dumps(res))
        browser.close()
        return 0


if __name__ == "__main__":
    sys.exit(run())
