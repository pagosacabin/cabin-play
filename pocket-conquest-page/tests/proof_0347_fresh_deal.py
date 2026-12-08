#!/usr/bin/env python3
"""0347 proof -- a start deals a fresh random board unless a game is in progress.

Drives the page's own code headless (Playwright/Chromium) through the reported
flow and the sibling start paths:

  A  a boot board is untouched (boardTouched() === false)
  B  MENU "New Game" (introPlayBtn) alone does not deal — backing out of the
     opponent screen must not destroy or replace a board
  C  MENU New Game -> opponent card, three times from untouched boards: the
     dealer runs each time and the three capital pairs are not all identical
  D  three consecutive online starts from an untouched board: the dealer runs and
     each POSTed payload carries a new layout
  E  an in-progress board (a real move + End turn through the page's own
     doMove/endPly) is adopted unchanged by an online start: the POSTed layout is
     byte-equal to the board's layout and no new deal happened
  F  a finished board (winner set) is not carried into a start: it deals fresh
  G  the in-game New game button (two-tap -> resetGame) always deals fresh
  H  no page errors

Usage: /usr/bin/python3 proof_0347_fresh_deal.py <index.html> <out-dir> [label]
"""
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

PAGE_FILE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "index.html")
OUT_DIR = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else "out_0347")
LABEL = sys.argv[3] if len(sys.argv) > 3 else "run"
PORT = int(os.environ.get("PC_0347_PORT", "8999"))
os.makedirs(OUT_DIR, exist_ok=True)

fails, checks, postings = [], [], []


def payload_caps(state):
    """Capital tiles as "nord/ember" from a POSTed state payload."""
    caps = {}
    for tid, t in (state.get("board") or {}).items():
        if t.get("terrain") == "capital" and t.get("owner") in ("nord", "ember"):
            caps[t["owner"]] = tid
    return "%s/%s" % (caps.get("nord"), caps.get("ember"))


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# Instrument: count deals and remember each dealt layout's capitals.
SPY = """() => {
  window.__deals = 0; window.__dealt = [];
  var _ns = newState;
  newState = function (l) { window.__deals++; var s = _ns(l); window.__dealt.push(caps(s)); return s; };
  function caps(s) { return s.layout.capitals.nord + "/" + s.layout.capitals.ember; }
  window.__caps = function () { return caps(S); };
  window.__snap = function () {
    var spent = 0, imm = 0, techs = 0;
    Object.keys(S.tiles).forEach(function (id) { spent += S.tiles[id].spent | 0; imm += S.tiles[id].immobile | 0; });
    techs = (S.techs.nord || []).length + (S.techs.ember || []).length;
    return {ply: S.ply, gold: S.gold.nord + "/" + S.gold.ember, winner: S.winner,
            techs: techs, spent: spent, immobile: imm, touched: (typeof boardTouched === "function" ? boardTouched() : null),
            caps: caps(S), layout: JSON.stringify(S.layout)};
  };
}"""

BASE = "http://127.0.0.1:%d/%s" % (PORT, os.path.basename(PAGE_FILE))
srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                       cwd=os.path.dirname(PAGE_FILE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)


def stub(route, request):
    """A stand-in bridge: records every POSTed state, answers like /friends."""
    if request.method == "POST":
        body = json.loads(request.post_data or "{}")
        postings.append(body.get("state", {}))
        n = len(postings)
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "id": "stub%02d" % n, "ply": 1, "invite": "invite-%d" % n,
            "tokens": {"nord": "tok-%d" % n}}))
    else:
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ply": 1}))


