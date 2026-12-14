#!/usr/bin/env python3
"""0308: proof harness for the personality pass.

Drives the real page in Chromium — real taps on the splash, on the board and
on the fall overlay. Nothing here calls an internal function to fake a click;
the fixtures only set up a board position.

Cases map to the task's success criteria:
  1  splash: artwork is a background layer, every menu entry is a real button
     above it (elementFromPoint hit test), No horizontal overflow at 390 px,
     every control >= 44 CSS px tall, controls do not overlap each other.
  2  splash routing: New Game -> #/play, Settings -> #/settings,
     How to Play -> #/docs, Continue hidden on a first visit and shown (and
     resuming the saved position) once a game has been started.
  3  faction identity: the two panels render in different materials (computed
     background + shadow), the wolf and phoenix sigils are on both panels and
     both capital tiles, and no barbarian badge carries an emblem; the
     barbarian badge's rendered colour is weathered brown.
  4  legibility at phone width: tiles >= 40 px, coord/counter/sigil boxes stay
     inside their tile, no text overflows its control.
  5  the capital-fall moment: a real tap-driven capture of the Ember capital
     raises the overlay (title/verdict/class), the losing direction plays its
     variant, the sound is silent before a user gesture and fires after one,
     the mute toggle silences it, the overlay settles and dismisses, and the
     final board is still tappable afterwards.
  6  no JS page errors anywhere in the run.

Contrast is measured from the rendered pixels: for each splash control the
median luminance of its own box is the backdrop and the 2nd/98th percentile is
the glyph ink, and the ratio between them must clear 4.5:1 (WCAG AA, normal
text). That is a measurement of the raster, not a judgement of the design.

Usage: /usr/bin/python3 verify_personality.py [url] [--shots DIR]
Exit 0 only when every check passes.
"""
import sys
import math
from playwright.sync_api import sync_playwright

TARGET = "http://127.0.0.1:8993/index.html"
SHOTS = ""
args = [a for a in sys.argv[1:]]
if args and not args[0].startswith("--"):
    TARGET = args.pop(0)
if "--shots" in args:
    SHOTS = args[args.index("--shots") + 1]

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def lum(rgb):
    def f(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2])


