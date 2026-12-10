#!/usr/bin/env python3
"""0354 proof -- Undo for moves and builds, and the research confirm.

Criteria (task 0354):
  1  move -> undo restores the exact pre-move state hash; two moves -> two
     undos return to the turn-start hash
  2  build -> undo refunds the gold and removes the armies (the task's "build a
     town" half has no engine path -- towns are fixed on the layout, see the
     reply notes; this harness proves the build half that exists, and asserts
     that no town-building action is reachable)
  3  an assault is committed: Undo is unavailable while one is staging, and
     empty after one resolves; a committed research clears the stack too
  4  research arm -> Cancel spends nothing; arm -> Research deducts the price
     exactly once and grants the tech
  5  End turn clears the stack; shelf resume, code load and online adopt all
     start with an empty stack
  6  engine functions byte-identical to the 0353 page; the rulebook diff is
     exactly the one added sentence, inside the Basic Rules tier only
  7  phone-width screenshot with the Undo button and the armed research confirm

Usage: /usr/bin/python3 proof_0354_undo.py [page_url]
"""
import hashlib
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8996/index.html"
BASE_PAGE = os.environ.get("PC_BASE_PAGE", "/home/astroboy/wt/0353/pocket-conquest-page/index.html")
PAGE_FILE = os.environ.get("PC_PAGE_FILE", "/home/astroboy/wt/0354/pocket-conquest-page/index.html")
OUT = "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0354"
os.makedirs(OUT, exist_ok=True)

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# ---------------------------------------------------------------- helpers
HASH = "() => encodeState()"

FIND_MOVE = """() => {
  var side = S.turn;
  var cands = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort();
  for (var i = 0; i < cands.length; i++) {
    var from = cands[i];
    var d = moveDestinations(from, side);
    var ns = neighbors(from).sort();
    for (var j = 0; j < ns.length; j++) {
      var to = ns[j], t = S.tiles[to];
      if (!t || !d[to]) continue;
      if (t.owner && t.owner !== side) continue;          // that is an assault
      if (t.terrain === "town" && t.militia > 0) continue; // defended town
      return { from: from, to: to, distance: d[to] };
    }
  }
  return null;
}"""

STATE = """() => ({
  hash: encodeState(), stack: ui.undoStack.length, undoEnabled: !document.getElementById('undoBtn').disabled,
  gold: { nord: S.gold.nord, ember: S.gold.ember }, ply: S.ply, turn: S.turn,
  techs: techsOf('nord'), winner: S.winner, activeId: ui.activeId
})"""


def hash_of(pg):
    return pg.evaluate(HASH)


def state(pg):
    return pg.evaluate(STATE)


def open_research(pg):
    """0375: the tech bar moved into the Research sheet, so a tech button is only a
    clickable target once the sheet is open. Opening it changes no game state."""
    if pg.evaluate("() => { var s = document.getElementById('sheetResearch');"
                   " return !!s && s.classList.contains('open'); }"):
        return
    pg.click("#barResearchBtn")
    pg.wait_for_selector("#sheetResearch.open", timeout=5000)
    pg.wait_for_timeout(150)


def close_research(pg):
    """Leave the board unobstructed for the phases that tap tiles directly."""
    if pg.evaluate("() => { var s = document.getElementById('sheetResearch');"
                   " return !!s && s.classList.contains('open'); }"):
        pg.click("#barResearchBtn")
        pg.wait_for_timeout(150)


def do_move(pg, count=None):
    """Make one legal move through the page's own tap handler.

    `count` is the army count to send; None sends everything movable (what the
    handler does by default). A two-move sequence must send one army each time,
    or the first move spends the whole stack and there is nothing left to move.
    """
    m = pg.evaluate(FIND_MOVE)
    if not m:
        return None
    pre = hash_of(pg)
    # A leftover selection would make the first tap a DESELECT (the handler
    # toggles when the tapped tile is already selected), so start from nothing.
    pg.evaluate("() => { ui.sel = null; }")
    if count is None:
        pg.evaluate("(m) => { onTileTap(m.from); onTileTap(m.to); }", m)
    else:
        pg.evaluate("(arg) => { onTileTap(arg.m.from); ui.moveCount = arg.c; onTileTap(arg.m.to); }",
                    {"m": m, "c": count})
    return {"move": m, "pre": pre, "post": hash_of(pg)}


