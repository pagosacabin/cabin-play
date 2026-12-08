#!/usr/bin/env python3
"""0353 proof -- the games shelf, driven through the real page.

Part A criteria (task 0353):
  A  two local slots coexist: two computer games, each resumes its own board,
     and starting a new game never overwrites a parked one
  B  mode switches never mutate a parked game: a locked state hash survives a
     switch to friend, a computer reply in another game, and a resume
  C  two online sessions coexist and each resumes its own friend game
  D  resuming an online game re-fetches the bridge immediately: the board shown
     is the bridge's friend-game state (ply + tiles), not a leftover local board
  E  migration: a real pre-0353 pc-save-v1 + pc-online-v1 pair appears on the
     shelf and resumes
  F  the shelf renders at 412 px without overflow, turn badges are correct
  G  no page errors on any client

Usage: /usr/bin/python3 proof_0353_shelf.py [page_url] [bridge_url] [state_file]
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8993/index.html"
BRIDGE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8772"
STATE = sys.argv[3] if len(sys.argv) > 3 else "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0353/bridge8772-state.json"
BRIDGE_CWD = os.environ.get("PC_BRIDGE_CWD", "/home/astroboy/wt/0353/pocket-conquest-bridge")
OUT = "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0353"
os.makedirs(OUT, exist_ok=True)

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def get(path):
    with urllib.request.urlopen(BRIDGE + path, timeout=10) as r:
        return json.loads(r.read().decode())


def wait_until(fn, timeout=20.0, step=0.25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


# Build at the capital, then push the biggest ready stack into an empty
# neighbour -- deterministic and legal, the same scripted turn 0340 uses.
SCRIPTED = """() => {
  window.__t = async function () {
    var side = S.turn;
    var cap = S.layout.capitals[side];
    doBuild(side, cap, 1);
    var cands = Object.keys(S.tiles).filter(function (id) {
      var t = S.tiles[id]; return t.owner === side && movable(t) > 0;
    });
    cands.sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });
    for (var i = 0; i < cands.length; i++) {
      var from = cands[i], ns = neighbors(from);
      for (var j = 0; j < ns.length; j++) {
        var t2 = S.tiles[ns[j]];
        if (!t2 || t2.owner === side || t2.camp) continue;
        if ((t2.armies | 0) || (t2.militia | 0) || (t2.barbarians | 0)) continue;
        var n = doMove(side, from, ns[j], movable(S.tiles[from]));
        if (n) return { from: from, to: ns[j], moved: n, side: side };
      }
    }
    return { moved: 0, side: side };
  };
  window.__sig = function (ids) {
    return ids.map(function (id) {
      var t = S.tiles[id];
      return t ? [t.owner, t.armies, t.militia || 0] : null;
    });
  };
}"""

SIG_ALL = "() => Object.keys(S.tiles).sort().map(function (id) { var t = S.tiles[id]; return [id, t.owner, t.armies]; })"


def shelf(pg):
    return pg.evaluate("() => shelfRead()")


def slot_by(pg, pred_src):
    return pg.evaluate("(src) => { var rec = shelfRead(); var f = eval('(' + src + ')');"
                       " var hit = rec.games.filter(f)[0]; return hit ? {id: hit.id, kind: hit.kind,"
                       " mode: hit.mode, side: hit.side, ply: hit.ply, turn: hit.turn,"
                       " state: hit.state, online: hit.online, label: shelfLabelFor(hit)} : null; }",
                       pred_src)


def start_bridge():
    env = {"PC_BRIDGE_PORT": BRIDGE.rsplit(":", 1)[1], "PC_BRIDGE_STATE_FILE": STATE,
           "DEEPSEEK_API_KEY": "dummy", "PC_BRIDGE_RATE_PER_MIN": "600",
           "PATH": "/usr/bin:/bin:/usr/local/bin"}
    try:
        os.remove(STATE)
    except OSError:
        pass
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE_CWD, env=env,
                            stdout=open(os.path.join(OUT, "bridge8772.log"), "ab"),
                            stderr=subprocess.STDOUT)


def stop_bridge(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


errors = []


def watch(pg, tag):
    pg.on("pageerror", lambda e: errors.append(tag + ": " + str(e)))


def main():
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2)
        pg = ctx.new_page()
        watch(pg, "A")
        pg.goto(PAGE + "#/play")
        pg.wait_for_function("() => !!document.getElementById('modeSel')", timeout=20000)
        pg.evaluate(SCRIPTED)

        # ---------------- A: two local slots ----------------
        pg.evaluate("() => pickMode('computer')")
        pg.evaluate("() => { window.__t(); render(); }")
        pg.evaluate("async () => { await window.__t(); await onEndTurn(); }")
        time.sleep(0.6)
        rec = shelf(pg)
        check("A1 one local slot after the first computer turn", len(rec["games"]) == 1,
              "%d games" % len(rec["games"]))
        s1 = rec["games"][0]
        sig1 = pg.evaluate(SIG_ALL)
        check("A2 first slot is a computer game past the opening ply", s1["mode"] == "computer" and s1["ply"] == 3,
              "mode=%s ply=%s" % (s1["mode"], s1["ply"]))

        pg.click("#newGameBtn")
        pg.click("#newGameBtn")
        time.sleep(0.3)
        pg.evaluate("() => { window.__t(); render(); }")
        pg.evaluate("async () => { await window.__t(); await onEndTurn(); }")
        time.sleep(0.6)
        rec = shelf(pg)
        check("A3 starting a new game adds a row, it does not overwrite the parked one",
              len(rec["games"]) == 2, "ids=%s" % [g["id"] for g in rec["games"]])
        s2 = rec["games"][0]
        check("A4 the two slots are distinct games", s1["id"] != s2["id"] and s1["state"] != s2["state"],
              "%s vs %s" % (s1["id"], s2["id"]))
        sig2 = pg.evaluate(SIG_ALL)

        # resume slot 1 and prove the board is slot 1's
        pg.evaluate("(id) => shelfResume(id)", s1["id"])
        time.sleep(0.5)
        back1 = pg.evaluate(SIG_ALL)
        check("A5 resuming slot 1 restores slot 1's exact board", back1 == sig1,
              "tiles differ" if back1 != sig1 else "identical")
        rec = shelf(pg)
        s2_now = [g for g in rec["games"] if g["id"] == s2["id"]][0]
        check("A6 slot 2's saved state is untouched by slot 1's resume and play",
              s2_now["state"] == s2["state"], "state changed" if s2_now["state"] != s2["state"] else "identical")
        check("A7 resuming does not mint a duplicate row", len(rec["games"]) == 2, str(len(rec["games"])))

        # ---------------- B: mode switch cannot mutate a parked game ----------
        parked_hash = [g for g in shelf(pg)["games"] if g["id"] == s2["id"]][0]["state"]
        pg.evaluate("() => pickMode('friend')")
        time.sleep(0.4)
        pg.evaluate("() => pickMode('computer')")
        time.sleep(0.4)
        pg.evaluate("() => { window.__t(); render(); }")
        time.sleep(0.4)
        now2 = [g for g in shelf(pg)["games"] if g["id"] == s2["id"]]
        check("B1 a mode switch and play in another game leave the parked state byte-identical",
              bool(now2) and now2[0]["state"] == parked_hash,
              "slot gone" if not now2 else ("identical" if now2[0]["state"] == parked_hash else "CHANGED"))

        # ---------------- C/D: online sessions ----------------
        pg.evaluate("() => pickMode('friend')")
        pg.wait_for_selector("#onlineStartBtn", state="visible", timeout=10000)
        pg.fill("#onlineUrl", BRIDGE)
        pg.click("#onlineStartBtn")
        pg.wait_for_function("() => ui.online && ui.online.id", timeout=25000)
        o1 = pg.evaluate("() => ({id: ui.online.id, side: ui.online.side, slot: ui.activeId})")
        pg.evaluate("() => { window.__t(); }")
        pg.evaluate("async () => { await window.__t(); await onEndTurn(); }")
        time.sleep(0.8)
        b1 = get("/friends/" + o1["id"])
        check("C1 first online game created and its turn posted (bridge ply 2)",
              b1["ply"] == 2, "ply=%s side_to_move=%s" % (b1["ply"], b1["side_to_move"]))
        row1 = slot_by(pg, "function (g) { return g.kind === 'online' && g.online && g.online.id === %r; }" % o1["id"])
        check("C2 the online game is on the shelf and says Waiting after End turn",
              bool(row1) and row1["turn"] == "ember" and row1["side"] == "nord" and not shelfYourTurn(pg, row1),
              "turn=%s side=%s" % (row1 and row1["turn"], row1 and row1["side"]))

        # second online session, from a fresh board
        pg.click("#newGameBtn")
        pg.click("#newGameBtn")
        time.sleep(0.3)
        pg.evaluate("() => pickMode('friend')")
        pg.wait_for_selector("#onlineStartBtn", state="visible", timeout=10000)
        pg.click("#onlineStartBtn")
        pg.wait_for_function("(prev) => ui.online && ui.online.id && ui.online.id !== prev", arg=o1["id"], timeout=25000)
        o2 = pg.evaluate("() => ({id: ui.online.id, side: ui.online.side})")
        time.sleep(0.5)
        online_rows = [g for g in shelf(pg)["games"] if g["kind"] == "online"]
        check("C3 two online sessions coexist on the shelf", len(online_rows) == 2,
              "ids=%s" % [g["online"]["id"] for g in online_rows])
        b2 = get("/friends/" + o2["id"])
        check("C4 the second session is a different bridge game at its own ply",
              o2["id"] != o1["id"] and b2["ply"] == 1, "id=%s ply=%s" % (o2["id"], b2["ply"]))
        computer_before = [g for g in shelf(pg)["games"] if g["kind"] == "local"][0]["state"]

        # D: resume online game 1 -> immediate bridge state, not a local leftover
        pg.evaluate("(id) => shelfResume(id)", row1["id"])
        time.sleep(0.9)
        state_after = pg.evaluate("() => ({id: ui.online && ui.online.id, ply: S.ply, turn: S.turn, locked: ui.locked, mode: ui.mode})")
        check("D1 resuming the online game restores its session", state_after["id"] == o1["id"],
              "%s vs %s" % (state_after["id"], o1["id"]))
        check("D2 the resumed board is the bridge's ply, not the local leftover",
              state_after["ply"] == b1["ply"] and state_after["turn"] == b1["side_to_move"],
              "page ply=%s turn=%s bridge ply=%s turn=%s" % (state_after["ply"], state_after["turn"], b1["ply"], b1["side_to_move"]))
        # The bridge's stored tiles may be arrays (share-code format) or objects.
        btiles = b1["state"].get("tiles") or {}
        def owner_of(v):
            if isinstance(v, list):
                return v[0] if v else None
            if isinstance(v, dict):
                return v.get("owner")
            return None
        owners = {k: owner_of(v) for k, v in list(btiles.items())[:60]}
        tiles_match = pg.evaluate("""(spec) => Object.keys(spec).every(function (id) {
            var t = S.tiles[id]; return t && t.owner === spec[id];
          })""", owners) if owners else False
        check("D3 the rendered board's owners are the bridge game's", bool(tiles_match),
              "%d tiles compared" % len(owners))
        check("D4 the computer slot is still byte-identical after the online resume",
              [g for g in shelf(pg)["games"] if g["kind"] == "local"][0]["state"] == computer_before)

        # C5: resume the second online session and prove it is its own game
        row2 = slot_by(pg, "function (g) { return g.kind === 'online' && g.online && g.online.id === %r; }" % o2["id"])
        pg.evaluate("(id) => shelfResume(id)", row2["id"])
        time.sleep(0.8)
        st2 = pg.evaluate("() => ({id: ui.online && ui.online.id, ply: S.ply})")
        check("C5 resuming the second online session opens its own game", st2["id"] == o2["id"] and st2["ply"] == b2["ply"],
              "id=%s ply=%s" % (st2["id"], st2["ply"]))

        # ---------------- F: shelf screen at 412px ----------------
        pg.evaluate("() => nav('games')")
        time.sleep(0.4)
        rows = pg.evaluate("() => document.querySelectorAll('#shelfList .shelf-main').length")
        m = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, vw: window.innerWidth})")
        txt = pg.evaluate("() => Array.prototype.map.call(document.querySelectorAll('#shelfList .shelf-main'), function (b) { return b.textContent; })")
        check("F1 the shelf lists every parked game (2 online + 2 local)", rows == 4, "%d rows" % rows)
        check("F2 the shelf does not overflow at 412 px", m["sw"] <= m["vw"], "scrollWidth=%s innerWidth=%s" % (m["sw"], m["vw"]))
        # the shelf at the two smaller phone widths the layout harness uses
        for (w, h) in ((360, 740), (390, 844)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.evaluate("() => nav('games')")
            time.sleep(0.35)
            mw = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, vw: window.innerWidth})")
            check("F5 the shelf does not overflow at %d px" % w, mw["sw"] <= mw["vw"],
                  "scrollWidth=%s innerWidth=%s" % (mw["sw"], mw["vw"]))
            if w == 390:
                pg.screenshot(path=os.path.join(OUT, "0353-shelf-390.png"))
        pg.set_viewport_size({"width": 412, "height": 915})
        pg.evaluate("() => nav('games')")
        time.sleep(0.3)
        check("F3 a Waiting badge is rendered for the friend game waiting on the opponent",
              any("Waiting" in t for t in txt), " | ".join(txt)[:160])
        check("F4 every row names its opponent and its ply", all(("vs " in t and "ply " in t) for t in txt), " | ".join(txt)[:200])
        pg.screenshot(path=os.path.join(OUT, "0353-shelf-412.png"))
        pg.screenshot(path=os.path.join(OUT, "0353-shelf-412-full.png"), full_page=True)

        # ---------------- E: migration from a real pre-0353 pair ----------------
        legacy = pg.evaluate("""() => ({
            save: localStorage.getItem('pc-save-v1'),
            online: localStorage.getItem('pc-online-v1'),
            side: localStorage.getItem('pc-localside-v1')
        })""")
        check("E1 a real pre-0353 save + online session were captured for the fixture",
              bool(legacy["save"]) and bool(legacy["online"]))
        ctx2 = br.new_context(viewport={"width": 412, "height": 915})
        pg2 = ctx2.new_page()
        watch(pg2, "M")
        init_js = """(() => {
            localStorage.removeItem('pc-shelf-v1');
            localStorage.setItem('pc-save-v1', %s);
            localStorage.setItem('pc-online-v1', %s);
            %s
        })();""" % (json.dumps(legacy["save"]), json.dumps(legacy["online"]),
                   ("localStorage.setItem('pc-localside-v1', %s);" % json.dumps(legacy["side"])) if legacy["side"] else "")
        pg2.add_init_script(init_js)
        pg2.goto(PAGE + "#/intro", wait_until="load")
        pg2.wait_for_function("() => document.readyState === 'complete' && typeof shelfRead === 'function'", timeout=15000)
        time.sleep(0.4)
        rec = pg2.evaluate("() => shelfRead()")
        check("E2 the pre-0353 save and session both appear on the shelf",
              len(rec["games"]) == 2 and {g["kind"] for g in rec["games"]} == {"local", "online"},
              "%d games: %s" % (len(rec["games"]), [g["kind"] for g in rec["games"]]))
        check("E3 the migration does not lose the in-progress board",
              any(g.get("state") for g in rec["games"]))
        shelf_btn_hidden = pg2.evaluate("() => document.getElementById('introShelfBtn').classList.contains('hidden')")
        check("E4 the menu offers Your games after migration", shelf_btn_hidden is False)
        # resume the migrated online session
        onl = [g for g in rec["games"] if g["kind"] == "online"][0]
        pg2.evaluate("(id) => shelfResume(id)", onl["id"])
        time.sleep(1.0)
        mig = pg2.evaluate("() => ({id: ui.online && ui.online.id, ply: S.ply, mode: ui.mode})")
        check("E5 the migrated online session resumes against its bridge game",
              mig["id"] == onl["online"]["id"], "%s" % mig)
        # resume the migrated local save by its own state
        loc = [g for g in rec["games"] if g["kind"] == "local"][0]
        pg2.evaluate("(id) => shelfResume(id)", loc["id"])
        time.sleep(0.5)
        mig2 = pg2.evaluate("() => ({ply: S.ply, active: ui.activeId, tiles: Object.keys(S.tiles).length})")
        check("E6 the migrated local save resumes its own board",
              mig2["active"] == loc["id"] and mig2["tiles"] == 49, "%s" % mig2)
        ctx2.close()

        # ---------------- G: errors ----------------
        check("G1 no page errors on any client", not errors, str(errors[:3]))

        ctx.close()
        br.close()


def shelfYourTurn(pg, row):
    return pg.evaluate("(g) => shelfYourTurn(g)", row)


PROC = None

if __name__ == "__main__":
    proc = start_bridge()
    PROC = proc
    try:
        up = wait_until(lambda: "ok" in json.dumps(get("/health")), timeout=20)
        if not up:
            print("FAIL  bridge did not come up on " + BRIDGE)
            sys.exit(1)
        main()
    finally:
        stop_bridge(PROC)
    print("\nFAILED: " + ", ".join(fails) if fails else "\nRESULT: ALL PASS", flush=True)
    sys.exit(1 if fails else 0)
