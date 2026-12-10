#!/usr/bin/env python3
"""0352 proof -- friend mode never renders the opponent's view.

The bug: `humanSide()` returned `S.turn` in friend mode (a pass-and-play
leftover), so after End turn the whole board re-rendered as the OPPONENT's fog,
revealed tiles and capital. Friend play is one player per device, so the view
must stay pinned to the local side.

Everything here is driven through the real page: `pickMode`, the End turn
button, the share-code load box, and the online Start button against a real
bridge. No page internals are stubbed for the four view checks.

  A  code mode, creation: Nordhold's view is pinned (localSide=nord), the foe
     capital is a fog tile
  B  code mode, after End turn: S.turn is Ember but the board still renders
     Nordhold's revealed set -- and that set is demonstrably not Ember's -- the
     foe capital stays hidden, "Your turn is done" is on the panel, screenshot
  C  code load: the returned code flips the view to the side to move (Ember),
     and ending Ember's turn does not flip it back
  D  online: after A submits a move, A's waiting board keeps rendering
     ui.online.side's view (real bridge, two browser contexts)
  E  computer mode: humanSide() stays "nord" and the render is unchanged
  F  legacy save with no pinned side: falls back to the old turn-following view
     and the page does not error
  G  no page errors anywhere

Usage: /usr/bin/python3 proof_0352_friend_view.py [page_url] [bridge_url] [state_file] [outdir]
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8998/index.html"
BRIDGE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8772"
STATE = sys.argv[3] if len(sys.argv) > 3 else "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0352-bridge-state.json"
OUT = sys.argv[4] if len(sys.argv) > 4 else "."
BRIDGE_CWD = os.environ.get("PC_BRIDGE_CWD",
                            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pocket-conquest-bridge"))

FAILS = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    print(("PASS  " if ok else "FAIL  ") + name + ("  [" + str(detail) + "]" if detail else ""), flush=True)
    if not ok:
        FAILS.append(name)


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_page_server(port):
    return subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                            cwd=os.path.dirname(os.path.abspath(__file__)),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def served_md5(url):
    import hashlib
    with urllib.request.urlopen(url, timeout=10) as r:
        return hashlib.md5(r.read()).hexdigest()


def start_bridge(port):
    env = {"PC_BRIDGE_PORT": str(port), "PC_BRIDGE_STATE_FILE": STATE, "DEEPSEEK_API_KEY": "dummy",
           "PC_BRIDGE_RATE_PER_MIN": "6000", "PC_BRIDGE_RATE_BURST": "2000",
           "PATH": "/usr/bin:/bin:/usr/local/bin"}
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE_CWD, env=env,
                            stdout=open("/tmp/0352-bridge.log", "ab"), stderr=subprocess.STDOUT)


def stop(proc):
    if not proc:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


# --- in-page probes -------------------------------------------------------
VIEW_JS = """() => {
  var revealed = Array.prototype.map.call(
      document.querySelectorAll('#board .tile:not(.fog)'),
      function (el) { return el.getAttribute('data-tile'); }).sort();
  var exp = {};
  ['nord', 'ember'].forEach(function (s) {
    exp[s] = Object.keys(S.tiles).filter(function (id) { return isRevealed(s, id); }).sort();
  });
  var caps = (S.layout && S.layout.capitals) || {};
  function tileCls(id) {
    var el = document.querySelector('#board .tile[data-tile="' + id + '"]');
    return el ? el.className : null;
  }
  return {
    mode: ui.mode, turn: S.turn, ply: S.ply, locked: ui.locked,
    humanSide: humanSide(), localSide: ui.localSide || null,
    online: ui.online ? { side: ui.online.side, id: ui.online.id } : null,
    rendered: revealed, expected: exp,
    nordCap: caps.nord || null, emberCap: caps.ember || null,
    emberCapClass: caps.ember ? tileCls(caps.ember) : null,
    nordCapClass: caps.nord ? tileCls(caps.nord) : null,
    fogTiles: document.querySelectorAll('#board .tile.fog').length,
    friendStatus: (document.getElementById('friendStatus') || {}).textContent || '',
    selPanel: (document.getElementById('selPanel') || {}).textContent || '',
    badge: (document.getElementById('modeBadge') || {}).textContent || '',
    banner: (document.querySelector('.banner') || {}).textContent || '',
    endTurnLabel: (document.getElementById('endTurnBtn') || {}).textContent || ''
  };
}"""


def view(p):
    return p.evaluate(VIEW_JS)


def wait_turn(p, side, timeout=15000):
    p.wait_for_function("s => S && S.turn === s", arg=side, timeout=timeout)


def main():
    # Serve THIS tree on a free port and prove the server we talk to is serving
    # this file: a stale server left behind by an earlier run would otherwise
    # hand the harness a different page (and pass or fail for the wrong reason).
    import hashlib
    local_md5 = hashlib.md5(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb").read()).hexdigest()
    port = free_port()
    srv = start_page_server(port)
    url = "http://127.0.0.1:%d/index.html" % port
    bport = free_port()
    br = start_bridge(bport)
    bridge_url = "http://127.0.0.1:%d" % bport
    time.sleep(2.0)
    got = served_md5(url)
    print("page server %s md5=%s local md5=%s" % (url, got, local_md5), flush=True)
    if got != local_md5:
        stop(br); stop(srv)
        print("RESULT: FAIL -> the page server is not serving this tree")
        return 1
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            errs = {}

            def ctx(name):
                c = browser.new_context(viewport={"width": 412, "height": 915})
                pg = c.new_page()
                errs[name] = []
                pg.on("pageerror", lambda e: errs[name].append(str(e)))
                pg.on("console", lambda m: errs[name].append("console:" + m.text) if m.type == "error" else None)
                return c, pg

            # ---------- A/B: code mode, creation then End turn --------------
            ca, pa = ctx("code")
            pa.goto(url, wait_until="load")
            pa.wait_for_function("() => typeof pickMode === 'function'", timeout=20000)
            pa.evaluate("() => pickMode('friend')")
            pa.wait_for_function("() => ui.mode === 'friend' && !!S && ui.locked === false", timeout=10000)
            a0 = view(pa)
            check("A mode=friend, localSide pinned to Nordhold",
                  a0["mode"] == "friend" and a0["localSide"] == "nord" and a0["humanSide"] == "nord",
                  "mode=%s localSide=%s humanSide=%s turn=%s" % (a0["mode"], a0["localSide"], a0["humanSide"], a0["turn"]))
            check("A board renders Nordhold's revealed set at creation",
                  a0["rendered"] == a0["expected"]["nord"], "%d/%d tiles" % (len(a0["rendered"]), len(a0["expected"]["nord"])))
            check("A the two views differ (the test can tell them apart)",
                  a0["expected"]["nord"] != a0["expected"]["ember"],
                  "nord=%d ember=%d" % (len(a0["expected"]["nord"]), len(a0["expected"]["ember"])))
            check("A foe capital is a fog tile at creation",
                  a0["emberCapClass"] is not None and "fog" in (a0["emberCapClass"] or "").split(),
                  "emberCap=%s class=%s" % (a0["emberCap"], a0["emberCapClass"]))

            pa.click("#endTurnBtn")
            pa.wait_for_function("() => ui.locked === true && S.turn === 'ember'", timeout=10000)
            b0 = view(pa)
            check("B End turn flips S.turn to Ember and locks input",
                  b0["turn"] == "ember" and b0["locked"] is True, "turn=%s locked=%s" % (b0["turn"], b0["locked"]))
            check("B humanSide() stays Nordhold after End turn (the fix)",
                  b0["humanSide"] == "nord", "humanSide=%s localSide=%s" % (b0["humanSide"], b0["localSide"]))
            check("B board still renders Nordhold's fog set, not Ember's",
                  b0["rendered"] == b0["expected"]["nord"] and b0["rendered"] != b0["expected"]["ember"],
                  "rendered=%d nord=%d ember=%d" % (len(b0["rendered"]), len(b0["expected"]["nord"]), len(b0["expected"]["ember"])))
            check("B foe capital still hidden after End turn",
                  "fog" in (b0["emberCapClass"] or "").split(" "),
                  "class=%s" % b0["emberCapClass"])
            check("B own capital still revealed after End turn",
                  b0["nordCapClass"] is not None and "fog" not in (b0["nordCapClass"] or "").split(" "),
                  "class=%s" % b0["nordCapClass"])
            check("B 'Code ready' + 'Your turn is done' are shown",
                  "Code ready" in b0["friendStatus"] and "Your turn is done" in b0["selPanel"],
                  b0["friendStatus"][:48])
            check("B fog tiles actually exist (the check is not vacuous)", b0["fogTiles"] > 0, "fog tiles=%d" % b0["fogTiles"])
            # The screenshot claim is that the board AND the "Your turn is done"
            # panel are visible at 412px. The phone is taller than the sheet, so
            # take the full-page shot (everything in frame) and then measure the
            # panel after scrolling it into view.
            pa.screenshot(path=os.path.join(OUT, "0352-code-endturn-412.png"), full_page=True)
            pa.screenshot(path=os.path.join(OUT, "0352-code-endturn-412-viewport.png"))
            pa.evaluate("() => document.getElementById('selPanel').scrollIntoView({block: 'center'})")
            pa.wait_for_timeout(300)
            boxes = pa.evaluate("""() => {
              function box(id) {
                var el = document.getElementById(id);
                if (!el) return null;
                var r = el.getBoundingClientRect();
                return {top: Math.round(r.top), bottom: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height)};
              }
              return {sel: box('selPanel'), friend: box('friendStatus'), vw: window.innerWidth, vh: window.innerHeight,
                      selText: (document.getElementById('selPanel') || {}).textContent || ''};
            }""")
            check("B 'Your turn is done' panel is on screen at 412x915",
                  boxes["sel"] and boxes["sel"]["h"] > 0 and 0 <= boxes["sel"]["top"]
                  and boxes["sel"]["bottom"] <= boxes["vh"] and "Your turn is done" in boxes["selText"],
                  "box=%s text=%r" % (json.dumps(boxes["sel"]), boxes["selText"][:60]))
            check("B the code status line reports the code is ready",
                  boxes["friend"] is not None and boxes["friend"]["h"] > 0 and "Code ready" in b0["friendStatus"],
                  "box=%s text=%r" % (json.dumps(boxes["friend"]), b0["friendStatus"][:40]))
            pa.screenshot(path=os.path.join(OUT, "0352-code-endturn-panel-412.png"))
            code_for_opponent = pa.evaluate("() => encodeState()")
            # The pinned side is this device's business: it must not ride in the
            # code the opponent receives.
            slim_keys = pa.evaluate("""() => {
              var c = encodeState();
              var b = c.slice(4).replace(/-/g, '+').replace(/_/g, '/');
              while (b.length % 4) b += '=';
              return Object.keys(JSON.parse(decodeURIComponent(escape(atob(b)))));
            }""")
            check("B the share code carries no local-side field",
                  not any("side" in k.lower() for k in slim_keys), ",".join(sorted(slim_keys)))

            # ---------- C: loading the returned code flips the view ---------
            cc, pc = ctx("load")
            pc.goto(url, wait_until="load")
            pc.wait_for_function("() => typeof pickMode === 'function'", timeout=20000)
            pc.evaluate("() => pickMode('friend')")
            pc.wait_for_function("() => ui.mode === 'friend'", timeout=10000)
            pc.fill("#friendIn", code_for_opponent)
            pc.click("#friendLoadBtn")
            pc.wait_for_function("() => !!S && S.turn === 'ember' && ui.locked === false", timeout=10000)
            c0 = view(pc)
            check("C loading the returned code pins the view to the side to move",
                  c0["humanSide"] == "ember" and c0["localSide"] == "ember",
                  "humanSide=%s localSide=%s turn=%s" % (c0["humanSide"], c0["localSide"], c0["turn"]))
            check("C the loaded phone renders Ember's own revealed set",
                  c0["rendered"] == c0["expected"]["ember"], "%d/%d tiles" % (len(c0["rendered"]), len(c0["expected"]["ember"])))
            pc.click("#endTurnBtn")
            pc.wait_for_function("() => ui.locked === true && S.turn === 'nord'", timeout=10000)
            c1 = view(pc)
            check("C Ember ending their turn does not flip their view to Nord",
                  c1["humanSide"] == "ember" and c1["rendered"] == c1["expected"]["ember"],
                  "humanSide=%s rendered=%d ember=%d" % (c1["humanSide"], len(c1["rendered"]), len(c1["expected"]["ember"])))

            # ---------- D: online, after submitting a move -------------------
            cd, pd_ = ctx("online_a")
            pd_.goto(url, wait_until="load")
            pd_.wait_for_function("() => typeof pickMode === 'function'", timeout=20000)
            pd_.evaluate("() => pickMode('friend')")
            pd_.wait_for_function("() => ui.mode === 'friend'", timeout=10000)
            pd_.fill("#onlineUrl", bridge_url)
            pd_.click("#onlineStartBtn")
            pd_.wait_for_function("() => !!ui.online && ui.online.id", timeout=30000)
            link = pd_.input_value("#onlineLink")
            check("D online game created on the bridge", bool(link) and "invite=" in link, link[:80] + "...")

            ce, pe = ctx("online_b")
            pe.goto(link, wait_until="load")
            pe.wait_for_function("() => !!ui.online && ui.online.side === 'ember'", timeout=30000)
            pe.wait_for_function("() => S && S.turn === 'nord'", timeout=30000)
            d0 = view(pe)
            check("D joiner plays Ember and renders Ember's view",
                  d0["humanSide"] == "ember" and d0["rendered"] == d0["expected"]["ember"],
                  "humanSide=%s rendered=%d" % (d0["humanSide"], len(d0["rendered"])))

            pd_.wait_for_function("() => ui.locked === false && S.turn === 'nord'", timeout=15000)
            pd_.click("#endTurnBtn")
            pd_.wait_for_function("() => S.turn === 'ember' && ui.locked === true", timeout=30000)
            d1 = view(pd_)
            check("D after submitting, the waiting board stays on ui.online.side's view",
                  d1["humanSide"] == "nord" and d1["rendered"] == d1["expected"]["nord"]
                  and d1["rendered"] != d1["expected"]["ember"],
                  "humanSide=%s online=%s rendered=%d nord=%d ember=%d" % (
                      d1["humanSide"], d1["online"], len(d1["rendered"]),
                      len(d1["expected"]["nord"]), len(d1["expected"]["ember"])))
            check("D the online badge still reads 'vs Friend · online'",
                  "Friend" in d1["badge"] and "online" in d1["badge"], d1["badge"])
            pd_.screenshot(path=os.path.join(OUT, "0352-online-waiting-412.png"))

            # ---------- E: computer mode unchanged ---------------------------
            cf, pf = ctx("computer")
            pf.goto(url, wait_until="load")
            pf.wait_for_function("() => typeof pickMode === 'function'", timeout=20000)
            pf.evaluate("() => pickMode('computer')")
            pf.wait_for_function("() => ui.mode === 'computer' && !!S", timeout=10000)
            e0 = view(pf)
            check("E computer mode: humanSide() is 'nord' before the move",
                  e0["humanSide"] == "nord" and e0["localSide"] is None,
                  "humanSide=%s localSide=%s" % (e0["humanSide"], e0["localSide"]))
            pf.click("#endTurnBtn")
            pf.wait_for_function("() => S.turn === 'nord' && !ui.busy", timeout=20000)
            e1 = view(pf)
            check("E computer mode: humanSide() is 'nord' after the computer's reply",
                  e1["humanSide"] == "nord" and e1["rendered"] == e1["expected"]["nord"],
                  "humanSide=%s rendered=%d nord=%d" % (e1["humanSide"], len(e1["rendered"]), len(e1["expected"]["nord"])))

            # ---------- F: reload mid-game, then a legacy save ---------------
            # F1: reloading the code-mode page mid-game restores the pinned view
            # (the side record travels beside the save).
            pa.reload(wait_until="load")
            pa.wait_for_function("() => typeof resumeSavedGame === 'function'", timeout=20000)
            pa.evaluate("() => resumeSavedGame()")
            pa.evaluate("() => pickMode('friend')")
            f1 = view(pa)
            check("F1 reload mid-game restores the same local view",
                  f1["localSide"] == "nord" and f1["humanSide"] == "nord" and f1["turn"] == "ember",
                  "localSide=%s humanSide=%s turn=%s" % (f1["localSide"], f1["humanSide"], f1["turn"]))

            # F2: a save with no side record (a pre-0352 save) keeps the old
            # turn-following view instead of guessing a side.
            pa.evaluate("() => storageRemove('pc-localside-v1')")
            pa.reload(wait_until="load")
            pa.wait_for_function("() => typeof resumeSavedGame === 'function'", timeout=20000)
            pa.evaluate("() => resumeSavedGame()")
            pa.evaluate("() => pickMode('friend')")
            f2 = view(pa)
            check("F2 legacy save without a pinned side falls back to the turn",
                  f2["localSide"] is None and f2["humanSide"] == f2["turn"],
                  "localSide=%s humanSide=%s turn=%s" % (f2["localSide"], f2["humanSide"], f2["turn"]))

            # ---------- G: no page errors ------------------------------------
            all_errs = {k: v for k, v in errs.items() if v}
            check("G no page errors on any client", not all_errs, json.dumps(all_errs)[:300])

            browser.close()
    finally:
        stop(br)
        stop(srv)

    print("")
    print("checks: %d, failures: %d" % (CHECKS[0], len(FAILS)))
    print("RESULT: " + ("ALL PASS" if not FAILS else "FAIL -> " + "; ".join(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
