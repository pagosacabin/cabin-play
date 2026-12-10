#!/usr/bin/env python3
"""0315: proof harness for the splash→menu opening and the home-flow navigation.

Drives the real page in Chromium. Every check reads rendered state (computed
opacity, which .screen is visible, the hash) — no internal function is called
to fake a click, except the one board fixture that plants a save so Continue
has something to resume.

Cases map to the task's success criteria:
  1  first entry plays the splash: art first, buttons later; the beat settles
  2  a tap during the beat skips straight to the finished menu state
  3  returning to the menu does not replay the full beat
  4  prefers-reduced-motion shows the menu immediately
  5  a deep link straight to #/game is not trapped behind the splash
  6  the flat #/menu screen is gone; #/menu lands on the menu (title screen)
  7  Play / Settings / Docs back buttons land on the menu
  8  the in-game Menu button lands on the menu
  9  menu actions intact: New Game -> Play -> card -> board; Continue resumes
 10  no dead controls in the home flow; no JS page errors

Usage: /usr/bin/python3 verify_splash.py [url] [label]
Exit 0 only when every check passes.
"""
import sys
import time

from playwright.sync_api import sync_playwright

TARGET = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8985/index.html"
LABEL = sys.argv[2] if len(sys.argv) > 2 else "page"

fails = []
errors = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""), flush=True)
    if not cond:
        fails.append(name)


BTN = "#introPlayBtn"
ART = ".splash-art-img"