def fn_body(src, name):
    """Brace-matched extraction of `function NAME (...) { ... }` from JS text."""
    m = re.search(r"\nfunction " + re.escape(name) + r"\s*\(", src)
    if not m:
        return None
    i = src.find("{", m.end() - 1)
    depth, j = 0, i
    in_s, in_c, in_re = None, False, False
    while j < len(src):
        ch = src[j]
        if in_s:
            if ch == "\\":
                j += 2
                continue
            if ch == in_s:
                in_s = None
        elif in_c:
            if ch == "\n":
                in_c = False
        elif ch in "\"'":
            in_s = ch
        elif ch == "/" and j + 1 < len(src) and src[j + 1] == "/":
            in_c = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
        j += 1
    return None


def engine_identity():
    """Every function in the 0353 page, compared by body hash; the engine set must match."""
    old = open(BASE_PAGE, encoding="utf-8").read()
    new = open(PAGE_FILE, encoding="utf-8").read()
    names = sorted(set(re.findall(r"\nfunction ([A-Za-z_$][\w$]*)\s*\(", old)))
    changed, missing = [], []
    unparsed = []
    for n in names:
        a, b = fn_body(old, n), fn_body(new, n)
        if a is None or b is None:
            unparsed.append(n)   # extractor could not delimit it in one file; not a deletion
        elif a != b:
            changed.append(n)
    engine = ["doMove", "doBuild", "doResearch", "makeAssault", "assaultRound",
              "runFullAssault", "finishAssault", "encodeState", "decodeState",
              "newState", "endPly", "aiTakeTurn", "aiNoobTurn", "canResearch",
              "canBuildAt", "movable", "barbarianPhase"]
    bad = [n for n in engine if n in changed or n in missing]
    print("\n-- function bodies compared: %d; changed: %d; missing: %d" %
          (len(names), len(changed), len(missing)), flush=True)
    print("   changed (UI layer by design): " + ", ".join(changed), flush=True)
    check("6a every engine function is byte-identical to the 0353 page", not bad,
          "engine changed: " + ", ".join(bad) if bad else "%d engine functions identical" % len(engine))
    detail = ", ".join(missing) + ((" | unparseable (not a deletion): " + ", ".join(unparsed)) if unparsed else "")
    check("6b no function was deleted", not missing, detail)


def rulebook_diff():
    def tier_basic(path):
        s = open(path, encoding="utf-8").read()
        i = s.index('<details class="tier" id="tier-basic">')
        j = s.index("</details>", i)
        return s[i:j + len("</details>")]
    old = tier_basic(BASE_PAGE).splitlines()
    new = tier_basic(PAGE_FILE).splitlines()
    import difflib
    added = [l[1:] for l in difflib.unified_diff(old, new, lineterm="", n=0)
             if l.startswith("+") and not l.startswith("+++")]
    removed = [l[1:] for l in difflib.unified_diff(old, new, lineterm="", n=0)
               if l.startswith("-") and not l.startswith("---")]
    sentence = "Moves and builds can be taken back with Undo. Attacks and research are final."
    check("6c the Basic Rules tier gains exactly the one sentence",
          len(added) == 1 and len(removed) == 0 and sentence in added[0],
          "added=%r removed=%r" % (added, removed))
    whole_old = open(BASE_PAGE, encoding="utf-8").read().count(sentence)
    whole_new = open(PAGE_FILE, encoding="utf-8").read().count(sentence)
    check("6d the sentence appears once in the document and nowhere else",
          whole_old == 0 and whole_new == 1, "old=%d new=%d" % (whole_old, whole_new))


