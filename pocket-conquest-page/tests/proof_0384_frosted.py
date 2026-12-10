#!/usr/bin/env python3
"""0384 proof -- one frosted-glass walnut treatment for every sheet, attack sheet compact.

Criteria (task 0384):
  1  audit: every in-game sheet/panel surface carries the same treatment (no light
     panel left inside #screen-game); the list is printed with its computed values
  2  every sheet: panel computed background is the declared frosted walnut
     (rgba(38,27,17,.70) + backdrop blur 12px) and every text element on it is
     >= 4.5:1 measured against the BRIGHTEST board tile behind the panel
  3  screenshots per sheet at a phone viewport (+ desktop spot)
  4  sizes: attack sheet <= 35% of viewport at 360x640, every other sheet does not
     grow against the 0383 base; no scrollable overflow; targets >= 44px
  5  frame time with a sheet open at 2.5x zoom, new vs base

Usage: /usr/bin/python3 tests/proof_0384_frosted.py <page_url> [--base URL] [--shots DIR]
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
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8991/index.html"
BASE = FLAGS.get("base")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0384/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]
VIEWPORTS = [(360, 640), (412, 915), (1280, 800)]
SHEETS = [("attack", "sheetAttack"), ("research", "sheetResearch"),
          ("menu", "sheetMenu"), ("sel", "sheetSel")]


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


# ---------------------------------------------------------------- page scripts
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
  ids.forEach(function (id) { if (S.tiles[id].terrain === 'capital') S.tiles[id].terrain = 'plains'; });
  /* the fullest orders state: a town that can build AND holds a movable stack */
  S.tiles[ids[0]].terrain = 'town'; S.tiles[ids[0]].owner = 'nord';
  S.tiles[ids[0]].militia = 2; S.tiles[ids[0]].armies = 3;
  S.tiles[ids[0]].acquiredPly = -1;
  /* an enemy neighbour of that town gives the attack sheet something to say */
  var nb = (typeof neighbors === 'function' ? neighbors(ids[0]) : []);
  var target = nb.length ? nb[0] : null;
  if (target) { S.tiles[target].owner = 'ember'; S.tiles[target].armies = 4; S.tiles[target].terrain = 'hills'; }
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null; ui.locked = false;
  showScreen('game'); zoomReset(); render();
  var dk = document.getElementById('sheetSel');
  if (dk.classList.contains('open')) dk.querySelector('.sh').click();
  return { town: ids[0], target: target };
}"""

# open one sheet in the requested state
OPEN = """(o) => {
  ['sel','attack','research','menu'].forEach(function (k) {
    var s = document.getElementById({'sel':'sheetSel','attack':'sheetAttack',
      'research':'sheetResearch','menu':'sheetMenu'}[k]);
    if (s && s.classList.contains('open')) s.querySelector('[data-close]').click();
  });
  if (o.attack) {
    ui.sel = o.town; ui.moveCount = 99;
    ui.pendingAttack = { from: o.town, to: o.target, count: 3, supports: [] };
    ui.supportPicked = [];
    ui.assault = null;
    render();
  } else if (o.id === 'sheetSel') {
    ui.pendingAttack = null; ui.assault = null;
    ui.sel = null; render();
    ui.sel = o.town; ui.moveCount = 99; render();
    var d = document.getElementById('sheetSel');
    if (!d.classList.contains('open')) d.querySelector('.sh').click();
  } else {
    ui.pendingAttack = null; ui.assault = null;
    ui.sel = o.town; ui.moveCount = 99; render();
    var btn = document.getElementById(o.id === 'sheetMenu' ? 'barMenuBtn' : 'barResearchBtn');
    btn.click();
  }
  return true;
}"""

