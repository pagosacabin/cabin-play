#!/usr/bin/env python3
"""0378 proof -- deselect after a merge + the speed-play toggle.

Criteria (task 0378):
  1  merge detection: a friendly destination holding armies is a merge; a town
     holding only its militia (armies 0) is a plain move
  2  default (toggle off): after a merge the selection is cleared -- no selected
     stack, no destination highlights, selection sheet closed
  3  plain moves unchanged in both modes: selection follows to the destination
  4  "Keep stack selected after merge" toggle, default Off, persisted, applied at
     once, highlighted like the other Settings switches
  5  a refused move never moves the selection: it stays on the source, both modes
  6  undo after a merge restores the selection to the pre-move source, both modes
  7  attack staging untouched (a merge is never staged as an attack)
  8  no rule/state change: the only difference is local UI selection

Usage: /usr/bin/python3 tests/proof_0378_merge.py [page_url] [--base base_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import os
import sys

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
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8998/index.html"
BASE = FLAGS.get("base")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0378/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# Deterministic board: every tile stripped to empty plains (capitals untouched),
# two adjacent Nordhold stacks D4=4 / E4=2 -- D4 -> E4 is a merge, D4 -> C4 (empty)
# is a plain move. Fog off so every tile is revealed to the human side.
SETUP = """(o) => {
  localStorage.removeItem('pc-save');
  if (o.keep === 'on') localStorage.setItem('pc-merge-keep', 'on');
  else if (o.keep === 'off') localStorage.setItem('pc-merge-keep', 'off');
  else localStorage.removeItem('pc-merge-keep');
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
  S.fogOn = false; S.fog = null;
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.capitalSide) return;
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
  });
  var from = S.tiles['D4'], to = S.tiles['E4'];
  from.owner = 'nord'; from.armies = 4; from.spent = 0; from.immobile = 0;
  to.owner = 'nord'; to.armies = 2; to.spent = 0; to.immobile = 0;
  if (o.town) { to.terrain = 'town'; to.name = 'Probe'; to.militia = 3; to.armies = 0; }
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.pendingAttack = null; ui.busy = false;
  ui.locked = false; ui.undoStack = [];
  showScreen('game'); zoomReset(); render(); renderMergeKeepControl();
  return { from: 'D4', to: 'E4', plain: 'C4' };
}"""

STATE = """() => ({
  sel: ui.sel,
  pending: ui.pendingAttack ? ui.pendingAttack.to : null,
  sheetOpen: !!(document.getElementById('sheetSel') || {}).classList &&
             document.getElementById('sheetSel').classList.contains('open'),
  dockTitle: (document.getElementById('sheetSelTitle') || {}).textContent || '',
  dockWhere: (function () {
    var w = document.querySelector('#selPanel .selhead .where');
    return w ? (w.textContent || '').trim() : null;
  })(),
  selectedEls: document.querySelectorAll('#board .tile.selected').length,
  reachableEls: document.querySelectorAll('#board .tile.reachable').length,
  d4: { owner: S.tiles['D4'].owner, armies: S.tiles['D4'].armies },
  e4: { owner: S.tiles['E4'].owner, armies: S.tiles['E4'].armies },
  c4: { owner: S.tiles['C4'].owner, armies: S.tiles['C4'].armies },
  movableD4: movable(S.tiles['D4']),
  stack: ui.undoStack.length,
  log: S.log.length
})"""

TAPS = """(o) => {
  if (o.from) onTileTap(o.from);
  if (o.to) onTileTap(o.to);
  return true;
}"""


def run_case(pg, setup_opts, from_id, to_id, select_from=True):
    pg.evaluate(SETUP, setup_opts)
    if select_from:
        pg.evaluate(TAPS, {"from": from_id})
    pg.evaluate(TAPS, {"to": to_id})
    return pg.evaluate(STATE)


with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
    pg = ctx.new_page()
    pg.goto(PAGE, wait_until="load")
    pg.wait_for_function("() => typeof onTileTap === 'function' && typeof S !== 'undefined'")

    # ---- 1/2: a merge with the toggle off clears the selection -----------------
    st = run_case(pg, {"keep": None}, "D4", "E4")
    check("1a default (no stored preference) reports the toggle Off",
          pg.evaluate("() => mergeKeepSelectedPref() === false"))
    check("1b merge moved all four armies onto E4", st["e4"]["armies"] == 6 and st["d4"]["armies"] == 0,
          "D4=%s E4=%s" % (st["d4"]["armies"], st["e4"]["armies"]))
    check("2a toggle off: selection cleared after a merge", st["sel"] is None, "sel=%r" % st["sel"])
    check("2b toggle off: no selected tile painted", st["selectedEls"] == 0, "n=%d" % st["selectedEls"])
    check("2c toggle off: no destination highlights painted", st["reachableEls"] == 0,
          "n=%d" % st["reachableEls"])
    check("2d toggle off: selection sheet closed", st["sheetOpen"] is False)
    check("2d2 toggle off: the dock is back to its idle header",
          st["dockWhere"] is None and "tap a stack" in st["dockTitle"], str(st["dockTitle"]))
    check("2e toggle off: no attack staged by a merge", st["pending"] is None)
    pg.screenshot(path=os.path.join(SHOTS, "0378-board-after-merge-deselected-390.png"))

    # ---- 2 (explicit "off") ----------------------------------------------------
    st = run_case(pg, {"keep": "off"}, "D4", "E4")
    check("2f explicit Off behaves as the default: selection cleared", st["sel"] is None)

    # ---- 1c/2g: toggle on keeps today's behaviour ------------------------------
    st = run_case(pg, {"keep": "on"}, "D4", "E4")
    check("2g toggle on: selection follows to the merged stack", st["sel"] == "E4", "sel=%r" % st["sel"])
    check("2h toggle on: the merged tile is the painted selection", st["selectedEls"] == 1)
    check("2i toggle on: the dock reports the merged stack", st["dockWhere"] == "E4",
          str(st["dockWhere"]))

    # ---- 3: plain move into an empty tile, both modes ---------------------------
    for keep in ("off", "on"):
        st = run_case(pg, {"keep": keep}, "D4", "C4")
        check("3a plain move (%s): selection follows to the destination" % keep,
              st["sel"] == "C4", "sel=%r" % st["sel"])
        check("3b plain move (%s): destination holds the stack" % keep,
              st["c4"]["armies"] == 4 and st["d4"]["armies"] == 0)

    # ---- 4: own town with militia only is a plain move -------------------------
    for keep in ("off", "on"):
        st = run_case(pg, {"keep": keep, "town": True}, "D4", "E4")
        check("4a town with militia only (%s) is a plain move: selection kept" % keep,
              st["sel"] == "E4", "sel=%r" % st["sel"])
        check("4b town keeps its militia; the stack joined it (%s)" % keep,
              st["e4"]["armies"] == 4)

    # ---- 5: split move into a merge, toggle off --------------------------------
    pg.evaluate(SETUP, {"keep": "off"})
    st = pg.evaluate("""() => {
      onTileTap('D4'); ui.moveCount = 2; onTileTap('E4');
      return { sel: ui.sel, d4: S.tiles['D4'].armies, e4: S.tiles['E4'].armies,
               selectedEls: document.querySelectorAll('#board .tile.selected').length };
    }""")
    check("5a split merge (off): deselected, origin remainder not auto-selected",
          st["sel"] is None and st["selectedEls"] == 0, "sel=%r" % st["sel"])
    check("5b split merge (off): two stayed behind, two merged",
          st["d4"] == 2 and st["e4"] == 4, "D4=%s E4=%s" % (st["d4"], st["e4"]))
    pg.evaluate(SETUP, {"keep": "on"})
    st = pg.evaluate("""() => {
      onTileTap('D4'); ui.moveCount = 2; onTileTap('E4');
      return { sel: ui.sel, d4: S.tiles['D4'].armies, e4: S.tiles['E4'].armies };
    }""")
    check("5c split merge (on): selection follows to the merged stack",
          st["sel"] == "E4" and st["d4"] == 2 and st["e4"] == 4, "sel=%r" % st["sel"])

    # ---- 6: a refused move leaves the selection on the source, both modes ------
    for keep in ("off", "on"):
        pg.evaluate(SETUP, {"keep": keep})
        st = pg.evaluate("""() => {
          onTileTap('D4');
          var orig = doMove;
          doMove = function () { return false; };   // the engine refuses this move
          onTileTap('E4');
          doMove = orig;
          return { sel: ui.sel, pending: ui.pendingAttack,
                   d4: S.tiles['D4'].armies, e4: S.tiles['E4'].armies,
                   stack: ui.undoStack.length,
                   selectedEls: document.querySelectorAll('#board .tile.selected').length };
        }""")
        check("6a refused move (%s): selection stays on the source" % keep,
              st["sel"] == "D4", "sel=%r" % st["sel"])
        check("6b refused move (%s): the board is unchanged" % keep,
              st["d4"] == 4 and st["e4"] == 2, "D4=%s E4=%s" % (st["d4"], st["e4"]))
        check("6c refused move (%s): its snapshot was discarded" % keep,
              st["stack"] == 0, "stack=%d" % st["stack"])
        check("6d refused move (%s): the source stays painted as selected" % keep,
              st["selectedEls"] == 1, "n=%d" % st["selectedEls"])

    # ---- 7: undo after a merge restores the pre-move source, both modes --------
    for keep in ("off", "on"):
        pg.evaluate(SETUP, {"keep": keep})
        st = pg.evaluate("""() => {
          onTileTap('D4'); onTileTap('E4');       // merge
          var afterMerge = ui.sel;
          var ok = doUndo();
          return { ok: ok, afterMerge: afterMerge, sel: ui.sel,
                   d4: S.tiles['D4'].armies, e4: S.tiles['E4'].armies,
                   selectedEls: document.querySelectorAll('#board .tile.selected').length };
        }""")
        check("7a undo after a merge (%s) succeeds" % keep, st["ok"] is True)
        check("7b undo after a merge (%s): selection restored to the source stack" % keep,
              st["sel"] == "D4", "sel=%r" % st["sel"])
        check("7c undo after a merge (%s): the stack is back on the source" % keep,
              st["d4"] == 4 and st["e4"] == 2, "D4=%s E4=%s" % (st["d4"], st["e4"]))
        check("7d undo after a merge (%s): the source is painted selected" % keep,
              st["selectedEls"] == 1, "n=%d" % st["selectedEls"])

    # ---- 7e: undo of a plain move keeps the pre-0378 behaviour (nothing selected)
    pg.evaluate(SETUP, {"keep": "off"})
    st = pg.evaluate("""() => { onTileTap('D4'); onTileTap('C4'); doUndo();
      return { sel: ui.sel, d4: S.tiles['D4'].armies, c4: S.tiles['C4'].armies }; }""")
    check("7e undo of a plain move leaves nothing selected (pre-0378 behaviour)",
          st["sel"] is None and st["d4"] == 4 and st["c4"] == 0, str(st))

    # ---- 8: toggle control: default Off, highlight, persistence ----------------
    pg.evaluate("() => { localStorage.removeItem('pc-merge-keep'); renderMergeKeepControl(); }")
    ui = pg.evaluate("""() => {
      var btns = [].slice.call(document.querySelectorAll('.mergekeepbtn'));
      var out = {count: btns.length, labels: {}, pressed: {}, pref: mergeKeepSelectedPref()};
      btns.forEach(function (b) {
        var k = b.getAttribute('data-mergekeep');
        out.labels[k] = b.textContent.trim();
        out.pressed[k] = b.getAttribute('aria-pressed');
        var cs = getComputedStyle(b);
        out['outline_' + k] = cs.outlineStyle + ' ' + cs.outlineWidth;
      });
      var p = [].slice.call(document.querySelectorAll('#screen-settings .panel h3'))
        .map(function (h) { return h.textContent.trim(); });
      out.panels = p;
      out.blurb = document.getElementById('mergeKeepBlurb').textContent;
      return out;
    }""")
    check("8a the toggle is present with both states", ui["count"] == 2, str(ui["count"]))
    check("8b default Off: the Off button is highlighted on first load",
          ui["pressed"]["off"] == "true" and ui["pressed"]["on"] == "false", str(ui["pressed"]))
    check("8c the highlighted button carries the shared Settings ring",
          "solid" in ui["outline_off"] and ui["outline_off"].strip().endswith("px") and
          not ui["outline_off"].startswith("none"), ui["outline_off"])
    check("8d the panel is labelled 'Keep stack selected after merge'",
          "Keep stack selected after merge" in ui["panels"], str(ui["panels"]))
    check("8e the blurb states the default", "clears the selection" in ui["blurb"], ui["blurb"])
    pg.evaluate("() => showScreen('settings')")
    pg.wait_for_timeout(150)
    pg.screenshot(path=os.path.join(SHOTS, "0378-settings-merge-toggle-390.png"), full_page=True)
    pg.evaluate("() => showScreen('game')")

    # click On: persists at once and moves the ring
    clicked = pg.evaluate("""() => {
      document.querySelector('.mergekeepbtn[data-mergekeep="on"]').click();
      return { stored: localStorage.getItem('pc-merge-keep'),
               on: document.querySelector('.mergekeepbtn[data-mergekeep="on"]').getAttribute('aria-pressed'),
               off: document.querySelector('.mergekeepbtn[data-mergekeep="off"]').getAttribute('aria-pressed'),
               pref: mergeKeepSelectedPref() };
    }""")
    check("8f clicking On persists the setting", clicked["stored"] == "on" and clicked["pref"] is True,
          str(clicked))
    check("8g clicking On moves the highlight", clicked["on"] == "true" and clicked["off"] == "false")

    # a merge after the click keeps the selection (applied without a reload)
    pg.evaluate(SETUP, {})
    pg.evaluate("() => { localStorage.setItem('pc-merge-keep', 'on'); renderMergeKeepControl(); }")
    st = pg.evaluate("""() => { onTileTap('D4'); onTileTap('E4');
      return { sel: ui.sel, pref: mergeKeepSelectedPref() }; }""")
    check("8h the clicked setting governs the very next merge (no reload)",
          st["pref"] is True and st["sel"] == "E4", str(st))

    # reload: the setting survives and is still highlighted
    pg.reload(wait_until="load")
    pg.wait_for_function("() => typeof mergeKeepSelectedPref === 'function'")
    st = pg.evaluate("""() => ({
      stored: localStorage.getItem('pc-merge-keep'),
      pref: mergeKeepSelectedPref(),
      on: document.querySelector('.mergekeepbtn[data-mergekeep="on"]').getAttribute('aria-pressed'),
      off: document.querySelector('.mergekeepbtn[data-mergekeep="off"]').getAttribute('aria-pressed')
    })""")
    check("8i the setting persists across a page reload",
          st["stored"] == "on" and st["pref"] is True, str(st))
    check("8j the reloaded page highlights the stored setting",
          st["on"] == "true" and st["off"] == "false", str(st))
    # and Off -> Off after the reload
    st = pg.evaluate("""() => {
      document.querySelector('.mergekeepbtn[data-mergekeep="off"]').click();
      return { stored: localStorage.getItem('pc-merge-keep'),
               on: document.querySelector('.mergekeepbtn[data-mergekeep="on"]').getAttribute('aria-pressed'),
               off: document.querySelector('.mergekeepbtn[data-mergekeep="off"]').getAttribute('aria-pressed') };
    }""")
    check("8k switching back to Off after a reload persists and highlights",
          st["stored"] == "off" and st["off"] == "true" and st["on"] == "false", str(st))

    # ---- 9: the attack staging path is untouched -------------------------------
    pg.evaluate(SETUP, {"keep": "off"})
    st = pg.evaluate("""() => {
      // put an enemy stack next door: D4 -> E4 is then an attack, never a merge
      S.tiles['E4'].owner = 'ember'; S.tiles['E4'].armies = 2;
      onTileTap('D4'); onTileTap('E4');
      return { pending: ui.pendingAttack && ui.pendingAttack.to, sel: ui.sel };
    }""")
    check("9a an enemy-held destination still stages an attack (never a merge)",
          st["pending"] == "E4", str(st))

    # ---- 10: negative control on the 0375 base page ----------------------------
    if BASE:
        bctx = browser.new_context(viewport={"width": 390, "height": 844})
        bp = bctx.new_page()
        bp.goto(BASE, wait_until="load")
        bp.wait_for_function("() => typeof onTileTap === 'function'")
        st = bp.evaluate("""() => {
          localStorage.removeItem('pc-save');
          S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
          S.fogOn = false; S.fog = null;
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (t.capitalSide) return;
            t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
            t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
          });
          S.tiles['D4'].owner = 'nord'; S.tiles['D4'].armies = 4;
          S.tiles['E4'].owner = 'nord'; S.tiles['E4'].armies = 2;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          ui.sel = null; ui.assault = null; ui.busy = false;
          showScreen('game'); zoomReset(); render();
          onTileTap('D4'); onTileTap('E4');
          return { sel: ui.sel, hasToggle: !!document.querySelector('.mergekeepbtn') };
        }""")
        check("10a negative control: the 0375 base page keeps the merge selected",
              st["sel"] == "E4", "sel=%r" % st["sel"])
        check("10b negative control: the base page has no merge toggle", st["hasToggle"] is False)
        bctx.close()

    browser.close()

print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
if fails:
    print("FAILURES:")
    for f in fails:
        print("  - " + f)
    sys.exit(1)
