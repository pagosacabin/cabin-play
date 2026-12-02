#!/usr/bin/env python3
"""0327 proof -- product version 0.8: display, wording, no behaviour change.

  C1 "Pocket Conquest 0.8" is rendered on the How-to-Play (About/docs) screen,
     in quiet small type, legible in both colour schemes; the tab title carries
     the product version too.
  C2 No player-facing page text presents v1.0/v1.1 as the product version --
     scanned on every screen, with the SAME scan run against the base page as a
     negative control (it must find them there, or the scan is vacuous).
  C3 No layout shift from the change at 320/390/480 px: no horizontal overflow,
     and the screen head / docs panel geometry is unchanged against the base.
  C4 Share codes issued before this change still decode: a code produced by the
     BASE page's own encoder is decoded by the branch page -- both the PC3 (7x7)
     and the legacy PC1 (6x5) forms -- and the decoded state matches; the branch
     re-encodes the same code byte-for-byte. A pre-0327 code stored as a save
     resumes from the Continue button.
  C5 The bridge prompt stays inside its 4000-char budget (measured before/after).
  C6 No JS page errors.

Usage: /usr/bin/python3 proof_0327.py [branch_url] [base_url]
Exit 0 only when every check passes.
"""
import io
import sys

from PIL import Image, ImageStat
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8997/pocket-conquest-page/index.html"
BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8995/pocket-conquest-page/index.html"

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def luminance(rgb):
    def f(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ink_contrast(page, selector):
    """Contrast between the glyphs and the backdrop inside the element's own box.

    The text pixels are the extreme tail of the luminance histogram (2nd or 98th
    percentile depending on scheme); the backdrop is the opposite tail. This is
    the same p2/p98 method 0313/0326's harnesses used, so it measures rendered
    pixels rather than a computed style pair.
    """
    el = page.query_selector(selector)
    png = el.screenshot()
    im = Image.open(io.BytesIO(png)).convert("RGB")
    px = list(im.getdata())
    lums = sorted(luminance(p) for p in px)
    lo, hi = lums[int(len(lums) * 0.02)], lums[int(len(lums) * 0.98)]
    return (hi + 0.05) / (lo + 0.05)


def visible_screen_text(page):
    return page.evaluate(
        """() => { const s = [...document.querySelectorAll('section.screen')]
                    .find(x => !x.classList.contains('hidden'));
                   return s ? s.innerText : ''; }"""
    )


def open_page(pw, url):
    b = pw.chromium.launch()
    p = b.new_page()
    errs = []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)
    p.goto(url)
    p.wait_for_timeout(500)
    return b, p, errs


def goto(page, route):
    page.evaluate("(r) => { showScreen(r); }", route)
    page.wait_for_timeout(250)