try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 412, "height": 915})
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/friends**", stub)
        pg.goto(BASE + "#/intro", wait_until="load")
        pg.wait_for_timeout(500)
        pg.evaluate(SPY)

        # A -- the boot board is untouched
        boot = pg.evaluate("__snap()")
        check("A boot board is untouched (boardTouched() false)", boot["touched"] is False, json.dumps(boot))
        check("A boot board is a full deal (ply 1, 10/10 gold, no techs)",
              boot["ply"] == 1 and boot["gold"] == "10/10" and boot["techs"] == 0, json.dumps(boot))

        # B -- the New Game tap alone deals nothing
        d0, c0 = pg.evaluate("[__deals, __caps()]")
        pg.click("#introPlayBtn"); pg.wait_for_timeout(250)
        check("B New Game tap opens the opponent screen", pg.evaluate("!document.getElementById('screen-play').classList.contains('hidden')"), pg.evaluate("location.hash"))
        d1, c1 = pg.evaluate("[__deals, __caps()]")
        check("B New Game tap alone does not deal", d0 == d1 and c0 == c1, "deals %s->%s caps %s->%s" % (d0, d1, c0, c1))

        # C -- three untouched MENU New Game -> opponent-card starts
        seq = []
        for i in range(3):
            if i:
                pg.click("#gameMenuBtn"); pg.wait_for_timeout(250)
                pg.click("#introPlayBtn"); pg.wait_for_timeout(250)
            db = pg.evaluate("__deals")
            pg.click('.opp-card[data-mode="computer"]'); pg.wait_for_timeout(350)
            da = pg.evaluate("__deals")
            snap = pg.evaluate("__snap()")
            seq.append({"deals": da - db, "caps": snap["caps"], "ply": snap["ply"], "touched": snap["touched"]})
        check("C each untouched opponent-card start ran the dealer",
              all(s["deals"] == 1 for s in seq), json.dumps(seq))
        check("C the three deals are not all the same capitals",
              len({s["caps"] for s in seq}) > 1, json.dumps([s["caps"] for s in seq]))
        check("C each start landed on a fresh untouched board",
              all(s["ply"] == 1 and s["touched"] is False for s in seq), json.dumps(seq))

        # D -- three consecutive online starts from an untouched board
        pg.evaluate("() => { document.getElementById('onlineUrl').value = 'http://stub.local'; }")
        seq = []
        for i in range(3):
            # No pre-deal here: the state left by the previous start is what the
            # page hands the next one, so a reused board shows up as deals == 0.
            postings.clear()
            db = pg.evaluate("__deals")
            pg.evaluate("() => { onlineStart(); }"); pg.wait_for_timeout(400)
            da = pg.evaluate("__deals")
            check("D online start %d POSTed exactly one state" % (i + 1), len(postings) == 1, "n=%d" % len(postings))
            if postings:
                seq.append({"deals": da - db, "caps": payload_caps(postings[0])})
        check("D each untouched online start ran the dealer", all(s["deals"] == 1 for s in seq), json.dumps(seq))
        check("D the three POSTed layouts are not all identical", len({s["caps"] for s in seq}) > 1, json.dumps([s["caps"] for s in seq]))

        # E -- an in-progress board is adopted unchanged by an online start
        pg.evaluate("""() => {
          S = newState(); ui.mode = "friend"; markModePanes();
          var from = S.layout.capitals[S.turn];
          var to = Object.keys(S.tiles).filter(function (id) {
            return id !== from && manhattan(from, id) === 1;
          })[0];
          window.__move = {from: from, to: to};
          doMove(S.turn, from, to, 1);
          endPly();
        }""")
        pg.wait_for_timeout(300)
        live = pg.evaluate("__snap()")
        check("E the move left a touched, in-progress board", live["touched"] is True and live["ply"] > 1, json.dumps(live))
        live_payload = pg.evaluate("statePayload('nord')")
        postings.clear()
        db = pg.evaluate("__deals")
        pg.evaluate("() => { onlineStart(); }"); pg.wait_for_timeout(400)
        da = pg.evaluate("__deals")
        check("E an in-progress online start does not deal", da == db, "deals %s->%s" % (db, da))
        same = bool(postings) and json.dumps(postings[0], sort_keys=True) == json.dumps(live_payload, sort_keys=True)
        check("E the POSTed state is the board's own statePayload, byte-equal", same,
              "moved %s, caps %s" % (pg.evaluate("__move"), payload_caps(postings[0]) if postings else None))

        # F -- a finished board is not carried into a start
        pg.evaluate("""() => {
          S = newState(); S.winner = "nord"; S.ply = 30;
          ui.mode = "computer"; markModePanes(); render();
          window.__finishedCaps = __caps();
        }""")
        db = pg.evaluate("__deals")
        pg.evaluate("() => { nav('intro'); }"); pg.wait_for_timeout(250)
        pg.evaluate("() => { nav('play'); }"); pg.wait_for_timeout(250)
        pg.click('.opp-card[data-mode="computer"]'); pg.wait_for_timeout(350)
        da = pg.evaluate("__deals")
        snap = pg.evaluate("__snap()")
        check("F a finished board deals fresh on an opponent-card start", da == db + 1 and snap["winner"] is None, json.dumps(snap))

        # G -- the in-game New game button still always deals
        pg.evaluate("() => { ui.newGameArmed = true; }")
        db = pg.evaluate("__deals")
        pg.click("#newGameBtn"); pg.wait_for_timeout(300)
        da = pg.evaluate("__deals")
        check("G the New game button deals fresh", da == db + 1, "deals %s->%s" % (db, da))

        # H -- no page errors
        check("H no page errors", len(errors) == 0, "; ".join(errors[:3]))

        pg.evaluate("() => { location.hash = '#/intro'; }"); pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(OUT_DIR, "menu-%s.png" % LABEL))
        br.close()
finally:
    srv.terminate()

summary = {"page": PAGE_FILE, "label": LABEL, "checks": [{"name": n, "ok": o, "detail": d} for n, o, d in checks],
           "fails": fails, "postings": len(postings)}
with open(os.path.join(OUT_DIR, "proof_0347_%s.json" % LABEL), "w") as f:
    json.dump(summary, f, indent=1)
print("\n%s: %d checks, %d FAIL: %s" % (LABEL, len(checks), len(fails), ", ".join(fails) or "none"))
sys.exit(1 if fails else 0)
