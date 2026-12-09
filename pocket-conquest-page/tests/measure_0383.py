#!/usr/bin/env python3
"""0383 measurement table: fullest-state sheet height, corner auto-pan, contrast.
Usage: /usr/bin/python3 measure_0383.py <page_url> <label>
"""
import re
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
LABEL = sys.argv[2] if len(sys.argv) > 2 else "page"
VPS = [(360, 640), (384, 832), (1280, 800)]

SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', o.board || '7x7');
  localStorage.setItem('pc-drama', 'off');
  localStorage.removeItem('pc-save');
  try { setDrama(false); } catch (e) {}
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 8;
  S.fogOn = false; S.fog = { nord: [], ember: [] };
  S.gold = { nord: 40, ember: 20 };
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
    t.acquiredPly = -1; t.capitalSide = null;
  });
  var ids = Object.keys(S.tiles).sort();
  S.tiles[ids[0]].terrain = 'town'; S.tiles[ids[0]].owner = 'nord';
  S.tiles[ids[0]].militia = 2; S.tiles[ids[0]].armies = 3; S.tiles[ids[0]].acquiredPly = -1;
  S.tiles[ids[ids.length - 1]].terrain = 'plains';
  S.tiles[ids[ids.length - 1]].owner = 'nord'; S.tiles[ids[ids.length - 1]].armies = 2;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false; ui.pendingAttack = null;
  showScreen('game'); zoomReset(); render();
  var d = document.getElementById('sheetSel');
  if (d.classList.contains('open')) d.querySelector('.sh').click();
  return ids[0];
}"""

SELECT = """(id) => {
  ui.sel = null; render(); ui.sel = id; ui.moveCount = 99; render();
  var d = document.getElementById('sheetSel');
  if (!d.classList.contains('open')) d.querySelector('.sh').click();
  return true;
}"""

MEASURE = """() => {
  function r(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return {t: b.top, b: b.bottom, l: b.left, rr: b.right, w: b.width, h: b.height}; }
  var dock = document.getElementById('sheetSel');
  var tile = ui.sel ? document.querySelector('#board [data-tile="' + ui.sel + '"]') : null;
  return {vw: innerWidth, vh: innerHeight, dock: r(dock), tile: r(tile),
          hud: r(document.querySelector('#screen-game .ghud')),
          open: dock.classList.contains('open'),
          panelBg: getComputedStyle(dock.querySelector('.panel')).backgroundColor};
}"""

COLORS = """() => {
  function bg(el) {
    var n = el;
    while (n && n !== document.documentElement) {
      var c = getComputedStyle(n).backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)') return c;
      var gi = getComputedStyle(n).backgroundImage || '';
      var m = gi.match(/rgba?\\([^)]+\\)/g);
      if (m) return m[m.length - 1];
      n = n.parentElement;
    }
    return 'rgb(255,255,255)';
  }
  function s(sel) { var e = document.querySelector(sel); if (!e) return null;
    return {fg: getComputedStyle(e).color, bg: bg(e), text: (e.textContent || '').trim().slice(0, 34)}; }
  return {panel: (function(){var e=document.querySelector('#sheetSel .panel');return e?{bg:bg(e)}:null;})(),
          summary: s('#sheetSel .summary'), where: s('#sheetSel .summary .where'),
          note: s('#sheetSel .note'), build1: s('#sheetSel #buildBtn'),
          buildMax: s('#sheetSel #buildMaxBtn'), header: s('#sheetSel .sh h2'),
          chip: s('#sheetSel .chip')};
}"""


def parse(s):
    m = re.match(r"rgba?\(([^)]+)\)", s or "")
    if not m:
        return None
    p = [float(x) for x in m.group(1).replace("/", " ").split(",")]
    return p[:3]


def lum(c):
    def f(x):
        x /= 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def ratio(a, b):
    la, lb = lum(a), lum(b)
    return round((max(la, lb) + 0.05) / (min(la, lb) + 0.05), 2)


with sync_playwright() as pw:
    br = pw.chromium.launch()
    for vw, vh in VPS:
        ctx = br.new_context(viewport={"width": vw, "height": vh}, is_mobile=(vw < 700), device_scale_factor=1)
        pg = ctx.new_page()
        pg.goto(URL, wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_timeout(1500)
        town = pg.evaluate(SETUP, {"board": "7x7"})
        pg.evaluate(SELECT, town)
        pg.wait_for_timeout(450)
        m = pg.evaluate(MEASURE)
        pct = 100.0 * m["dock"]["h"] / m["vh"]
        print("%s %dx%d fullest: sheet h=%.1f px = %.1f%% vh; tile top=%.1f bottom=%.1f sheet top=%.1f open=%s" % (
            LABEL, vw, vh, m["dock"]["h"], pct, m["tile"]["t"], m["tile"]["b"], m["dock"]["t"], m["open"]))
        if m["open"]:
            c = pg.evaluate(COLORS)
            rows = []
            for k in ("summary", "where", "note", "build1", "buildMax", "header", "chip"):
                e = c.get(k)
                if not e:
                    continue
                fg, bg = parse(e["fg"]), parse(e["bg"])
                if fg and bg:
                    rows.append("%s %.2f:1" % (k, ratio(fg, bg)))
            print("   contrast: " + ", ".join(rows))
            print("   panel bg: %s" % (c["panel"]["bg"] if c["panel"] else "?"))
        ctx.close()
    br.close()