with sync_playwright() as pw:
    # ---------------------------------------------------------------- C1
    print("== C1. the product version is displayed, quiet, and legible both schemes")
    for scheme in ("light", "dark"):
        b = pw.chromium.launch()
        p = b.new_page(color_scheme=scheme)
        p.goto(URL)
        p.wait_for_timeout(400)
        goto(p, "docs")
        info = p.evaluate(
            """() => { const sub = document.querySelector('#screen-docs .sub');
                 const st = getComputedStyle(sub);
                 const r = sub.getBoundingClientRect();
                 return { text: sub.innerText, fs: parseFloat(st.fontSize),
                          color: st.color, w: r.width, h: r.height,
                          vis: !!(sub.offsetParent || r.width),
                          title: document.title }; }"""
        )
        check("docs screen shows 'Pocket Conquest 0.8' (%s)" % scheme,
              "Pocket Conquest 0.8" in info["text"], info["text"][:60])
        check("version line is rendered, not hidden (%s)" % scheme, info["vis"] and info["h"] > 0,
              "%sx%s" % (round(info["w"]), round(info["h"])))
        check("version line is quiet small type (%s, %.2frem)" % (scheme, info["fs"]),
              info["fs"] <= 16.0)
        ratio = ink_contrast(p, "#screen-docs .sub")
        check("version line legible (%s, %.2f:1 >= 4.5:1)" % (scheme, ratio), ratio >= 4.5)
        if scheme == "light":
            check("tab title carries the product version, not a ruleset label",
                  info["title"] == "Pocket Conquest 0.8", info["title"])
        b.close()

    # ---------------------------------------------------------------- C2
    print("== C2. no player-facing text presents v1.0/v1.1 as the product version")
    SCAN = """() => { const s = [...document.querySelectorAll('section.screen')]
                        .find(x => !x.classList.contains('hidden'));
                     const t = (s ? s.innerText : '') + '\\n' + document.title;
                     return (t.match(/v1\\.[01]|Version\\s+1\\.1/gi) || []); }"""

    b_branch, page, errs = open_page(pw, URL)
    hits = {}

    def scan_route(route, label):
        goto(page, route)
        found = page.evaluate(SCAN)
        hits[label] = found
        return found

    for route, label in (("intro", "title screen"), ("play", "play screen"),
                         ("settings", "settings screen"), ("docs", "How to Play")):
        found = scan_route(route, label)
        check("no version-as-product wording on the %s" % label, found == [], str(found))

    goto(page, "play")
    page.click("[data-mode=computer]")
    page.wait_for_timeout(700)
    game_txt = visible_screen_text(page)
    found = page.evaluate(SCAN)
    hits["game screen"] = found
    check("no version-as-product wording on the game screen", found == [], str(found))
    check("game screen header names the board size", "7×7 game" in game_txt)

    # Negative control: the same scan against the base page MUST find the old text,
    # otherwise the check proves nothing.
    b_base, pbase, _errs_b = open_page(pw, BASE)
    base_hits = {}
    for route, label in (("intro", "title screen"), ("play", "play screen"),
                         ("settings", "settings screen"), ("docs", "How to Play")):
        goto(pbase, route)
        base_hits[label] = pbase.evaluate(SCAN)
    goto(pbase, "play")
    pbase.click("[data-mode=computer]")
    pbase.wait_for_timeout(600)
    base_hits["game screen"] = pbase.evaluate(SCAN)
    print("   base-page scan (negative control): " +
          "; ".join("%s=%d" % (k, len(v)) for k, v in base_hits.items()))
    check("negative control: the same scan finds version wording on the base page",
          sum(len(v) for v in base_hits.values()) > 0)

    # ---------------------------------------------------------------- C3
    print("== C3. no layout shift at 320/390/480 px")
    GEOM = """() => { const q = (s) => { const e = document.querySelector(s);
                       const r = e.getBoundingClientRect();
                       return { top: +r.top.toFixed(1), h: +r.height.toFixed(1),
                                w: +r.width.toFixed(1) }; };
                 const de = document.documentElement;
                 return { h1: q('#screen-docs h1'), sub: q('#screen-docs .sub'),
                          panel: q('#screen-docs .panel.docs'),
                          overflow: de.scrollWidth - de.clientWidth }; }"""
    for width in (320, 390, 480):
        page.set_viewport_size({"width": width, "height": 800})
        goto(page, "docs")
        gb = page.evaluate(GEOM)
        pbase.set_viewport_size({"width": width, "height": 800})
        goto(pbase, "docs")
        g0 = pbase.evaluate(GEOM)
        check("no horizontal overflow at %d px (branch %d, base %d)"
              % (width, gb["overflow"], g0["overflow"]),
              gb["overflow"] <= 0)
        check("title and version line sit where they did at %d px" % width,
              abs(gb["h1"]["top"] - g0["h1"]["top"]) < 1 and abs(gb["sub"]["top"] - g0["sub"]["top"]) < 1)
        check("the docs panel starts at the same y at %d px" % width,
              abs(gb["panel"]["top"] - g0["panel"]["top"]) < 1,
              "branch %.1f base %.1f" % (gb["panel"]["top"], g0["panel"]["top"]))
        print("   %d px panel height: branch %.1f, base %.1f (delta %+.1f)"
              % (width, gb["panel"]["h"], g0["panel"]["h"], gb["panel"]["h"] - g0["panel"]["h"]))
    page.set_viewport_size({"width": 390, "height": 800})
    pbase.set_viewport_size({"width": 390, "height": 800})

    # ---------------------------------------------------------------- C4
    print("== C4. pre-0327 share codes still decode (base encoder -> branch decoder)")
    MAKE = """() => {
      // Build a deterministic in-progress 7x7 game on the PAGE'S OWN code path.
      S = newState(fixedLayout(V11_SHAPE));
      S.turn = 'nord'; S.ply = 4; S.winner = null; S.log = []; S.arch = null;
      S.gold.nord = 17; S.gold.ember = 9;
      doMove('nord', Object.keys(S.tiles).filter(function (id) {
        return S.tiles[id].capitalSide === 'nord'; })[0],
        Object.keys(S.tiles).filter(function (id) {
          return S.tiles[id].owner === 'nord' && S.tiles[id].armies > 0;
        })[1] || 'A2', 1, null);
      var code = encodeState();
      var st = decodeState(code);
      return { code: code, prefix: code.slice(0, 4), cols: boardShape().cols,
               rows: boardShape().rows, ply: st.ply, turn: st.turn,
               gold: st.gold, tiles: Object.keys(st.tiles).length,
               fog: st.fog ? st.fog.nord.length + '/' + st.fog.ember.length : 'none' };
    }"""

    make_legacy = """() => {
      S = newState(fixedLayout(V10_SHAPE));
      S.fog = null; S.turn = 'nord'; S.ply = 2; S.winner = null; S.log = [];
      S.techs = { nord: [], ember: [] }; S.researchedPly = { nord: 0, ember: 0 };
      Object.keys(S.tiles).forEach(function (id) {
        S.tiles[id].owner = null; S.tiles[id].armies = 0; S.tiles[id].immobile = 0;
        S.tiles[id].spent = 0; S.tiles[id].militia = 0; S.tiles[id].barbarians = 0; });
      S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 3;
      doMove('nord', 'A1', 'A2', 1, null);
      var code = encodeState();
      var st = decodeState(code);
      return { code: code, prefix: code.slice(0, 4), cols: boardShape().cols,
               rows: boardShape().rows, ply: st.ply,
               a1: st.tiles['A1'].armies, a1spent: st.tiles['A1'].spent,
               a2: st.tiles['A2'].armies, a2spent: st.tiles['A2'].spent };
    }"""

    goto(pbase, "game")
    old7 = pbase.evaluate(MAKE)
    old6 = pbase.evaluate(make_legacy)
    print("   base produced %s code (%s chars, %dx%d) and a legacy %s code"
          % (old7["prefix"], len(old7["code"]), old7["cols"], old7["rows"], old6["prefix"]))
    check("base page issues a PC3 7x7 code", old7["prefix"] == "PC3." and old7["cols"] == 7)
    check("base page issues a legacy PC1 6x5 code", old6["prefix"] == "PC1." and old6["cols"] == 6)

    goto(page, "game")
    page.evaluate("(c) => { window.__old7 = c; }", old7["code"])
    rt7 = page.evaluate("""() => { var st = decodeState(window.__old7);
        return { cols: boardShape().cols, rows: boardShape().rows, ply: st.ply,
                 turn: st.turn, gold: st.gold, tiles: Object.keys(st.tiles).length,
                 fog: st.fog ? st.fog.nord.length + '/' + st.fog.ember.length : 'none' }; }""")
    check("the pre-0327 7x7 code decodes on the branch to the same game",
          rt7["cols"] == old7["cols"] and rt7["rows"] == old7["rows"]
          and rt7["ply"] == old7["ply"] and rt7["turn"] == old7["turn"]
          and rt7["gold"] == old7["gold"] and rt7["tiles"] == old7["tiles"]
          and rt7["fog"] == old7["fog"],
          "%s vs %s" % (rt7, old7))
    same = page.evaluate("""() => { S = decodeState(window.__old7); return encodeState(); }""")
    check("the branch re-encodes the same game to the identical code", same == old7["code"])

    # The legacy PC1 path: the bar is "decodes exactly as the base build decoded
    # it", so the same code is decoded on BOTH revisions and the states compared.
    # (The PC1 decoder infers a board shape from the tile set and, on a fresh page,
    # can infer 7x7 for a 6x5 code -- a PRE-EXISTING quirk, identical before this
    # change; it is reported in the reply, not fixed here, because 0327 is a
    # display/wording-only task.)
    # NOTE: read the shape off the DECODED state, not boardShape(), which reads the
    # live global S and reports the page's current 7x7 game instead (Copilot caught
    # this in review; the earlier version of this check was measuring the wrong
    # object).
    LEG_DECODE = """() => { var st = decodeState(window.__old6);
        var sh = st.layout && st.layout.shape ? st.layout.shape : shapeFromTiles(st.tiles);
        return { cols: sh.cols, rows: sh.rows, tileShape: shapeFromTiles(st.tiles),
                 ply: st.ply, turn: st.turn, tiles: Object.keys(st.tiles).length,
                 a1: st.tiles['A1'].armies, a1spent: st.tiles['A1'].spent,
                 a2: st.tiles['A2'].armies, a2spent: st.tiles['A2'].spent }; }"""
    # The PC1 decoder is state-sensitive on a page that has already loaded a 7x7
    # game, so both revisions are decoded from the same COLD state (a fresh page).
    b_fresh, p_fresh, _e2 = open_page(pw, URL)
    p_fresh.evaluate("(c) => { window.__old6 = c; }", old6["code"])
    rt6 = p_fresh.evaluate(LEG_DECODE)
    b_fresh.close()
    b_fresh2, p_fresh2, _e3 = open_page(pw, BASE)
    p_fresh2.evaluate("(c) => { window.__old6 = c; }", old6["code"])
    rt6_base = p_fresh2.evaluate(LEG_DECODE)
    b_fresh2.close()
    print("   legacy decode: branch %s / base %s" % (rt6, rt6_base))
    check("the pre-0327 legacy 6x5 code decodes exactly as the base build decodes it",
          rt6 == rt6_base, "%s vs %s" % (rt6, rt6_base))
    check("the legacy code still carries its split move counts (A1 fresh 2, A2 spent 1)",
          rt6["a1"] == old6["a1"] == 2 and rt6["a1spent"] == old6["a1spent"] == 0
          and rt6["a2"] == old6["a2"] == 1 and rt6["a2spent"] == old6["a2spent"] == 1,
          str(rt6))
    check("the pre-0327 legacy code still describes a 6x5 board",
          rt6["cols"] == 6 and rt6["rows"] == 5, "%sx%s" % (rt6["cols"], rt6["rows"]))

    # The header must name the board in play: a resumed 6x5 game is not a 7x7 one.
    # (Copilot review pass 1, finding 1: the label was hardcoded.)
    VERLINE = """(c) => { S = decodeState(c); showScreen('game'); render();
        return document.getElementById('verLine').innerText; }"""
    v6 = page.evaluate(VERLINE, old6["code"])
    v7 = page.evaluate(VERLINE, old7["code"])
    print("   verLine 6x5: %s" % v6)
    print("   verLine 7x7: %s" % v7)
    check("the game header names a 6x5 board for a loaded 6x5 game",
          "6×5 game" in v6 and "7×7" not in v6, v6)
    check("the game header names a 7x7 board for a loaded 7x7 game",
          "7×7 game" in v7 and "6×5" not in v7, v7)

    # A pre-0327 code stored as the save must resume from Continue on the branch.
    page.evaluate("""(c) => { localStorage.setItem('pc-save-v1', c); }""", old7["code"])
    page.reload()
    page.wait_for_timeout(500)
    cont = page.evaluate("""() => { var b = document.getElementById('introContinueBtn');
        return { present: !!b, shown: b && !b.classList.contains('hidden'),
                 label: b ? b.innerText : '' }; }""")
    check("a pre-0327 save lights up Continue", cont["present"] and cont["shown"], str(cont))
    page.evaluate("() => { document.getElementById('introContinueBtn').click(); }")
    page.wait_for_timeout(600)
    resumed = page.evaluate("""() => ({ screen: [...document.querySelectorAll('section.screen')]
        .filter(s => !s.classList.contains('hidden')).map(s => s.id).join(','),
        ply: S.ply, cols: boardShape().cols, gold: S.gold } )""")
    check("Continue resumes the pre-0327 game on the branch",
          resumed["screen"] == "screen-game" and resumed["ply"] == old7["ply"]
          and resumed["cols"] == 7 and resumed["gold"] == old7["gold"], str(resumed))
    page.evaluate("() => { localStorage.removeItem('pc-save-v1'); }")

    # ---------------------------------------------------------------- C5
    print("== C5. the bridge prompt stays inside 4000 chars")
    src = open("/home/astroboy/wt/0327/pocket-conquest-page/index.html", encoding="utf-8").read()
    base_src = open("/home/astroboy/wt/0326/pocket-conquest-page/index.html", encoding="utf-8").read()

    def rules_literal(text):
        marker = 'rules: "'
        i = text.find(marker + "Nordhold moves first")
        j = i + len(marker) + 1
        while True:
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == '"':
                break
            j += 1
        return text[i + len(marker):j]

    new_rules = rules_literal(src)
    old_rules = rules_literal(base_src)
    print("   prompt chars: before %d, after %d" % (len(old_rules), len(new_rules)))
    check("the bridge prompt is <= 4000 chars after the wording change",
          len(new_rules) <= 4000, "%d" % len(new_rules))
    check("the prompt's rule content is otherwise untouched (only the two version phrases moved)",
          old_rules.replace("in v1.1 Emberhold", "in the 7x7 game Emberhold")
                   .replace("(2-3 in a v1.0 6x5 game)", "(2-3 in the 6x5 game)") == new_rules)

    # ---------------------------------------------------------------- C6
    print("== C6. no page errors while all of that ran")
    check("no JS errors on the branch page", errs == [], str(errs[:3]))

    b_branch.close()
    b_base.close()

print()
print("RESULT:", "ALL PASS" if not fails else "FAILURES: " + ", ".join(fails))
sys.exit(0 if not fails else 1)