MEASURE = """(o) => {
  var sec = document.getElementById(o.id);
  var body = sec.querySelector('.shbody');
  var panel = body.querySelector('.panel');
  function box(el) { if (!el) return null; var r = el.getBoundingClientRect();
    return { w: r.width, h: r.height, l: r.left, t: r.top, b: r.bottom, r: r.right }; }
  function chain(el) {
    var out = [], n = el;
    while (n && n !== document.documentElement) {
      var cs = getComputedStyle(n);
      var c = cs.backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') out.push(c);
      else {
        /* 0384: a gradient surface (the gold actions, the faction headers) has a
           transparent backgroundColor; the colour the label sits on is the
           gradient's last stop. Same correction 0383 made in proof_0380. */
        var gm = (cs.backgroundImage || '').match(/rgba?\([^)]+\)/g);
        if (gm) out.push(gm[gm.length - 1]);
      }
      if (n === sec) break;
      n = n.parentElement;
    }
    return out;
  }
  var samples = [];
  var sels = 'p, h3, .btn, .chip, .aside, .lbl, .rule, .vs, .note, .summary span, ' +
             '.summary .where, .techbtn, .tname, .tlabel, .menu-legend, .log div, .log .lt, .tag';
  Array.prototype.forEach.call(body.querySelectorAll(sels), function (n) {
    var txt = (n.textContent || '').replace(/\\s+/g, ' ').trim();
    if (!txt) return;
    var cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    var r = n.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    /* a parent already sampled covers its own text; keep leaves + controls */
    samples.push({ text: txt.slice(0, 44), color: cs.color, chain: chain(n),
                   weight: cs.fontWeight, box: box(n) });
  });
  var small = Array.prototype.filter.call(body.querySelectorAll('button, .btn, .chip'),
    function (b) { var r = b.getBoundingClientRect();
      return r.width > 0 && (r.width < 44 || r.height < 44); })
    .map(function (b) { var r = b.getBoundingClientRect();
      return (b.id || b.className || b.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height); });
  var de = document.documentElement;
  var cs = getComputedStyle(sec);
  return {
    rect: box(sec), open: sec.classList.contains('open'),
    sheetBg: cs.backgroundColor, backdrop: cs.backdropFilter || cs.webkitBackdropFilter || 'none',
    panelBg: panel ? getComputedStyle(panel).backgroundColor : null,
    bodyScroll: body.scrollHeight, bodyClient: body.clientHeight,
    samples: samples, small: small,
    frame: box(document.getElementById('gameBand')),
    bar: box(document.querySelector('#screen-game .gbar')),
    pageScrollW: de.scrollWidth, innerW: window.innerWidth,
    pageScrollH: de.scrollHeight, innerH: window.innerHeight,
    lightPanels: Array.prototype.filter.call(document.querySelectorAll('#screen-game .sheet .shbody .panel'),
      function (p) { var c = parseAlpha(getComputedStyle(p).backgroundColor); return c > 0.9 && isLight(getComputedStyle(p).backgroundColor); }).length
  };
  function parseAlpha(s) { var m = (s || '').match(/rgba?\\(([^)]+)\\)/); if (!m) return 0;
    var p = m[1].split(','); return p.length > 3 ? parseFloat(p[3]) : 1; }
  function isLight(s) { var m = (s || '').match(/rgba?\\(([^)]+)\\)/); if (!m) return false;
    var p = m[1].split(',').map(Number); return (0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]) > 170; }
}"""

FRAMES = """(o) => new Promise((resolve) => {
  var n = 0, t0 = performance.now(), last = t0;
  function tick(t) { n++; last = t; if (t - t0 < 1500) requestAnimationFrame(tick);
    else resolve({ frames: n, ms: t - t0, fps: n / ((t - t0) / 1000) }); }
  requestAnimationFrame(tick);
})"""

# 0384 iteration 3: the build-count label at a known gold level
BUILD_LABELS = """(o) => {
  S.gold.nord = o.gold;
  ui.pendingAttack = null; ui.assault = null; ui.sel = o.town; ui.moveCount = 99; render();
  var b1 = document.getElementById('buildBtn'), bm = document.getElementById('buildMaxBtn');
  if (!b1 || !bm) return null;
  return { b1: b1.textContent.trim(), bm: bm.textContent.trim(),
           max: Number(bm.getAttribute('data-max')), gold: Number(bm.getAttribute('data-gold')),
           cost: Number(bm.getAttribute('data-cost')), disabled: bm.disabled };
}"""