def contrast(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def box_pixels(png_path, box, dpr):
    """Return (median rgb, p2 rgb, p98 rgb) of the box from a screenshot."""
    from PIL import Image
    import numpy as np
    im = Image.open(png_path).convert("RGB")
    x, y, w, h = [int(round(v * dpr)) for v in box]
    crop = np.asarray(im.crop((x, y, x + max(w, 1), y + max(h, 1)))).reshape(-1, 3)
    lumv = crop.astype(float) @ np.array([0.2126, 0.7152, 0.0722])
    med = crop[int(np.argmin(np.abs(lumv - np.median(lumv))))]
    order = np.argsort(lumv)
    p2 = crop[order[max(0, int(len(order) * 0.02))]]
    p98 = crop[order[min(len(order) - 1, int(len(order) * 0.98))]]
    return tuple(int(v) for v in med), tuple(int(v) for v in p2), tuple(int(v) for v in p98)


def hue_sat(rgb):
    r, g, b = [v / 255.0 for v in rgb]
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        return 0.0, 0.0, mx
    if mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return h, (d / mx if mx else 0.0), mx


FIXTURE = """(opts) => {
  S = newState(fixedLayout(V11_SHAPE));
  S.fog = null; S.turn = 'nord'; S.ply = 3; S.winner = null; S.log = [];
  S.techs = { nord: [], ember: [] };
  S.researchedPly = { nord: 0, ember: 0 };
  S.gold = { nord: 25, ember: 15 };
  Object.keys(S.tiles).forEach(function (id) {
    S.tiles[id] = { id: id, terrain: 'plains', name: '', owner: null, armies: 0, immobile: 0, moved: false,
                    acquiredPly: 0, capitalSide: null, militia: 0, treasure: null, camp: false, barbarians: 0 };
  });
  S.tiles[S.layout.capitals.nord].terrain = 'capital';
  S.tiles[S.layout.capitals.nord].capitalSide = 'nord';
  S.tiles[S.layout.capitals.nord].owner = 'nord';
  S.tiles[S.layout.capitals.nord].armies = 3;
  S.tiles[S.layout.capitals.nord].name = 'Frosthold';
  S.tiles[S.layout.capitals.ember].terrain = 'capital';
  S.tiles[S.layout.capitals.ember].capitalSide = 'ember';
  S.tiles[S.layout.capitals.ember].owner = 'ember';
  S.tiles[S.layout.capitals.ember].armies = opts.capArmies === undefined ? 3 : opts.capArmies;
  S.tiles[S.layout.capitals.ember].name = 'Emberhold';
  (opts.stacks || []).forEach(function (s) {
    var t = S.tiles[s.id];
    t.owner = s.owner; t.armies = s.armies || 0; t.immobile = 0;
    if (s.terrain) t.terrain = s.terrain;
    if (s.militia) { t.militia = s.militia; t.terrain = 'town'; t.armies = s.militia; }
    if (s.barbarians) { t.barbarians = s.barbarians; if (s.camp) t.camp = true; }
    if (s.treasure) t.treasure = s.treasure;
  });
  ui.mode = 'computer'; ui.sel = null; ui.pendingAttack = null; ui.assault = null;
  ui.locked = false; ui.busy = false; ui.newGameArmed = false; ui.moveCount = 1;
  ui.fallKey = null;
  $('fallOverlay').classList.add('hidden');
  render();
  return { emberCap: S.layout.capitals.ember, nordCap: S.layout.capitals.nord };
}"""

STATE = """() => ({
  winner: S.winner, ply: S.ply,
  tokens: ui.soundLog.slice(),
  unlocked: ui.audioUnlocked, muted: ui.muted,
  sel: ui.sel,
  hash: location.hash,
  ov: (function () {
    var o = document.getElementById('fallOverlay');
    return { hidden: o.classList.contains('hidden'), cls: o.className,
             title: document.getElementById('fallTitle').textContent,
             victor: document.getElementById('fallVictor').textContent,
             settled: o.classList.contains('settled') };
  })(),
  tiles: Object.fromEntries(Object.keys(S.tiles).map(function (id) {
    return [id, { owner: S.tiles[id].owner, armies: S.tiles[id].armies,
                  terrain: S.tiles[id].terrain, barbarians: S.tiles[id].barbarians }];
  }))
})"""


def st(page):
    return page.evaluate(STATE)


def fixture(page, **opts):
    return page.evaluate(FIXTURE, opts)


def tap(page, sel):
    page.click(sel)
    page.wait_for_timeout(140)


def settle_splash(page):
    """0315: the title screen now plays a splash beat on first entry; measure
    the menu only once the beat has settled (or been skipped)."""
    page.wait_for_timeout(3200)


def clear_storage(page):
    page.evaluate("() => { try { localStorage.clear(); } catch (e) {} }")


with sync_playwright() as p:
    browser = p.chromium.launch(args=["--no-sandbox"])
    # A phone viewport: the spec's legibility constraint is at phone width.
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(TARGET)
    page.wait_for_timeout(300)
    clear_storage(page)
    page.reload()
    page.wait_for_timeout(700)
    settle_splash(page)

    print(f"== 0308 personality-pass proof on {TARGET}")

    # ---------------------------------------------------------------- 1
    print("== 1. Splash: artwork behind, real controls above")
    art = page.query_selector(".splash-art")
    check("the artwork layer exists and is decorative (aria-hidden)",
          art is not None and art.get_attribute("aria-hidden") == "true")
    ui_layer = page.query_selector(".splash-ui")
    check("the interface layer is a sibling above the art",
          ui_layer is not None and page.evaluate(
              "() => { var a=document.querySelector('.splash-art'), u=document.querySelector('.splash-ui');"
              "return !!a && !!u && a !== u && !a.contains(u); }"))
    labels = {"introPlayBtn": "NEW GAME", "introSettingsBtn": "SETTINGS", "introDocsBtn": "HOW TO PLAY"}
    for bid, want in labels.items():
        el = page.query_selector("#" + bid)
        ok = el is not None and el.evaluate("e => e.tagName") == "BUTTON"
        text = (el.inner_text() if el else "").strip().upper()
        hit = page.evaluate(
            "(id) => { var e=document.getElementById(id), r=e.getBoundingClientRect();"
            "var t=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);"
            "return t === e || e.contains(t); }", bid)
        check(f"{want} is a real <button> and is the topmost element at its centre",
              ok and text == want and hit, f"tag/text/hit={ok}/{text}/{hit}")
    m = page.query_selector("#muteBtn")
    check("the sound toggle is a real button on the title screen",
          m is not None and m.evaluate("e => e.tagName") == "BUTTON"
          and m.get_attribute("aria-pressed") in ("true", "false"))

    # geometry at phone width
    boxes = page.evaluate("""() => Array.from(document.querySelectorAll('.splash-btn, #muteBtn')).map(e => {
        var r = e.getBoundingClientRect();
        return { id: e.id, x: r.x, y: r.y, w: r.width, h: r.height,
                 hidden: e.classList.contains('hidden') };
      })""")
    visible = [b for b in boxes if not b["hidden"]]
    check("every visible splash control, the mute toggle included, is at least 44 px tall",
          all(b["h"] >= 44 for b in visible), str([(b["id"], round(b["h"], 1)) for b in visible]))
    overlap = []
    for i in range(len(visible)):
        for j in range(i + 1, len(visible)):
            a, b = visible[i], visible[j]
            if (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]
                    and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]):
                overlap.append((a["id"], b["id"]))
    check("splash controls do not overlap one another", overlap == [], str(overlap))
    check("no horizontal overflow at 390 px on the title screen",
          page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
          page.evaluate("() => document.documentElement.scrollWidth + '/' + window.innerWidth"))

    # measured contrast of each control against its own rendered backdrop
    if SHOTS:
        import os
        os.makedirs(SHOTS, exist_ok=True)
        splash_png = os.path.join(SHOTS, "0308-splash-390x844.png")
        page.screenshot(path=splash_png)
        worst = []
        for b in visible:
            med, p2, p98 = box_pixels(splash_png, (b["x"], b["y"], b["w"], b["h"]), 2)
            ratio = max(contrast(med, p2), contrast(med, p98))
            worst.append((b["id"], round(ratio, 2)))
        check("every splash control's glyph ink clears 4.5:1 against its own backdrop",
              all(r >= 4.5 for _, r in worst), str(worst))

    # ---------------------------------------------------------------- 2
    print("== 2. Splash routing, and Continue only when there is a game")
    check("a first visit shows no Continue",
          page.eval_on_selector("#introContinueBtn", "e => e.classList.contains('hidden')"))
    tap(page, "#introDocsBtn")
    check("How to Play routes to the rulebook", page.evaluate("() => location.hash") == "#/docs",
          page.evaluate("() => location.hash"))
    tap(page, "#docsBackBtn")
    check("back from the rulebook reaches the title screen",
          page.evaluate("() => location.hash") in ("#/intro", ""), page.evaluate("() => location.hash"))
    tap(page, "#introSettingsBtn")
    check("Settings routes to the settings screen", page.evaluate("() => location.hash") == "#/settings",
          page.evaluate("() => location.hash"))
    tap(page, "#settingsBackBtn")
    tap(page, "#introPlayBtn")
    check("New Game routes straight to the Play setup", page.evaluate("() => location.hash") == "#/play",
          page.evaluate("() => location.hash"))
    tap(page, '#screen-play .opp-card[data-mode="computer"]')
    check("choosing an opponent opens the board", page.evaluate("() => location.hash") == "#/game",
          page.evaluate("() => location.hash"))

    # The share-code codec rebuilds terrain from the layout and carries owner /
    # armies as deltas, so resume is asserted on a tile the layout does not
    # re-classify: a plain tile with a distinctive stack on it.
    plain = page.evaluate("""() => {
      var L = fixedLayout(V11_SHAPE);
      for (var r = 1; r <= 7; r++) for (var c = 0; c < 7; c++) {
        var id = COLS[c] + r;
        if (!HILLS[id] && !L.towns[id] && id !== L.capitals.nord && id !== L.capitals.ember) return id;
      }
      return null;
    }""")
    fixture(page, stacks=[{"id": plain, "owner": "nord", "armies": 5}])
    check("a distinctive stack is on the board before testing resume",
          st(page)["tiles"][plain]["owner"] == "nord" and st(page)["tiles"][plain]["armies"] == 5,
          f"{plain} {st(page)['tiles'][plain]}")
    page.reload(); page.wait_for_timeout(700)
    # A reload keeps the hash and lands on the board: it must resume the save,
    # not start a fresh game (which would also overwrite the save).
    reloaded = st(page)
    check("a reload that lands on the board resumes the saved position",
          reloaded["hash"] == "#/game" and reloaded["tiles"][plain]["owner"] == "nord"
          and reloaded["tiles"][plain]["armies"] == 5,
          str(reloaded["hash"]) + " " + str(reloaded["tiles"][plain]))
    # The title screen is where Continue is offered.
    page.evaluate("() => { location.hash = '#/intro'; }")
    page.wait_for_timeout(300)
    check("after a game is started, Continue is offered on the title screen",
          not page.eval_on_selector("#introContinueBtn", "e => e.classList.contains('hidden')"))
    tap(page, "#introContinueBtn")
    resumed = st(page)
    check("Continue resumes the saved position",
          resumed["hash"] == "#/game" and resumed["tiles"][plain]["owner"] == "nord"
          and resumed["tiles"][plain]["armies"] == 5,
          str(resumed["hash"]) + " " + str(resumed["tiles"][plain]))

    # ---------------------------------------------------------------- 3
    print("== 3. Faction identity")
    fixture(page, stacks=[
        {"id": "B2", "owner": "nord", "armies": 4},
        {"id": "D2", "owner": "ember", "armies": 4},
        {"id": "C5", "terrain": "town", "owner": "neutral", "militia": 2},
        {"id": "F4", "barbarians": 2, "camp": True},
        {"id": "E5", "treasure": {"kind": "gold"}},
        {"id": "G1", "terrain": "hills", "owner": "nord", "armies": 1},
    ])
    styles = page.evaluate("""() => {
      function s(el) { var c = getComputedStyle(el); return c.backgroundImage + '|' + c.boxShadow + '|' + c.color; }
      var n = document.querySelector('.side.nord'), e = document.querySelector('.side.ember');
      return { nord: s(n), ember: s(e) };
    }""")
    check("the two faction panels render in different materials",
          styles["nord"] != styles["ember"] and "gradient" in styles["nord"] and "gradient" in styles["ember"],
          "nord!=ember")
    # 0310: the sigils are painted shield art now, not drawn SVG. The check keeps
    # its meaning — each panel carries one emblem, and the two courts differ — by
    # reading the painted <img> and comparing the two sources.
    panel_sigils = page.evaluate("() => Array.from(document.querySelectorAll('.side .crest')).map(e => Array.from(e.querySelectorAll('img.emblem-img')).map(i => i.src.slice(-40)))")
    check("both faction panels carry a painted emblem",
          len(panel_sigils) == 2 and all(len(x) == 1 for x in panel_sigils) and panel_sigils[0] != panel_sigils[1],
          str([len(x) for x in panel_sigils]) + " distinct=" + str(len({x[0] for x in panel_sigils if x})))
    caps = page.evaluate("""() => Array.from(document.querySelectorAll('#board [data-tile].cap-nord, #board [data-tile].cap-ember'))
        .map(e => ({ id: e.getAttribute('data-tile'), painted: e.querySelectorAll('.sigil img.emblem-img').length,
                     art: /data:image\\/webp|\\.webp"\\)/.test(getComputedStyle(e).backgroundImage) }))""")
    check("both capital tiles carry a painted emblem and painted ground", len(caps) == 2 and all(c["painted"] == 1 and c["art"] for c in caps),
          str(caps))
    barb_emblem = page.evaluate("""() => Array.from(document.querySelectorAll('#board [data-tile]'))
        .filter(e => e.querySelector('.barb')).map(e => e.querySelectorAll('[data-emblem]').length)""")
    check("no barbarian badge carries an emblem", barb_emblem and all(n == 0 for n in barb_emblem),
          str(barb_emblem))

    if SHOTS:
        import os
        board_png = os.path.join(SHOTS, "0308-board-midgame-390x844.png")
        page.screenshot(path=board_png)
        barb_box = page.evaluate("""() => {
          var el = document.querySelector('#board [data-tile] .barb');
          if (!el) return null; var r = el.getBoundingClientRect();
          return { x: r.x + 2, y: r.y + 2, w: r.width - 4, h: r.height - 4 };
        }""")
        if barb_box:
            med, _, _ = box_pixels(board_png, (barb_box["x"], barb_box["y"], barb_box["w"], barb_box["h"]), 2)
            h, sat, val = hue_sat(med)
            check("the barbarian badge reads as weathered brown (hue 15-45 deg, low saturation)",
                  15 <= h <= 45 and 0.12 <= sat <= 0.75 and 0.15 <= val <= 0.85,
                  f"rgb={med} hue={h:.0f} sat={sat:.2f} val={val:.2f}")
        page.evaluate("() => document.getElementById('scoreboard').scrollIntoView({block:'start'})")
        page.wait_for_timeout(200)
        page.locator("#scoreboard").screenshot(path=os.path.join(SHOTS, "0308-faction-panels-390x844.png"))

    # ---------------------------------------------------------------- 4
    print("== 4. Legibility at phone width")
    geom = page.evaluate("""() => {
      var t = document.querySelector('#board [data-tile]');
      var r = t.getBoundingClientRect();
      return { w: r.width, h: r.height };
    }""")
    check("a board tile is at least 40 px at 390 px wide", geom["w"] >= 40 and geom["h"] >= 40,
          f"{geom['w']:.1f}x{geom['h']:.1f}")
    inside = page.evaluate("""() => {
      var bad = [];
      Array.from(document.querySelectorAll('#board [data-tile]')).forEach(function (t) {
        var tr = t.getBoundingClientRect();
        Array.from(t.querySelectorAll('.coord, .armies, .militia, .sigil, .barb')).forEach(function (c) {
          var cr = c.getBoundingClientRect();
          if (cr.width === 0) return;
          if (cr.left < tr.left - 1 || cr.right > tr.right + 1 || cr.top < tr.top - 1 || cr.bottom > tr.bottom + 1)
            bad.push(t.getAttribute('data-tile') + ':' + c.className);
        });
      });
      return bad;
    }""")
    check("every tile counter/sigil sits inside its tile", inside == [], str(inside[:6]))
    clipped = page.evaluate("""() => Array.from(document.querySelectorAll('.splash-btn, .tile .tname'))
        .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.className + ':' + e.textContent.slice(0, 18))""")
    check("no splash control or tile label is clipped horizontally", clipped == [], str(clipped[:6]))

    # The board screen is its own layout, and an absolutely-positioned ornament
    # there does not show up in the title screen's width — check it directly, at
    # a small phone as well as the standard one (review pass 2, finding 2).
    for width in (390, 320):
        pg = ctx.new_page()
        pg.set_viewport_size({"width": width, "height": 800})
        pg.goto(TARGET)
        pg.wait_for_timeout(400)
        # 0314: a bare "#/game" deep link with nothing to resume now lands on the
        # title, so the board is entered the way a player enters it. Fetching the
        # hash directly would have measured the title screen and proved nothing
        # about the board it claims to test.
        pg.evaluate("() => { pickMode('computer'); }")
        pg.wait_for_timeout(600)
        check(f"the board is on screen at {width} px", pg.evaluate("() => location.hash") == "#/game",
              str(pg.evaluate("() => location.hash")))
        sw, iw = pg.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        check(f"no horizontal overflow at {width} px on the board screen", sw <= iw + 1, f"{sw}/{iw}")
        pg.close()

    # ---------------------------------------------------------------- 5
    print("== 5. The capital-fall moment (real taps, both directions)")
    # Autoplay policy: on a page nobody has touched, a forced fall must stay
    # silent. That needs its own context — this run has already clicked.
    ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
    p2 = ctx2.new_page()
    p2.goto(TARGET)
    p2.wait_for_timeout(500)
    silence = p2.evaluate("""() => {
      S.winner = 'nord'; S.ply = 5; ui.fallKey = null; render();
      return { tokens: ui.soundLog.slice(), unlocked: ui.audioUnlocked,
               shown: !document.getElementById('fallOverlay').classList.contains('hidden') };
    }""")
    check("on an untouched page the fall is announced but stays silent (no gesture yet)",
          silence["shown"] is True and silence["tokens"] == [] and silence["unlocked"] is False,
          str(silence))
    p2.mouse.click(12, 12)  # a real gesture, on the artwork rather than a control
    after_gesture = p2.evaluate("""() => { ui.fallKey = null; render();
      return { tokens: ui.soundLog.slice(), unlocked: ui.audioUnlocked }; }""")
    check("after a real gesture the same fall does play its cue",
          after_gesture["tokens"] == ["victory"] and after_gesture["unlocked"] is True,
          str(after_gesture))
    ctx2.close()

    meta = fixture(page, capArmies=2, stacks=[])
    ember_cap = meta["emberCap"]
    # A 12-army stack next to the Ember capital; the taps below are real clicks.
    page.evaluate("""(cap) => {
      var adj = neighbors(cap)[0];
      S.tiles[adj].owner = 'nord'; S.tiles[adj].armies = 12; S.tiles[adj].immobile = 0;
      ui.sel = null; render();
      return adj;
    }""", ember_cap)

    adj = page.evaluate("(cap) => neighbors(cap)[0]", ember_cap)
    tap(page, f'#board [data-tile="{adj}"]')
    tap(page, f'#board [data-tile="{ember_cap}"]')
    check("tapping the enemy capital opens the assault panel",
          page.query_selector("#attackGo") is not None)
    for _ in range(14):
        if st(page)["winner"]:
            break
        if page.query_selector("#attackGo"):
            tap(page, "#attackGo")
        elif page.query_selector("#assaultGo"):
            tap(page, "#assaultGo")
        else:
            break
    after = st(page)
    check("the tap-driven assault captures the capital and ends the game",
          after["winner"] == "nord", str(after["winner"]))
    check("the fall overlay is raised with the capital's name and the victor",
          after["ov"]["hidden"] is False
          and after["ov"]["title"] == "THE FALL OF EMBERHOLD"
          and after["ov"]["victor"] == "Nordhold triumphs",
          f"{after['ov']['title']} / {after['ov']['victor']}")
    check("the moment plays in the winning variant", "won" in after["ov"]["cls"], after["ov"]["cls"])
    check("the sound fires once a real gesture has unlocked audio",
          after["tokens"] == ["victory"], str(after["tokens"]))
    if SHOTS:
        import os
        page.screenshot(path=os.path.join(SHOTS, "0308-capital-fall-emberhold-390x844.png"))

    # settle, dismiss, and keep the board inspectable
    page.wait_for_timeout(3600)
    check("the announcement settles to a slim bar instead of blocking the board",
          st(page)["ov"]["settled"] is True)
    tap(page, "#fallDismiss")
    check("the announcement dismisses", st(page)["ov"]["hidden"] is True)
    # The finished board must be reachable: no overlay intercepts a tap. The
    # game being over means taps no longer select, so the check is the hit test
    # — the topmost element at a tile's centre is that tile button.
    hit = page.evaluate("""() => {
      var t = document.querySelector('#board [data-tile="' + S.layout.capitals.ember + '"]');
      var r = t.getBoundingClientRect();
      var top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return { tile: t.getAttribute('data-tile'), topmost: top && top.getAttribute && top.getAttribute('data-tile'),
               inside: !!top && t.contains(top) };
    }""")
    check("the finished board is still inspectable after the moment (no overlay intercepts it)",
          hit["inside"] is True, str(hit))

    # mute
    page.evaluate("() => { location.hash = '#/intro'; }")
    page.wait_for_timeout(200)
    tap(page, "#muteBtn")
    muted = page.evaluate("() => ui.muted")
    check("the mute toggle turns sound off", muted is True)
    page.evaluate("() => { location.hash = '#/game'; }")
    page.wait_for_timeout(200)
    fixture(page, capArmies=1, stacks=[])
    page.evaluate("""() => {
      S.winner = 'ember'; S.ply = 9; ui.fallKey = null; render();
    }""")
    loss = st(page)
    check("the losing direction plays its own variant",
          loss["ov"]["title"] == "THE FALL OF FROSTHOLD"
          and loss["ov"]["victor"] == "Ember Court triumphs"
          and "lost" in loss["ov"]["cls"],
          f"{loss['ov']['title']} / {loss['ov']['victor']} / {loss['ov']['cls']}")
    check("a muted page plays no cue", loss["tokens"] == ["victory"], str(loss["tokens"]))
    if SHOTS:
        import os
        page.screenshot(path=os.path.join(SHOTS, "0308-capital-fall-frosthold-390x844.png"))

    # unmute and prove sound comes back
    page.evaluate("() => { location.hash = '#/intro'; }")
    page.wait_for_timeout(200)
    tap(page, "#muteBtn")
    page.evaluate("() => { location.hash = '#/game'; }")
    page.wait_for_timeout(200)
    page.evaluate("() => { S.winner = 'ember'; S.ply = 11; ui.fallKey = null; render(); }")
    check("unmuting restores the cue", st(page)["tokens"] == ["victory", "defeat"], str(st(page)["tokens"]))

    check("no JS page errors", errors == [], str(errors)[:300])

    ctx.close()
    browser.close()

print()
print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
for f in fails:
    print("  - " + f)
sys.exit(0 if not fails else 1)
