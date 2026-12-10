#!/usr/bin/env python3
"""0391 proof -- menu sheet: one "Menu" control, war log + legend ink measured.

Criteria (task 0391):
  1  exactly one control in the open-menu state reads "Menu"; the inner button
     names its destination (the title screen) and New game is untouched
  2  war-log heading + body (every entry class: plain, battle, gold, flavour,
     comment, and the .lt stamps) >= 4.5:1 at 360x640, 384x832, 1280x800,
     measured twice: against the pixels actually painted behind the text, and
     analytically against the BRIGHTEST board tile behind the sheet (0384 method)
  3  the legend block and every other text inside the menu sheet >= 4.5:1
  4  no regression: the sheet still opens/closes from the bottom bar, no page
     scroll, every control >= 44x44, New game still present

Usage: /usr/bin/python3 tests/proof_0391_menu.py <page_url> [--shots DIR] [--tag NAME]
Exit 0 only when every check passes.
"""
import json
import os
import re
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

ARGS, FLAGS = [], {}
_argv = sys.argv[1:]
i = 0
while i < len(_argv):
    a = _argv[i]
    if a.startswith("--"):
        k, eq, v = a[2:].partition("=")
        if not eq and i + 1 < len(_argv) and not _argv[i + 1].startswith("--"):
            i += 1
            v = _argv[i]
        FLAGS[k] = v
    else:
        ARGS.append(a)
    i += 1
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8993/index.html"
TAG = FLAGS.get("tag", "after")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0391/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]
VIEWPORTS = [(360, 640), (384, 832), (1280, 800)]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + (("  [%s]" % detail) if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def lum(rgb):
    v = np.array(rgb[:3], dtype=float) / 255.0
    v = np.where(v <= 0.03928, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def ratio(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


def parse_rgb(s):
    m = re.match(r"rgba?\(([^)]+)\)", s or "")
    if not m:
        return None
    parts = [float(x) for x in m.group(1).replace("/", " ").replace(",", " ").split()]
    return parts[:3] + ([parts[3]] if len(parts) > 3 else [1.0])


def over(fg, bg):
    a = fg[3]
    return [fg[i] * a + bg[i] * (1 - a) for i in range(3)] + [1.0]


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', '8x8');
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
  /* the worst case the task names: a bright (snow-white) board under the sheet */
  var ids = Object.keys(S.tiles).sort();
  S.tiles[ids[0]].terrain = 'town'; S.tiles[ids[0]].owner = 'nord'; S.tiles[ids[0]].militia = 2;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null; ui.locked = false;
  /* a war log carrying every entry class renderLog() can emit */
  S.log = [
    { ply: 8, side: 'nord', kind: 'note', text: 'Nordhold moves a stack from B2 to C3.' },
    { ply: 7, side: 'ember', kind: 'battle', text: 'Battle at C3: you 3 + die 4 vs 2 — you win, 1 army lost.' },
    { ply: 6, side: 'nord', kind: 'gold', text: 'Emberhold collects 4 gold at D5.' },
    { ply: 5, side: 'ember', kind: 'flavor', text: 'Ash drifts over the Emberhold road.' },
    { ply: 4, side: 'nord', kind: 'comment', text: 'Watching this one closely — nice flank.' }
  ];
  showScreen('game'); zoomReset(); render();
  document.getElementById('barMenuBtn').click();
  return true;
}"""

LABELS = """(o) => {
  /* A control's label is its whole textContent (the bottom-bar button puts its
     words in a <span class="gl">), so count controls by their own text, and
     headings/other text separately. */
  var isCtl = function (n) {
    return n.matches('button, a, [role="button"], input[type="button"], input[type="submit"]');
  };
  var vis = function (n) {
    if (!n || !n.getBoundingClientRect) return false;
    var r = n.getBoundingClientRect(), cs = getComputedStyle(n);
    return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  var hits = { controls: [], nonControls: [] };
  Array.prototype.forEach.call(document.querySelectorAll('body *'), function (n) {
    if (n.children.length) return;            /* leaves only: no double counting */
    if ((n.textContent || '').trim() !== 'Menu') return;
    if (!vis(n)) return;
    var ctl = n.closest('button, a, [role="button"]');
    if (ctl && vis(ctl)) {
      hits.controls.push({ tag: ctl.tagName.toLowerCase(), id: ctl.id || '',
                           cls: (ctl.className || '').toString(),
                           text: ctl.textContent.trim(),
                           label: ctl.getAttribute('aria-label') || '' });
    } else {
      hits.nonControls.push({ tag: n.tagName.toLowerCase(), id: n.id || '',
                              cls: (n.className || '').toString(), text: 'Menu' });
    }
  });
  /* de-duplicate: one entry per distinct control */
  var seen = {};
  hits.controls = hits.controls.filter(function (c) {
    var k = c.tag + '#' + c.id + '.' + c.cls;
    if (seen[k]) return false;
    seen[k] = 1; return true;
  });
  var inner = document.getElementById('gameMenuBtn');
  var menuSheet = document.getElementById('sheetMenu');
  return {
    sheetOpen: menuSheet.classList.contains('open'),
    controls: hits.controls, nonControls: hits.nonControls,
    innerText: inner ? inner.textContent.trim() : null,
    innerLabel: inner ? (inner.getAttribute('aria-label') || '') : null,
    heading: menuSheet.querySelector('.sh h2') ? menuSheet.querySelector('.sh h2').textContent.trim() : null,
    newGame: !!document.getElementById('newGameBtn') &&
             document.getElementById('newGameBtn').textContent.trim() === 'New game'
  };
}"""

MEASURE = """(o) => {
  var sec = document.getElementById(o.id);
  var body = sec.querySelector('.shbody');
  function box(el) { var r = el.getBoundingClientRect();
    return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; }
  function chain(el) {
    var out = [], n = el;
    while (n && n !== document.documentElement) {
      var cs = getComputedStyle(n);
      var c = cs.backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') out.push(c);
      else {
        var gm = (cs.backgroundImage || '').match(/rgba?\\([^)]+\\)/g);
        if (gm) out.push(gm[gm.length - 1]);
      }
      if (n === sec) break;
      n = n.parentElement;
    }
    return out;
  }
  function groupOf(n) {
    if (n.closest('#log')) return n.classList.contains('lt') ? 'warlog-stamp' :
      n.classList.contains('gold') ? 'warlog-gold' :
      n.classList.contains('flavor') ? 'warlog-flavor' :
      n.closest('.comment') ? 'warlog-comment' :
      n.closest('.battle') ? 'warlog-battle' : 'warlog-body';
    if (n.closest('.menu-legend')) return 'legend';
    if (n.closest('h3')) return 'heading';
    if (n.closest('.btn')) return 'button';
    return 'other';
  }
  var samples = [];
  var sels = 'p, h3, .btn, .chip, .aside, .lbl, .note, .menu-legend, .menu-legend span, ' +
             '.menu-legend b, .log, .log div, .log .lt, .log .gold, .log .flavor, .log .comment, b, span';
  Array.prototype.forEach.call(body.querySelectorAll(sels), function (n) {
    if (n.children.length && !n.matches('.menu-legend, .log div')) return;
    var txt = (n.textContent || '').replace(/\\s+/g, ' ').trim();
    if (!txt) return;
    var cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    var r = n.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    samples.push({ text: txt.slice(0, 46), group: groupOf(n), color: cs.color,
                   chain: chain(n), box: box(n), fs: cs.fontSize });
  });
  var de = document.documentElement;
  var small = Array.prototype.filter.call(body.querySelectorAll('button, .btn, .chip'),
    function (b) { var r = b.getBoundingClientRect();
      return r.width > 0 && (r.width < 44 || r.height < 44); })
    .map(function (b) { var r = b.getBoundingClientRect();
      return (b.id || b.className || b.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height); });
  return { rect: box(sec), samples: samples, small: small,
           pageScrollW: de.scrollWidth, innerW: window.innerWidth,
           pageScrollH: de.scrollHeight, innerH: window.innerHeight,
           bodyScroll: body.scrollHeight, bodyClient: body.clientHeight,
           sheetBg: getComputedStyle(sec).backgroundColor,
           backdrop: getComputedStyle(sec).backdropFilter || getComputedStyle(sec).webkitBackdropFilter || 'none' };
}"""

CLOSED = """() => {
  var s = document.getElementById('sheetMenu');
  if (s.classList.contains('open')) s.querySelector('[data-close]').click();
  return !s.classList.contains('open');
}"""

REOPEN = """() => {
  document.getElementById('barMenuBtn').click();
  return document.getElementById('sheetMenu').classList.contains('open');
}"""


def modal_color(im, box, dsf):
    """Most common painted colour inside a text box = the background behind the glyphs."""
    x0 = max(0, int(box["l"] * dsf)); x1 = min(im.shape[1], int(box["r"] * dsf))
    y0 = max(0, int(box["t"] * dsf)); y1 = min(im.shape[0], int(box["b"] * dsf))
    if x1 <= x0 or y1 <= y0:
        return None
    reg = im[y0:y1, x0:x1].reshape(-1, 3)
    cols, counts = np.unique(reg, axis=0, return_counts=True)
    return [int(v) for v in cols[int(np.argmax(counts))]]


def brightest_band(path, rect, dsf):
    im = np.asarray(Image.open(path).convert("RGB"))
    y0 = max(0, int(rect["t"] * dsf))
    band = im[y0:, :, :]
    if band.size == 0:
        return [255, 255, 255], im
    flat = band.reshape(-1, 3).astype(float)
    l = 0.2126 * flat[:, 0] + 0.7152 * flat[:, 1] + 0.0722 * flat[:, 2]
    return [int(x) for x in flat[int(np.argmax(l))]], im


def main():
    worst = {}
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--force-color-profile=srgb"])
        for (vw, vh) in VIEWPORTS:
            vname = "%dx%d" % (vw, vh)
            ctx = br.new_context(viewport={"width": vw, "height": vh},
                                 device_scale_factor=2,
                                 is_mobile=vw < 800, has_touch=vw < 800)
            pg = ctx.new_page()
            pg.goto(PAGE, wait_until="domcontentloaded")
            pg.wait_for_timeout(700)
            pg.evaluate(SETUP)
            pg.wait_for_timeout(400)

            lab = pg.evaluate(LABELS)
            if vw == 360:
                check("menu sheet is open", lab["sheetOpen"])
                check('exactly one control reads "Menu" in the open-menu state',
                      len(lab["controls"]) == 1, json.dumps(lab["controls"]))
                check("that control is the bottom-bar menu button",
                      len(lab["controls"]) == 1 and lab["controls"][0].get("id") == "barMenuBtn",
                      json.dumps(lab["controls"]))
                check('inner button names its destination (not "Menu")',
                      lab["innerText"] not in (None, "Menu"), str(lab["innerText"]))
                check("sheet heading still reads Menu", lab["heading"] == "Menu", str(lab["heading"]))
                check("New game untouched", lab["newGame"])

            m = pg.evaluate(MEASURE, {"id": "sheetMenu"})
            shot = os.path.join(SHOTS, "%s-menu-%s.png" % (TAG, vname))
            pg.screenshot(path=shot)

            # brightest tile behind the sheet, measured with it closed
            pg.evaluate(CLOSED)
            pg.wait_for_timeout(250)
            behind = os.path.join(SHOTS, "%s-behind-%s.png" % (TAG, vname))
            pg.screenshot(path=behind)
            base, _ = brightest_band(behind, m["rect"], 2)
            check("%s: sheet reopens from the bottom bar" % vname, pg.evaluate(REOPEN))
            pg.wait_for_timeout(250)

            im = np.asarray(Image.open(shot).convert("RGB"))
            rows = []
            worst_here = 99.0
            worst_txt = ""
            for s in m["samples"]:
                fg = parse_rgb(s["color"])
                if not fg:
                    continue
                # a tiny glyph box is mostly its own ink, so the modal colour is the
                # text, not the surface behind it: only measure real text blocks
                area = s["box"]["w"] * s["box"]["h"]
                painted = modal_color(im, s["box"], 2) if area >= 400 else None
                if painted and abs(painted[0] - fg[0]) < 8 and abs(painted[1] - fg[1]) < 8 \
                        and abs(painted[2] - fg[2]) < 8:
                    painted = None
                got = ratio(fg, painted) if painted else None
                # analytic worst case: composite the background chain over the brightest tile
                bg = base[:]
                for c in reversed(s["chain"]):
                    cc = parse_rgb(c)
                    if cc:
                        bg = over(cc, bg)
                worstc = ratio(fg, bg)
                rows.append((s["group"], s["text"], s["color"], painted, got, round(worstc, 2)))
                w = min(got if got else 99, worstc)
                if w < worst_here:
                    worst_here, worst_txt = w, "%s %r" % (s["group"], s["text"][:30])

            groups = {}
            for g, t, c, painted, got, worstc in rows:
                groups.setdefault(g, []).append(worstc)
            print("\n-- %s  brightest tile behind sheet: %s" % (vname, base))
            for r in sorted(rows, key=lambda r: r[5])[:6]:
                print("   %-14s %-46s %-22s painted=%s actual=%.2f worst=%.2f" %
                      (r[0], r[1][:46], r[2], r[3], r[4] or 0, r[5]))
            for g in sorted(groups):
                print("   group %-14s n=%2d  min worst-case %.2f" % (g, len(groups[g]), min(groups[g])))
            for g in ("warlog-body", "warlog-stamp", "warlog-gold", "warlog-battle",
                      "warlog-flavor", "warlog-comment", "legend", "heading", "button", "other"):
                if g in groups:
                    check("%s: %s >= 4.5:1 (worst case over brightest tile)" % (vname, g),
                          min(groups[g]) >= 4.5, "min %.2f" % min(groups[g]))
            actual_min = min((r[4] for r in rows if r[4]), default=99)
            check("%s: every measured element >= 4.5:1 against the pixels as painted" % vname,
                  actual_min >= 4.5, "min %.2f" % actual_min)
            print("   (all-element minimum worst case %.2f at %s)" % (worst_here, worst_txt))

            check("%s: no page scroll (width)" % vname, m["pageScrollW"] <= m["innerW"],
                  "%d > %d" % (m["pageScrollW"], m["innerW"]))
            check("%s: no page scroll (height)" % vname, m["pageScrollH"] <= m["innerH"],
                  "%d > %d" % (m["pageScrollH"], m["innerH"]))
            check("%s: every control >= 44x44" % vname, not m["small"], ", ".join(m["small"]))
            worst[vname] = (worst_here, base, m["sheetBg"], m["backdrop"])
            ctx.close()
        br.close()

    print("\nsummary:")
    for k, v in worst.items():
        print("  %-9s worst %.2f  brightest %s  sheetBg %s  backdrop %s" % (k, v[0], v[1], v[2], v[3]))
    print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
    if fails:
        for f in fails:
            print("  FAIL " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