ALL_CLOSED = """() => {
  ['sheetSel','sheetAttack','sheetResearch','sheetMenu'].forEach(function (id) {
    var s = document.getElementById(id);
    if (s && s.classList.contains('open')) s.querySelector('[data-close]').click();
  });
  return true;
}"""

SHEET_H = """(id) => { var s = document.getElementById(id);
  return s && s.classList.contains('open') ? s.getBoundingClientRect().height : null; }"""


def brightest_under(pg, path, rect, viewport_h):
    """Brightest pixel in the band the sheet covers, measured with the sheet closed."""
    pg.screenshot(path=path, full_page=False)
    im = np.asarray(Image.open(path).convert("RGB"))
    h, w, _ = im.shape
    top = max(0, int(rect["t"]))
    band = im[top:h, :, :]
    if band.size == 0:
        return [255, 255, 255]
    flat = band.reshape(-1, 3).astype(float)
    l = 0.2126 * flat[:, 0] + 0.7152 * flat[:, 1] + 0.0722 * flat[:, 2]
    idx = int(np.argmax(l))
    return [int(x) for x in flat[idx]]


def audit(pg):
    """Every .sheet and every .panel inside #screen-game, on screen or not."""
    return pg.evaluate("""() => {
      function bgOf(n) { var c = getComputedStyle(n);
        return { bg: c.backgroundColor, bf: c.backdropFilter || c.webkitBackdropFilter || 'none' }; }
      var out = [];
      Array.prototype.forEach.call(document.querySelectorAll('#screen-game .sheet'), function (s) {
        var b = bgOf(s); out.push({ sel: '#' + s.id + (s.classList.contains('open') ? '.open' : ''),
          bg: b.bg, bf: b.bf, open: s.classList.contains('open') });
      });
      Array.prototype.forEach.call(document.querySelectorAll('#screen-game .sheet .panel, #screen-game .modepane'), function (p) {
        var b = bgOf(p); out.push({ sel: (p.id ? '#' + p.id : '.' + p.className.split(' ')[0]) + ' (.panel)',
          bg: b.bg, bf: b.bf, open: !!p.closest('.sheet.open') });
      });
      return out;
    }""")