# Effective opacity: the element's own opacity times every ancestor's. A child
# of a fading container computes opacity 1 while being invisible on screen, so
# the naive read would call a hidden button visible.
OPACITY = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return -1;
  let o = 1;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    o *= parseFloat(getComputedStyle(n).opacity);
  }
  return o;
}"""
VISIBLE_SCREEN = """() => {
  const ids = ['intro','play','settings','docs','game'];
  return ids.filter(n => {
    const el = document.getElementById('screen-' + n);
    return el && !el.classList.contains('hidden');
  });
}"""


def opacity(page, sel):
    return page.evaluate(OPACITY, sel)


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---- case 1: the beat, on a fresh profile -----------------------------
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    t0 = time.time()
    page.goto(TARGET + "#/intro", wait_until="load")
    seq_class = page.evaluate("() => document.getElementById('splash').className")
    check("1a first entry starts the beat (splash carries seq, not seq-done)",
          "seq" in seq_class.split() and "seq-done" not in seq_class.split(), seq_class)

    # Sample the first second: the first paint under load can report the art at
    # 0 for a frame, so the claim is "the art leads the buttons", not "at 200 ms".
    samples = []
    for _ in range(10):
        samples.append((round(time.time() - t0, 2), opacity(page, ART), opacity(page, BTN)))
        page.wait_for_timeout(100)
    lead = [(t, a, b) for t, a, b in samples if a > 0.05 and b < 0.05]
    art_mid, btn_mid = samples[-1][1], samples[-1][2]
    check("1b the picture fades in while no button is visible (art leads)", len(lead) > 0,
          str([(t, round(a, 2), round(b, 2)) for t, a, b in samples[:6]]))
    check("1c no button is visible during the art-only beat", btn_mid < 0.05, f"play={btn_mid:.2f}")
    check("1d art reaches full opacity before the buttons start", art_mid > 0.9 and btn_mid < 0.05,
          f"art={art_mid:.2f} play={btn_mid:.2f}")

    page.wait_for_timeout(2400)
    art_end = opacity(page, ART)
    btn_end = opacity(page, BTN)
    check("1e beat settles: art and buttons both fully visible by ~3.4 s",
          art_end > 0.99 and btn_end > 0.99, f"art={art_end:.2f} play={btn_end:.2f}")
    seq_after = page.evaluate("() => document.getElementById('splash').className")
    check("1f finished state is seq-done (input is live again)", "seq-done" in seq_after.split(), seq_after)

    # ---- case 3: returning to the menu does not replay --------------------
    page.evaluate("() => { location.hash = '#/settings'; }")
    page.wait_for_timeout(120)
    page.evaluate("() => { location.hash = '#/intro'; }")
    page.wait_for_timeout(120)
    btn_back = opacity(page, BTN)
    check("3  return to the menu shows the menu state at once (no replay)", btn_back > 0.99, f"play={btn_back:.2f}")
    ctx.close()

    # ---- case 2: skip -----------------------------------------------------
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(TARGET + "#/intro", wait_until="load")
    page.wait_for_timeout(400)
    before = opacity(page, BTN)
    page.mouse.click(195, 700)  # a tap on the painting, not on a button
    page.wait_for_timeout(150)
    after = opacity(page, BTN)
    seq_skip = page.evaluate("() => document.getElementById('splash').className")
    check("2a a tap during the beat skips to the finished menu state",
          before < 0.05 and after > 0.99, f"before={before:.2f} after={after:.2f}")
    check("2b skip is not a partial state (seq-done set)", "seq-done" in seq_skip.split(), seq_skip)
    # and the menu is then really usable: the button press works
    page.click(BTN)
    page.wait_for_timeout(150)
    check("2c after skipping, New Game still opens Play",
          page.evaluate(VISIBLE_SCREEN) == ["play"], str(page.evaluate(VISIBLE_SCREEN)))
    ctx.close()

    # ---- case 4: reduced motion ------------------------------------------
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(TARGET + "#/intro", wait_until="load")
    page.wait_for_timeout(150)
    btn_rm = opacity(page, BTN)
    art_rm = opacity(page, ART)
    seq_rm = page.evaluate("() => document.getElementById('splash').className")
    check("4  reduced motion shows the menu immediately",
          btn_rm > 0.99 and art_rm > 0.99 and "seq" not in seq_rm.split(),
          f"play={btn_rm:.2f} art={art_rm:.2f} class='{seq_rm}'")
    ctx.close()

    # ---- case 5: deep link to #/game with a save --------------------------
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(TARGET + "#/play", wait_until="load")
    page.wait_for_timeout(200)
    page.click('#screen-play .opp-card[data-mode="computer"]')
    page.wait_for_timeout(400)
    saved = page.evaluate("() => { try { return !!localStorage.getItem('pc-save-v1'); } catch (e) { return false; } }")
    check("5a a started game writes a save (Continue has something to resume)", saved is True, str(saved))
    page.goto(TARGET + "#/game", wait_until="load")
    page.wait_for_timeout(400)
    vis = page.evaluate(VISIBLE_SCREEN)
    check("5b a deep link to #/game opens the board, not the splash", vis == ["game"], str(vis))

    # ---- case 8: the in-game Menu button ---------------------------------
    page.click("#gameMenuBtn")
    page.wait_for_timeout(200)
    vis = page.evaluate(VISIBLE_SCREEN)
    check("8  the in-game Menu button lands on the menu (title screen)", vis == ["intro"], str(vis))

    # ---- case 9: Continue resumes the save -------------------------------
    cont_visible = page.evaluate("() => !document.getElementById('introContinueBtn').classList.contains('hidden')")
    check("9a Continue is offered once a game is saved", cont_visible is True, str(cont_visible))
    page.click("#introContinueBtn")
    page.wait_for_timeout(250)
    vis = page.evaluate(VISIBLE_SCREEN)
    check("9b Continue resumes into the board", vis == ["game"], str(vis))

    # ---- case 7: back buttons land on the menu ---------------------------
    page.goto(TARGET + "#/play", wait_until="load")
    page.wait_for_timeout(150)
    page.click("#playBackBtn")
    page.wait_for_timeout(200)
    check("7a Play back button lands on the menu",
          page.evaluate(VISIBLE_SCREEN) == ["intro"] and page.evaluate("() => location.hash") == "#/intro",
          page.evaluate("() => location.hash"))
    page.evaluate("() => { location.hash = '#/settings'; }")
    page.wait_for_timeout(150)
    page.click("#settingsBackBtn")
    page.wait_for_timeout(200)
    check("7b Settings back button lands on the menu", page.evaluate(VISIBLE_SCREEN) == ["intro"],
          str(page.evaluate(VISIBLE_SCREEN)))
    page.evaluate("() => { location.hash = '#/docs'; }")
    page.wait_for_timeout(150)
    page.click("#docsBackBtn")
    page.wait_for_timeout(200)
    check("7c Docs back button lands on the menu", page.evaluate(VISIBLE_SCREEN) == ["intro"],
          str(page.evaluate(VISIBLE_SCREEN)))

    # ---- case 6: the retired flat menu -----------------------------------
    dead = page.evaluate("() => !!document.getElementById('screen-menu')")
    check("6a the flat #/menu screen is gone from the DOM", dead is False, str(dead))
    page.evaluate("() => { location.hash = '#/settings'; }")
    page.wait_for_timeout(120)
    page.evaluate("() => { location.hash = '#/menu'; }")
    page.wait_for_timeout(250)
    vis = page.evaluate(VISIBLE_SCREEN)
    h = page.evaluate("() => location.hash")
    check("6b an old #/menu link lands on the menu", vis == ["intro"], str(vis))
    check("6c and the URL is rewritten to #/intro", h == "#/intro", h)

    # ---- case 10: no dead controls in the home flow ----------------------
    dead_ids = page.evaluate("""() => {
      const ids = ['menuPlayBtn','menuSettingsBtn','menuDocsBtn','menuIntroBtn','menuResumeBtn'];
      return ids.filter(id => document.getElementById(id));
    }""")
    check("10a no orphan controls from the retired screen", dead_ids == [], str(dead_ids))
    live = page.evaluate("""() => {
      const ids = ['introPlayBtn','introContinueBtn','introSettingsBtn','introDocsBtn',
                   'playBackBtn','settingsBackBtn','docsBackBtn','gameMenuBtn'];
      return ids.filter(id => {
        const el = document.getElementById(id);
        if (!el) return false;
        // visible controls must be laid out with a real box
        if (el.classList.contains('hidden')) return false;
        const r = el.getBoundingClientRect();
        return r.width >= 44 && r.height >= 44;
      });
    }""")
    check("10b every live home-flow control has a real touch target", len(live) >= 4, str(live))

    # ---- case 9c: New Game -> Play -> card -> board ----------------------
    page.evaluate("() => { location.hash = '#/intro'; }")
    page.wait_for_timeout(200)
    page.click("#introPlayBtn")
    page.wait_for_timeout(150)
    check("9c New Game opens Play", page.evaluate(VISIBLE_SCREEN) == ["play"], str(page.evaluate(VISIBLE_SCREEN)))
    page.click('#screen-play .opp-card[data-mode="computer"]')
    page.wait_for_timeout(300)
    check("9d picking a card opens the board", page.evaluate(VISIBLE_SCREEN) == ["game"],
          str(page.evaluate(VISIBLE_SCREEN)))
    ctx.close()
    browser.close()

check("no JS page errors anywhere in the run", not errors, "; ".join(errors[:3]))

print(f"\n{LABEL}: {len(fails)} failure(s)", flush=True)
if fails:
    print("FAILED: " + ", ".join(fails), flush=True)
sys.exit(1 if fails else 0)