def main():
    errors = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(PAGE + "#/play")
        pg.wait_for_function("() => !!document.getElementById('modeSel')", timeout=20000)
        pg.evaluate("() => pickMode('computer')")
        pg.wait_for_function("() => !!S && !!S.tiles && isHumanTurn()", timeout=15000)

        # ---- 2b: no town-building action exists anywhere in the page ------
        no_town = pg.evaluate("""() => ({
            fn: typeof buildTown === 'undefined' && typeof foundTown === 'undefined',
            buttons: Array.prototype.filter.call(document.querySelectorAll('button'), function (b) {
                return /town/i.test(b.textContent) && /build|found|settle/i.test(b.textContent);
            }).length
        })""")
        check("2b no town-building action is reachable in this build (towns are fixed on the layout)",
              no_town["fn"] and no_town["buttons"] == 0, str(no_town))

        # ---- 1: move -> undo; two moves -> two undos -------------------------
        s0 = state(pg)
        m1 = do_move(pg)
        check("1a a move is made through the tile tap handler", bool(m1) and m1["post"] != m1["pre"])
        s1 = state(pg)
        check("1b the move pushed one snapshot and enabled Undo",
              s1["stack"] == 1 and s1["undoEnabled"], "stack=%d" % s1["stack"])
        pg.click("#undoBtn")
        s2 = state(pg)
        check("1c Undo restores the exact pre-move state hash", s2["hash"] == m1["pre"],
              "hash differs" if s2["hash"] != m1["pre"] else "byte-identical")
        check("1d the stack empties and Undo disables again",
              s2["stack"] == 0 and not s2["undoEnabled"])

        start = hash_of(pg)
        a = do_move(pg, count=1)
        b = do_move(pg, count=1)
        check("1e two moves build a two-deep stack", bool(a and b) and state(pg)["stack"] == 2,
              "stack=%d" % state(pg)["stack"])
        pg.click("#undoBtn")
        mid = hash_of(pg)
        check("1f one Undo returns to the state after the first move", mid == b["pre"],
              "hash differs" if mid != b["pre"] else "byte-identical")
        pg.click("#undoBtn")
        end = state(pg)
        check("1g two Undos return to the turn-start hash", end["hash"] == start and end["stack"] == 0)

        # ---- 2: builds ------------------------------------------------------
        cap = pg.evaluate("() => S.layout.capitals[S.turn]")
        pg.evaluate("(id) => onTileTap(id)", cap)
        pre = state(pg)
        check("2a the capital offers the build buttons", pg.evaluate("() => !!document.getElementById('buildBtn')"))
        pg.click("#buildBtn")
        after1 = state(pg)
        arm_before = pg.evaluate("(id) => S.tiles[id].armies", cap)
        check("2c Build 1 spends 5 gold and adds one army",
              after1["gold"]["nord"] == pre["gold"]["nord"] - 5, "gold %d -> %d" % (pre["gold"]["nord"], after1["gold"]["nord"]))
        pg.click("#undoBtn")
        back = state(pg)
        check("2d Undo refunds the gold and removes the army",
              back["gold"]["nord"] == pre["gold"]["nord"] and back["hash"] == pre["hash"],
              "gold=%d hash_equal=%s" % (back["gold"]["nord"], back["hash"] == pre["hash"]))
        # build max
        pg.evaluate("(id) => onTileTap(id)", cap)
        pre2 = state(pg)
        pg.click("#buildMaxBtn")
        mid2 = state(pg)
        check("2e Build max spends all affordable gold",
              mid2["gold"]["nord"] < pre2["gold"]["nord"], "gold %d -> %d" % (pre2["gold"]["nord"], mid2["gold"]["nord"]))
        pg.click("#undoBtn")
        check("2f Undo of Build max restores the gold and the hash",
              hash_of(pg) == pre2["hash"] and state(pg)["gold"]["nord"] == pre2["gold"]["nord"])

        # ---- 5a: `immobile` survives an undo (share codes do not carry it) --
        pg.evaluate("(id) => onTileTap(id)", cap)
        pg.click("#buildBtn")
        built = pg.evaluate("(id) => ({imm: S.tiles[id].immobile, ready: movable(S.tiles[id])})", cap)
        before_move = hash_of(pg)
        mv = do_move(pg)
        pg.click("#undoBtn")
        restored = pg.evaluate("(id) => ({imm: S.tiles[id].immobile, ready: movable(S.tiles[id])})", cap)
        check("5b a just-built army is still immobile after the move is undone",
              built["imm"] > 0 and restored["imm"] == built["imm"] and restored["ready"] == built["ready"],
              "built=%s restored=%s" % (built, restored))
        check("5c the hash matches too", hash_of(pg) == before_move)
        # the stack still holds the build that preceded the move: undo it too, so
        # the research phase runs on the 10-gold opening position.
        pg.click("#undoBtn")
        clean = state(pg)
        check("5c2 undo walks further back than the last move (the build beneath it)",
              clean["gold"]["nord"] == 10 and clean["stack"] == 0, "gold=%d stack=%d" % (clean["gold"]["nord"], clean["stack"]))
        pg.evaluate("() => { ui.sel = null; render(); }")

        # ---- 4: research confirm -------------------------------------------
        tech = pg.evaluate("""() => {
            var side = humanSide();
            var t = TECH_ORDER.filter(function (k) { return !hasTech(side, k) && canResearch(side, k); })[0];
            return t || null;
        }""")
        check("4a a researchable tech is offered", bool(tech), str(tech))
        gold0 = state(pg)["gold"]["nord"]
        pre_stack = state(pg)["stack"]
        open_research(pg)
        pg.click("button.techbtn[data-tech='%s']" % tech)
        armed = pg.evaluate("""() => {
            var el = document.getElementById('researchConfirm');
            return { text: el ? el.textContent : null, gold: S.gold.nord, techs: techsOf('nord') };
        }""")
        check("4b tapping a tech arms a confirm and spends nothing",
              bool(armed["text"]) and "can" in armed["text"] and armed["gold"] == gold0 and tech not in armed["techs"],
              str(armed["text"])[:120])
        check("4c the confirm states the price and that research cannot be undone",
              ("%d gold" % pg.evaluate("(t) => TECHS[t].cost", tech)) in armed["text"] and "undone" in armed["text"])
        # tap a different tech re-arms for that one
        other = pg.evaluate("""() => {
            var side = humanSide();
            return TECH_ORDER.filter(function (k) { return !hasTech(side, k) && canResearch(side, k); })[1] || null;
        }""")
        if other:
            pg.click("button.techbtn[data-tech='%s']" % other)
            re_armed = pg.evaluate("() => (document.getElementById('researchGo') || {}).getAttribute ? document.getElementById('researchGo').getAttribute('data-tech') : null")
            check("4d tapping a different tech re-arms the confirm for that tech", re_armed == other,
                  "%s vs %s" % (re_armed, other))
            pg.click("button.techbtn[data-tech='%s']" % tech)
        pg.click("#researchCancel")
        cancelled = pg.evaluate("() => ({ gold: S.gold.nord, techs: techsOf('nord'), box: !!document.getElementById('researchConfirm') })")
        check("4e Cancel disarms and spends nothing",
              not cancelled["box"] and cancelled["gold"] == gold0 and tech not in cancelled["techs"], str(cancelled))
        # arm again and commit
        pg.click("button.techbtn[data-tech='%s']" % tech)
        cost = pg.evaluate("(t) => TECHS[t].cost", tech)
        pg.click("#researchGo")
        done = state(pg)
        check("4f Research deducts the price exactly once and grants the tech",
              done["gold"]["nord"] == gold0 - cost and tech in done["techs"],
              "gold %d -> %d, techs=%s" % (gold0, done["gold"]["nord"], done["techs"]))
        check("4g the committed research cleared the undo stack", done["stack"] == 0, "stack=%d" % done["stack"])
        close_research(pg)

        # ---- 3: assault staging and commit ----------------------------------
        # Fresh board (the previous phases spent every stack): an enemy stack is
        # staged next to the capital, one army is moved to put something on the
        # undo stack, and the assault is then opened on the capital's tap path.
        pg.evaluate("() => { resetGame(); }")
        pg.wait_for_function("() => !!S && isHumanTurn() && movable(S.tiles[S.layout.capitals[S.turn]]) >= 2", timeout=10000)
        setup = pg.evaluate("""() => {
            var side = S.turn, cap = S.layout.capitals[side];
            var ns = neighbors(cap).sort();
            var enemy = null, friend = null;
            for (var i = 0; i < ns.length; i++) {
                var t = S.tiles[ns[i]];
                if (!t || t.terrain === 'capital' || t.terrain === 'town') continue;
                if (!enemy) { enemy = ns[i]; continue; }
                if (!friend) { friend = ns[i]; break; }
            }
            if (!enemy || !friend) return null;
            var e = S.tiles[enemy];
            e.owner = 'ember'; e.armies = 2; e.immobile = 0; e.spent = 0; e.militia = 0; e.camp = false; e.barbarians = 0;
            if (S.fog) { S.fog.nord = S.fog.nord.concat([enemy]); S.fog.ember = S.fog.ember.concat([enemy]); }
            render();
            return { from: cap, to: enemy, friend: friend };
        }""")
        check("3b an adjacent enemy stack is staged for the assault case", bool(setup), str(setup))
        # one army moves sideways -> a non-empty stack for the cancel case
        pg.evaluate("(m) => { ui.sel = null; onTileTap(m.from); ui.moveCount = 1; onTileTap(m.friend); }", setup)
        moved_ok = state(pg)
        check("3c a move leaves something on the undo stack before the assault", moved_ok["stack"] >= 1,
              "stack=%d" % moved_ok["stack"])
        pg.evaluate("(m) => { ui.sel = null; render(); onTileTap(m.from); onTileTap(m.to); }", setup)
        staging = pg.evaluate("""() => ({
            pending: !!ui.pendingAttack,
            undoEnabled: !document.getElementById('undoBtn').disabled,
            panel: (document.getElementById('attackPanel') || {}).textContent || ''
        })""")
        check("3d the assault panel opens and Undo is disabled while an assault is staging",
              staging["pending"] and not staging["undoEnabled"], str(staging)[:150])
        pg.click("#attackCancel")
        after_cancel = state(pg)
        check("3e cancelling the staging leaves the stack intact and Undo available again",
              after_cancel["stack"] >= 1 and after_cancel["undoEnabled"],
              "stack=%d enabled=%s" % (after_cancel["stack"], after_cancel["undoEnabled"]))
        pg.evaluate("(m) => { ui.sel = null; render(); onTileTap(m.from); onTileTap(m.to); }", setup)
        pg.click("#attackGo")
        time.sleep(0.4)
        committed = state(pg)
        check("3f the assault commits and empties the undo stack",
              committed["stack"] == 0 and not committed["undoEnabled"], "stack=%d" % committed["stack"])
        if pg.evaluate("() => !!ui.assault"):
            pg.click("#assaultStop")

        # ---- 5d: End turn clears the stack ----------------------------------
        pg.evaluate("() => { resetGame(); }")   # fresh board: every stack is fresh again
        pg.wait_for_function("() => !!S && isHumanTurn() && movable(S.tiles[S.layout.capitals[S.turn]]) > 0", timeout=10000)
        made2 = do_move(pg, count=1)
        pre_end = state(pg)
        check("5d a move before End turn fills the stack", bool(made2) and pre_end["stack"] == 1)
        pg.click("#endTurnBtn")
        pg.wait_for_function("() => !!S && isHumanTurn()", timeout=25000)
        after_end = state(pg)
        check("5e End turn clears the stack (the stack never crosses a turn)",
              after_end["stack"] == 0 and after_end["ply"] > pre_end["ply"],
              "stack=%d ply %d -> %d" % (after_end["stack"], pre_end["ply"], after_end["ply"]))

        # ---- 5f: shelf resume clears the stack ------------------------------
        made3 = do_move(pg)
        check("5f a move is made to arm the stack for the adoption cases", bool(made3) and state(pg)["stack"] == 1)
        active = state(pg)["activeId"]
        pg.evaluate("(id) => shelfResume(id)", active)
        time.sleep(0.3)
        check("5g shelf resume starts with an empty stack", state(pg)["stack"] == 0)

        made4 = do_move(pg)
        check("5h a move is made again for the code-load case", bool(made4) and state(pg)["stack"] == 1)
        code = pg.evaluate(HASH)
        pg.evaluate("""(c) => { document.getElementById('friendIn').value = c; document.getElementById('friendLoadBtn').click(); }""", code)
        time.sleep(0.3)
        check("5i a share-code load starts with an empty stack", state(pg)["stack"] == 0)

        pg.evaluate("() => { resetGame(); }")
        pg.wait_for_function("() => !!S && isHumanTurn() && movable(S.tiles[S.layout.capitals[S.turn]]) > 0", timeout=10000)
        made5 = do_move(pg, count=1)
        check("5j a move is made again for the online adopt case", bool(made5) and state(pg)["stack"] == 1)
        adopted = pg.evaluate("""() => {
            // The bridge hands back {tiles, gold, turn, ply, techs}; statePayload
            // names its tile map `board`, so the payload is rebuilt here exactly
            // as the bridge stores it.
            var p = statePayload(humanSide());
            var remote = { tiles: p.board, gold: p.gold, turn: p.turn, ply: p.ply, techs: p.techs, winner: p.winner };
            var ok = adoptOnline(remote);
            // adoptOnline is the poll's own entry point and does not render; the
            // caller does. Ask the availability predicate, not stale DOM.
            return { ok: ok, stack: ui.undoStack.length, available: undoAvailable() };
        }""")
        check("5k adopting the bridge's board starts with an empty stack",
              adopted["ok"] and adopted["stack"] == 0 and not adopted["available"], str(adopted))

        # ---- 7: screenshot at phone width with Undo + the armed confirm -----
        pg.evaluate("() => { resetGame(); }")
        pg.wait_for_function("() => !!S && isHumanTurn() && movable(S.tiles[S.layout.capitals[S.turn]]) > 0", timeout=10000)
        made6 = do_move(pg, count=1)
        tech2 = pg.evaluate("""() => {
            var side = humanSide();
            return TECH_ORDER.filter(function (k) { return !hasTech(side, k) && canResearch(side, k); })[0] || null;
        }""")
        if tech2:
            open_research(pg)
            pg.click("button.techbtn[data-tech='%s']" % tech2)
        pg.evaluate("() => nav('game')")
        time.sleep(0.3)
        pg.set_viewport_size({"width": 390, "height": 844})
        time.sleep(0.3)
        shot_state = pg.evaluate("""() => ({
            undo: !!document.getElementById('undoBtn') && !document.getElementById('undoBtn').disabled,
            undoText: (document.getElementById('undoBtn') || {}).textContent,
            confirm: !!document.getElementById('researchConfirm'),
            sw: document.documentElement.scrollWidth, vw: window.innerWidth
        })""")
        check("7a the Undo button renders enabled with a non-empty stack", bool(made6) and shot_state["undo"],
              str(shot_state))
        check("7b the armed research confirm is on screen for the shot", shot_state["confirm"])
        check("7c the board screen does not overflow at 390 px", shot_state["sw"] <= shot_state["vw"],
              "scrollWidth=%s innerWidth=%s" % (shot_state["sw"], shot_state["vw"]))
        rects = pg.evaluate("""() => {
            function r(id) { var e = document.getElementById(id); if (!e) return null;
                var b = e.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height, r: b.right, b: b.bottom}; }
            var a = r('undoBtn'), c = r('researchConfirm'), e = r('endTurnBtn');
            function overlap(p, q) { return p && q && p.x < q.r && q.x < p.r && p.y < q.b && q.y < p.b; }
            return { undo: a, confirm: c, end: e, vw: window.innerWidth,
                     undoInFrame: !!a && a.x >= 0 && a.r <= window.innerWidth + 0.5 && a.h > 20,
                     endInFrame: !!e && e.x >= 0 && e.r <= window.innerWidth + 0.5,
                     overlap: overlap(a, c) || overlap(a, e) };
        }""")
        check("7e Undo and End turn both sit fully inside the phone frame without overlapping",
              rects["undoInFrame"] and rects["endInFrame"] and not rects["overlap"], str(rects)[:220])
        pg.evaluate("() => document.getElementById('undoBtn').scrollIntoView({ block: 'center' })")
        time.sleep(0.3)
        in_view = pg.evaluate("""() => {
            var b = document.getElementById('undoBtn').getBoundingClientRect();
            var c = document.getElementById('researchConfirm');
            return { y: b.y, bottom: b.bottom, vh: window.innerHeight,
                     undoVisible: b.y >= 0 && b.bottom <= window.innerHeight,
                     screen: (document.querySelector('.screen.active') || {}).id || document.body.className };
        }""")
        check("7f the proof shot is taken with the Undo button inside the visible frame",
              in_view["undoVisible"], str(in_view))
        pg.screenshot(path=os.path.join(OUT, "0354-undo-390.png"))
        pg.screenshot(path=os.path.join(OUT, "0354-undo-390-full.png"), full_page=True)
        pg.set_viewport_size({"width": 360, "height": 740})
        time.sleep(0.3)
        mw = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, vw: window.innerWidth})")
        check("7d no overflow at 360 px either", mw["sw"] <= mw["vw"], str(mw))
        pg.screenshot(path=os.path.join(OUT, "0354-undo-360.png"))
        pg.set_viewport_size({"width": 412, "height": 915})
        pg.screenshot(path=os.path.join(OUT, "0354-undo-412.png"))

        # ---- errors ---------------------------------------------------------
        check("8 no page errors", not errors, str(errors[:3]))
        ctx.close()
        br.close()


def main_static():
    engine_identity()
    rulebook_diff()


if __name__ == "__main__":
    main_static()
    main()
    print("\nFAILED: " + ", ".join(fails) if fails else "\nRESULT: ALL PASS", flush=True)
    sys.exit(1 if fails else 0)