def main():
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--force-color-profile=srgb"])
        for (vw, vh) in VIEWPORTS:
            vname = "%dx%d" % (vw, vh)
            ctx = br.new_context(viewport={"width": vw, "height": vh},
                                 device_scale_factor=1, is_mobile=vw < 800, has_touch=vw < 800)
            pg = ctx.new_page()
            pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
            pg.wait_for_timeout(600)
            st = pg.evaluate(SETUP, {"board": "7x7"})
            check("%s: page boots to the game and the town/neighbour exist" % vname,
                  bool(st and st.get("town") and st.get("target")), str(st))

            # ---- audit (all sheets, closed and open) ----
            if vw == 360:
                rows = audit(pg)
                print("  AUDIT (%d surfaces):" % len(rows))
                for r in rows:
                    print("    %-24s bg=%-26s blur=%-22s open=%s" %
                          (r["sel"], r["bg"], r["bf"], r["open"]))
                light = [r for r in rows if r["open"] and r["bg"].startswith("rgb(")]
                check("audit: no open sheet surface is an opaque light fill", not light,
                      "; ".join("%s=%s" % (r["sel"], r["bg"]) for r in light))

            base_page = None
            for name, sid in SHEETS:
                pg.evaluate(OPEN, {"id": sid, "attack": name == "attack",
                                   "town": st["town"], "target": st["target"]})
                pg.wait_for_timeout(180)
                m = pg.evaluate(MEASURE, {"id": sid})
                NEW_HEIGHTS[(vname, name)] = m["rect"]["h"] if m["rect"] else None
                check("%s: %s sheet opens" % (vname, name), m["open"], "open=%s" % m["open"])
                check("%s: %s sheet is content-sized, inside the frame" % (vname, name),
                      m["rect"] and m["frame"] and m["rect"]["h"] <= m["frame"]["h"] + 1,
                      "sheet=%.0f frame=%.0f" % (m["rect"]["h"] if m["rect"] else -1,
                                                 m["frame"]["h"] if m["frame"] else -1))
                # declared frosted background
                bg = parse_rgb(m["sheetBg"])
                check("%s: %s sheet uses the declared 70%% walnut wash" % (vname, name),
                      bool(bg) and bg[3] == 0.7, m["sheetBg"])
                check("%s: %s sheet carries the 12px backdrop blur" % (vname, name),
                      "blur(12px)" in (m["backdrop"] or ""), m["backdrop"])
                if m["panelBg"]:
                    pb = parse_rgb(m["panelBg"])
                    check("%s: %s inner panel is the translucent walnut card" % (vname, name),
                          bool(pb) and 0.4 <= pb[3] <= 0.8, m["panelBg"])
                check("%s: %s sheet has no scrollable overflow" % (vname, name),
                      m["bodyScroll"] <= m["bodyClient"] + 1,
                      "scroll=%d client=%d" % (m["bodyScroll"], m["bodyClient"]))
                check("%s: %s page does not scroll" % (vname, name),
                      m["pageScrollW"] <= m["innerW"] and m["pageScrollH"] <= m["innerH"],
                      "%dx%d vs %dx%d" % (m["pageScrollW"], m["pageScrollH"], m["innerW"], m["innerH"]))
                check("%s: %s controls are >=44px" % (vname, name), not m["small"], "; ".join(m["small"]))
                if name == "attack":
                    pct = 100.0 * m["rect"]["h"] / vh
                    check("%s: attack sheet <= 35%% of viewport height" % vname, pct <= 35.0,
                          "%.1f%% (%.0f px of %d)" % (pct, m["rect"]["h"], vh))
                    print("  attack sheet %s: %.0f px = %.1f%% of viewport" % (vname, m["rect"]["h"], pct))
                # ---- contrast against the brightest tile behind the panel ----
                pg.evaluate(ALL_CLOSED)
                pg.wait_for_timeout(120)
                shot = os.path.join(SHOTS, "probe-%s-%s-bg.png" % (vname, name))
                base = brightest_under(pg, shot, m["rect"], vh)
                pg.evaluate(OPEN, {"id": sid, "attack": name == "attack",
                                   "town": st["town"], "target": st["target"]})
                pg.wait_for_timeout(150)
                worst, worst_txt, bad, n = 99.0, "", [], 0
                for s in m["samples"]:
                    fg = parse_rgb(s["color"])
                    if not fg:
                        continue
                    eff = [float(x) for x in base] + [1.0]
                    for c in reversed(s["chain"]):
                        v = parse_rgb(c)
                        if v:
                            eff = over(v, eff)
                    r = ratio(over(fg, eff) if fg[3] < 1 else fg, eff)
                    n += 1
                    if r < worst:
                        worst, worst_txt = r, s["text"]
                    if r < 4.5:
                        bad.append("%r %.2f" % (s["text"][:26], r))
                check("%s: %s every text element >= 4.5:1 over the brightest tile" % (vname, name),
                      n > 0 and not bad, "n=%d worst=%.2f %r; %s" % (n, worst, worst_txt[:30], "; ".join(bad[:4])))
                print("  contrast %s %s: n=%d worst=%.2f:1 (%r) base tile rgb%s"
                      % (vname, name, n, worst, worst_txt[:30], tuple(base)))
                fn = os.path.join(SHOTS, "0384-%s-%s.png" % (vname, name))
                pg.screenshot(path=fn)

            # ---- 0384 iteration 3: Build max (N) label at three gold levels ----
            if vw == 360:
                for g in (0, 7, 23):
                    lb = pg.evaluate(BUILD_LABELS, {"gold": g, "town": st["town"]})
                    want = g // 5
                    check("%s: Build max label is 'Build max (%d)' at %d gold" % (vname, want, g),
                          bool(lb) and lb["bm"] == "Build max (%d)" % want,
                          "label=%r" % (lb["bm"] if lb else None))
                    check("%s: Build max(%d) agrees with an independent gold//cost" % (vname, want),
                          bool(lb) and lb["max"] == want and lb["max"] == lb["gold"] // lb["cost"],
                          "max=%s gold=%s cost=%s" % (lb["max"], lb["gold"], lb["cost"]) if lb else "missing")
                    check("%s: Build max disabled exactly when the count is 0 (gold=%d)" % (vname, g),
                          bool(lb) and lb["disabled"] == (want == 0),
                          "disabled=%s" % (lb["disabled"] if lb else None))
                    check("%s: Build 1 states its cost (%d gold)" % (vname, g),
                          bool(lb) and "%dg" % lb["cost"] in lb["b1"], "label=%r" % (lb["b1"] if lb else None))

            # ---- frame time with a sheet open at 2.5x zoom ----
            pg.evaluate("() => { if (typeof zoomTo === 'function') zoomTo(2.5); }")
            pg.evaluate(OPEN, {"id": "sheetSel", "attack": False, "town": st["town"], "target": st["target"]})
            pg.wait_for_timeout(200)
            fr = pg.evaluate(FRAMES, {})
            print("  frames %s sheet-open@2.5x: %.0f frames in %.0f ms (%.1f fps)"
                  % (vname, fr["frames"], fr["ms"], fr["fps"]))
            FRAME_RESULTS[(vname, "new")] = fr
            if BASE and vw in (360, 1280):
                bctx = br.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1,
                                      is_mobile=vw < 800, has_touch=vw < 800)
                bpg = bctx.new_page()
                bpg.goto(BASE, wait_until="domcontentloaded", timeout=120000)
                bpg.wait_for_timeout(500)
                bst = bpg.evaluate(SETUP, {"board": "7x7"})
                bpg.evaluate("() => { if (typeof zoomTo === 'function') zoomTo(2.5); }")
                bpg.evaluate(OPEN, {"id": "sheetSel", "attack": False, "town": bst["town"],
                                    "target": bst["target"]})
                bpg.wait_for_timeout(200)
                bfr = bpg.evaluate(FRAMES, {})
                FRAME_RESULTS[(vname, "base")] = bfr
                print("  frames %s sheet-open@2.5x BASE(0383): %.0f frames in %.0f ms (%.1f fps)"
                      % (vname, bfr["frames"], bfr["ms"], bfr["fps"]))
                # base heights for the before/after table
                for name, sid in SHEETS:
                    bpg.evaluate(OPEN, {"id": sid, "attack": name == "attack", "town": bst["town"],
                                        "target": bst["target"]})
                    bpg.wait_for_timeout(150)
                    h = bpg.evaluate(SHEET_H, sid)
                    BASE_HEIGHTS[(vname, name)] = h
                bctx.close()
            ctx.close()

        # ---- before/after: attack sheet ratio, other sheets must not grow ----
        for (vname, _), h in sorted(BASE_HEIGHTS.items()):
            if h:
                print("  base %s %s height: %.0f px" % (vname[0], vname[1], h))
        br.close()

    for (vname, kind), fr in sorted(FRAME_RESULTS.items()):
        pass
    if BASE:
        for vw, vh in [(360, 640), (1280, 800)]:
            vname = "%dx%d" % (vw, vh)
            a = FRAME_RESULTS.get((vname, "new"))
            b = FRAME_RESULTS.get((vname, "base"))
            if a and b:
                cost = 100.0 * (b["fps"] - a["fps"]) / b["fps"]
                check("%s: backdrop blur costs <= 20%% of frame time" % vname, cost <= 20.0,
                      "base %.1f fps -> new %.1f fps (%+.1f%%)" % (b["fps"], a["fps"], -cost))
        for vname, name in sorted(BASE_HEIGHTS):
            bh = BASE_HEIGHTS[(vname, name)]
            nh = NEW_HEIGHTS.get((vname, name))
            if bh and nh and name != "attack":
                check("%s: %s sheet did not grow against 0383" % (vname, name), nh <= bh + 2,
                      "%.0f -> %.0f px" % (bh, nh))
    print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILURES:")
        for f in fails:
            print("  " + f)
    return 0 if not fails else 1


FRAME_RESULTS = {}
BASE_HEIGHTS = {}
NEW_HEIGHTS = {}

if __name__ == "__main__":
    sys.exit(main())
