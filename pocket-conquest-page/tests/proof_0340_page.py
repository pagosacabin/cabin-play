#!/usr/bin/env python3
"""0340 proof -- friend sessions over the bridge, driven through the real page UI.

Two clients (separate browser contexts = separate localStorage) against a live
bridge. Everything the page does is the page's own code: the creator's Start
online game button, the join link, End turn, and the 5 s poll. No codes.

  A  create: A's Start button POSTs and returns a join link (page URL + id +
     invited side's token + bridge), shown with a copy button
  B  join: B opens the link, gets the same board, and plays Ember
  C  turn 1: A moves + End turn -> bridge ply 2; B's poll shows it within one
     poll cycle (<= 10 s) with the "vs Friend - online" badge and a waiting line
  D  turn 2: B moves + End turn -> A's poll sees it; ply 3
  E  refusals: out-of-turn post 409, wrong token 403, stored ply unchanged
  F  restart: kill + restart the bridge on the same state file; both clients
     keep playing and the next turn is accepted at ply + 1
  G  finish: scripted turns (the page's own AI generating legal moves for each
     human side) until a capital falls; both clients show the winner and the
     final banner, and the bridge's stored winner matches
  H  no page errors on either client

Usage: /usr/bin/python3 proof_0340_page.py [page_url] [bridge_url] [state_file]
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8994/index.html"
BRIDGE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8770"
STATE = sys.argv[3] if len(sys.argv) > 3 else "/tmp/bridge8770-state.json"
# 0344: the bridge under test is the tree the proofs run from; the old fixed
# path stays the default so a run on 0338/0340 keeps its old behaviour.
BRIDGE_CWD = os.environ.get("PC_BRIDGE_CWD", "/home/astroboy/wt/0338/pocket-conquest-bridge")

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SEAT = "X-Seat-Token"


def get(path, token=None):
    # 0392 PC-01: a friend poll carries the caller's seat token; without one the
    # bridge answers 401 by design (there is no id-only read).
    headers = {SEAT: token} if token else {}
    req = urllib.request.Request(BRIDGE + path, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def post(path, body, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers[SEAT] = token
    req = urllib.request.Request(BRIDGE + path, data=json.dumps(body).encode(),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def bridge_status(code, body, name):
    check(name, code == 409 or code == 403 or code == 400,
          "HTTP %s %s" % (code, body.get("error")))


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


def page_state(p):
    return p.evaluate("({turn: S.turn, ply: S.ply, winner: S.winner, locked: ui.locked,"
                      " mode: ui.mode, side: ui.online && ui.online.side, id: ui.online && ui.online.id,"
                      " badge: (document.getElementById('modeBadge')||{}).textContent || '',"
                      " status: (document.getElementById('onlineStatus')||{}).textContent || ''})")


def start_bridge():
    # The harness drives turns faster than a human ever can; the production
    # limiter (60/min) is left alone and raised only for this run.
    # 0392 iteration 8: phase G polls two seats every 5 s while scripting turns,
    # which is well past the production GET bucket (120/min per IP). Raise the
    # per-IP and per-game buckets for this run too -- a 429 mid-game was the
    # harness failing, not the bridge.
    env = {"PC_BRIDGE_PORT": os.environ.get("PROOF_BRIDGE_PORT", "8770"),
           "PC_BRIDGE_STATE_FILE": STATE, "DEEPSEEK_API_KEY": "dummy",
           "PC_BRIDGE_RATE_PER_MIN": "600", "PC_BRIDGE_GET_PER_MIN": "6000",
           "PC_BRIDGE_GET_BURST": "2000", "PC_BRIDGE_GAME_PER_MIN": "6000",
           "PC_BRIDGE_GAME_BURST": "2000", "PC_BRIDGE_CREATE_PER_MIN": "600",
           "PATH": "/usr/bin:/bin:/usr/local/bin"}
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE_CWD, env=env,
                            stdout=open("/tmp/bridge8770.log", "ab"), stderr=subprocess.STDOUT)


def stop_bridge(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


errors = {"a": [], "b": []}


def main():
    global PROC
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx_a = browser.new_context()
        ctx_b = browser.new_context()
        ctx_c = browser.new_context()
        pa = ctx_a.new_page()
        pb = ctx_b.new_page()
        pa.on("pageerror", lambda e: errors["a"].append(str(e)))
        pb.on("pageerror", lambda e: errors["b"].append(str(e)))

        # 0392 iteration 8 (diagnostic): keep the last /move body each page sent,
        # so a 422 can be read against the exact board that was posted instead of
        # inferred from the resulting message.
        last_post = {"nord": None, "ember": None}

        def capture(name, page):
            def on_req(req):
                if "/move" in req.url and req.method == "POST":
                    try:
                        last_post[name] = json.loads(req.post_data or "{}")
                    except Exception:
                        last_post[name] = {"raw": (req.post_data or "")[:200]}
            page.on("request", on_req)
        capture("nord", pa)
        capture("ember", pb)

        # A scripted (not AI) turn for the first two plies and after the restart:
        # build at the capital, then move the biggest ready stack into an
        # undefended neighbour. Falls back to any owned stack, so an emptied
        # capital cannot make the harness report a false failure.
        SCRIPTED = """() => {
            window.__scriptedTurn = async function () {
                var side = S.turn;
                var cap = S.layout.capitals[side];
                var built = doBuild(side, cap, 1);
                var cands = Object.keys(S.tiles).filter(function (id) {
                  var t = S.tiles[id]; return t.owner === side && movable(t) > 0;
                });
                cands.sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });
                for (var i = 0; i < cands.length; i++) {
                  var from = cands[i];
                  var ns = neighbors(from);
                  for (var j = 0; j < ns.length; j++) {
                    var t2 = S.tiles[ns[j]];
                    if (!t2 || t2.owner === side || t2.camp) continue;
                    if ((t2.armies | 0) || (t2.militia | 0) || (t2.barbarians | 0)) continue;
                    var n = doMove(side, from, ns[j], movable(S.tiles[from]));
                    if (n) return { from: from, to: ns[j], moved: n, built: built, side: side };
                  }
                }
                return { moved: 0, built: built, side: side };
            };
        }"""

        # --- A: reach the friend pane and create the game -------------------
        # 0391 changed the way in: the opponent card is the entry (it also
        # starts the game and routes to #/game), and the friend pane lives in
        # the in-game Menu sheet, opened by the single Menu control. The old
        # pickMode('friend') + wait-for-visible path is what made this harness
        # stale: #onlineStartBtn now resolves only after the sheet is open.
        pa.goto(PAGE + "#/play")
        pa.wait_for_selector('.opp-card[data-mode="friend"]', timeout=20000)
        pa.click('.opp-card[data-mode="friend"]')
        pa.wait_for_function("() => location.hash === '#/game'", timeout=10000)
        pa.click("#barMenuBtn")
        pa.wait_for_selector("#onlineStartBtn", state="visible", timeout=10000)
        pa.fill("#onlineUrl", BRIDGE)
        pa.click("#onlineStartBtn")
        pa.wait_for_function("() => { var el = document.getElementById('onlineLink');"
                             " return el && el.value.indexOf('online=') > -1; }", timeout=25000)
        link = pa.input_value("#onlineLink")
        st = page_state(pa)
        check("A create: session minted on the bridge", bool(st["id"]), "id=%s" % st["id"])
        check("A create: join link carries a single-use invite, not a play token",
              ("invite=" in link and "token=" not in link and "bridge=" in link), link[:110] + "...")
        check("A create: the creator's own token is live (it can post its turn)",
              bool(pa.evaluate("() => !!ui.online.token && ui.online.side === 'nord'")))
        check("A create: badge says online", "online" in st["badge"], st["badge"])
        tok_n = pa.evaluate("() => ui.online.token")

        # --- B: join from the link -----------------------------------------
        pb.goto(link)
        okb = wait_until(lambda: page_state(pb)["id"] is not None, timeout=25)
        stb = page_state(pb)
        check("B join: session loaded from the link", bool(okb) and stb["side"] == "ember",
              "side=%s id=%s" % (stb["side"], stb["id"]))
        check("B join: same board (both see Nord to move at ply 1)",
              stb["turn"] == "nord" and stb["ply"] == 1, "turn=%s ply=%s" % (stb["turn"], stb["ply"]))
        check("B join: invite dropped from the URL bar", "invite=" not in pb.url, pb.url)
        # finding 1: the same link must not mint a second player token
        pc = ctx_c.new_page()
        pc.goto(link)
        again = wait_until(lambda: "already" in (pc.evaluate("(document.getElementById('onlineStatus')||{}).textContent || ''")), timeout=20)
        check("B join: a second visitor with the same link is refused",
              bool(again), pc.evaluate("(document.getElementById('onlineStatus')||{}).textContent || ''"))
        check("B join: the refused visitor has no session", pc.evaluate("() => !ui.online"))
        pc.close()

        # inject after both navigations: a goto wipes the page's globals
        pa.evaluate(SCRIPTED)
        pb.evaluate(SCRIPTED)

        # --- C: A's first turn, B sees it within one poll cycle -------------
        moved = pa.evaluate("""async () => {
            var out = await window.__scriptedTurn();
            out.turnBefore = S.turn;
            await onEndTurn();
            return out;
        }""")
        check("C turn 1: A moved a stack and ended the turn", bool(moved.get("moved")),
              "%s" % json.dumps(moved))
        st1 = get("/friends/" + st["id"], tok_n)
        check("C turn 1: bridge advanced to ply 2", st1["ply"] == 2,
              "ply=%s side=%s" % (st1["ply"], st1["side_to_move"]))
        t0 = time.time()
        seen = wait_until(lambda: page_state(pb)["ply"] >= 2 and page_state(pb)["turn"] == "ember", timeout=12)
        dt = time.time() - t0
        stbp = page_state(pb)
        check("C turn 1: B's poll showed it within one cycle (<10 s)", bool(seen) and dt < 10,
              "%.2fs ply=%s turn=%s" % (dt, stbp["ply"], stbp["turn"]))
        check("C turn 1: B is unlocked and told it is their turn",
              stbp["locked"] is False and "opponent" in stbp["status"].lower(), stbp["status"])
        # 0392 PC-04: B's view is fog-filtered, so a tile A moved a stack onto
        # is either visible to B with its new owner, or legitimately hidden from
        # B. Requiring the owner made this check assert the fog hole it was
        # meant to be disproving.
        check("C turn 1: B sees the tile A moved onto (visible, or fogged from B)",
              pb.evaluate("(id) => { var t = S.tiles[id]; return !!t && (t.owner === 'nord' || !isRevealed('ember', id)); }",
                          moved["to"]))

        # --- D: B's turn, A sees it ----------------------------------------
        movedb = pb.evaluate("""async () => {
            var out = await window.__scriptedTurn();
            out.turnBefore = S.turn;
            await onEndTurn();
            out.status = (document.getElementById('onlineStatus') || {}).textContent || '';
            return out;
        }""")
        check("D turn 2: B moved and ended the turn", bool(movedb.get("moved")), "%s" % movedb)
        t0 = time.time()
        seen = wait_until(lambda: page_state(pa)["ply"] >= 3 and page_state(pa)["turn"] == "nord", timeout=12)
        check("D turn 2: A's poll saw B's move within one cycle (<10 s)", bool(seen) and time.time() - t0 < 10,
              "%.2fs ply=%s" % (time.time() - t0, page_state(pa)["ply"]))
        check("D turn 2: A is unlocked again", page_state(pa)["locked"] is False)

        # --- E: refusals, from the pages' own tokens -----------------------
        st_now = get("/friends/" + st["id"], tok_n)
        to_move = st_now["side_to_move"]
        mover = pa if to_move == "nord" else pb
        waiter = pb if to_move == "nord" else pa
        # 0392 PC-01: the poll carries the seat token too, or it answers 401.
        POKE = """async (spec) => {
            var base = ui.online.base + '/friends/' + ui.online.id + '/move';
            var st = await (await fetch(ui.online.base + '/friends/' + ui.online.id,
              { headers: { 'X-Seat-Token': ui.online.token } })).json();
            var r = await fetch(base, { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ game: 'pocket-conquest', token: spec.forged ? 'not-a-real-token' : ui.online.token,
                                     ply: spec.relative ? st.ply + spec.relative : st.ply,
                                     state: statePayload(ui.online.side) }) });
            var b = null; try { b = await r.json(); } catch (e) {}
            return { status: r.status, error: (b && b.error) || '', ply: st.ply };
        }"""
        stale = mover.evaluate(POKE, {"relative": 0})          # right token, ply not advanced
        outofturn = waiter.evaluate(POKE, {"relative": 1})     # wrong side, right ply
        forged = mover.evaluate(POKE, {"relative": 1, "forged": True})
        check("E refusal: stale ply from the side to move is 409", stale["status"] == 409, "%s" % stale)
        check("E refusal: out-of-turn post with a real token is 409",
              outofturn["status"] == 409, "%s" % outofturn)
        check("E refusal: forged token is 403", forged["status"] == 403, "%s" % forged)
        after = get("/friends/" + st["id"], tok_n)
        check("E refusal: stored game unchanged after all refusals",
              after["ply"] == st_now["ply"] and after["side_to_move"] == st_now["side_to_move"]
              and json.dumps(after["state"], sort_keys=True) == json.dumps(st_now["state"], sort_keys=True),
              "ply %s -> %s" % (st_now["ply"], after["ply"]))

        # --- E2: PC-02 forged turn refused live (acceptance 4) --------------
        # The page's own seat token, the right ply and a turn-shaped body -- the
        # only lie is the board: one of the mover's tiles is handed +5 armies
        # while `moves` is empty, so the server's replay cannot produce it. A
        # server that trusts the posted board (the pre-PC-02 behaviour) would
        # store the cheat, so this is the check that discriminates.
        FORGE = """async () => {
            var base = ui.online.base + '/friends/' + ui.online.id + '/move';
            var st = await (await fetch(ui.online.base + '/friends/' + ui.online.id,
              { headers: { 'X-Seat-Token': ui.online.token } })).json();
            var payload = statePayload(ui.online.side);
            var own = Object.keys(payload.board).filter(function (k) {
              return payload.board[k].owner === ui.online.side; });
            var tile = own[0];
            payload.board[tile].armies = (payload.board[tile].armies || 0) + 5;
            var r = await fetch(base, { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ game: 'pocket-conquest', token: ui.online.token, ply: st.ply + 1,
                                     state: payload, moves: [] }) });
            var b = null; try { b = await r.json(); } catch (e) {}
            return { status: r.status, error: (b && b.error) || '', tile: tile, ply: st.ply };
        }"""
        payer = pa if st_now["side_to_move"] == "nord" else pb
        forge = payer.evaluate(FORGE)
        check("E2 forged replay: a tampered board with the right token/ply is refused",
              forge["status"] == 422, "%s" % forge)
        check("E2 forged replay: the refusal names the replayed tile",
              "does not match the server replay" in forge["error"] and forge["tile"] in forge["error"],
              forge["error"][:150])
        still = get("/friends/" + st["id"], tok_n)
        check("E2 forged replay: stored game byte-identical after the forgery",
              json.dumps(still["state"], sort_keys=True) == json.dumps(after["state"], sort_keys=True)
              and still["ply"] == after["ply"],
              "ply %s -> %s" % (after["ply"], still["ply"]))

        # --- F: bridge restart mid-game ------------------------------------
        stop_bridge(PROC)
        time.sleep(1)
        PROC = start_bridge()
        up = wait_until(lambda: get("/friends/" + st["id"], tok_n)["ply"] == st_now["ply"], timeout=20)
        check("F restart: same game back at the same ply", bool(up),
              "ply=%s expected=%s" % (get("/friends/" + st["id"], tok_n)["ply"], st_now["ply"]))
        # the side to move is A (ply 3 is Nord); play one more turn to prove writes work
        seq = pa.evaluate("""async () => {
            var out = await window.__scriptedTurn();
            await onEndTurn();
            return out;
        }""")
        check("F restart: a turn posts after the restart", bool(seq.get("moved")), "%s" % seq)
        seen = wait_until(lambda: page_state(pb)["ply"] >= 4 and page_state(pb)["turn"] == "ember", timeout=12)
        check("F restart: B resumes and sees it", bool(seen), "ply=%s" % page_state(pb)["ply"])

        # --- G: play on to a winner ----------------------------------------
        # Each side's moves come from the page's own AI (legal moves only); the
        # board still travels through the bridge, one posted turn at a time.
        winner = None
        plies = 0
        pages = {"nord": pa, "ember": pb}
        while plies < 90:
            # the bridge is the authority on whose turn it is
            info = get("/friends/" + st["id"], tok_n)
            turn = info["side_to_move"]
            if info["state"].get("winner"):
                winner = info["state"]["winner"]
                break
            p = pages[turn]
            ready = wait_until(lambda: (page_state(p)["turn"] == turn and page_state(p)["locked"] is False
                                        and page_state(p)["ply"] >= info["ply"]), timeout=20)
            if not ready:
                check("G finish: %s's page caught up at ply %s" % (turn, info["ply"]), False,
                      "turn=%s ply=%s" % (page_state(p)["turn"], page_state(p)["ply"]))
                break
            r = p.evaluate("""async (side) => {
                if (S.winner) return {winner: S.winner};
                aiTakeTurn(side, 'normal');
                if (S.winner) { await new Promise(function (r) { setTimeout(r, 900); }); return {winner: S.winner}; }
                await onEndTurn();
                return {winner: null, ply: S.ply, onlinePly: ui.online.ply, locked: ui.locked,
                        lastAdopt: ui.online.lastAdopt || '',
                        status: (document.getElementById('onlineStatus') || {}).textContent || ''};
            }""", turn)
            plies += 1
            if r.get("winner"):
                winner = r["winner"]
                break
            landed = get("/friends/" + st["id"], tok_n)
            if landed["ply"] != info["ply"] + 1:
                check("G finish: %s's turn at ply %s was stored" % (turn, info["ply"]), False,
                      "bridge ply=%s page=%s status=%s" % (landed["ply"], r, r.get("status")))
                # 0392 iteration 8: dump both boards so a divergence can be read
                # tile by tile instead of guessed at from the diff sentence.
                dump = p.evaluate("() => ({tiles: S.tiles, fog: S.fog, ply: S.ply, turn: S.turn})")
                dump["turnMoves"] = p.evaluate("() => (ui.turnMoves || []).slice()")
                dump["turnMovesLocal"] = p.evaluate("() => TURN_MOVES.slice()")
                dump["posted"] = last_post.get(turn)
                open("/tmp/g-fail-page-%s.json" % turn, "w").write(json.dumps(dump, indent=1, sort_keys=True))
                open("/tmp/g-fail-server.json", "w").write(json.dumps(landed, indent=1, sort_keys=True))
                break
            # pull the new state on the other client straight away instead of
            # waiting out the 5 s poll tick -- the poll path itself is proved in C/D
            pages["ember" if turn == "nord" else "nord"].evaluate("async () => { await onlinePollOnce(); }")
        # let the last publish land and both clients catch up
        wait_until(lambda: get("/friends/" + st["id"], tok_n)["state"].get("winner"), timeout=15)
        for p in (pa, pb):
            p.evaluate("async () => { await onlinePollOnce(); }")
            time.sleep(1)
        for p in (pa, pb):
            p.evaluate("async () => { await onlinePollOnce(); }")
        time.sleep(1)
        wa = page_state(pa)["winner"]
        wb = page_state(pb)["winner"]
        check("G finish: a capital fell and one side won", bool(winner or wa or wb),
              "winner=%s plies=%s" % (winner or wa or wb, plies))
        check("G finish: both clients show the same winner", bool(wa) and wa == wb, "A=%s B=%s" % (wa, wb))
        bannerA = pa.evaluate("(document.querySelector('.banner')||{}).textContent || ''")
        bannerB = pb.evaluate("(document.querySelector('.banner')||{}).textContent || ''")
        check("G finish: both show the result banner", "wins" in bannerA and "wins" in bannerB,
              "A=%r B=%r" % (bannerA.strip()[:60], bannerB.strip()[:60]))
        final = get("/friends/" + st["id"], tok_n)
        check("G finish: the bridge's stored board carries the same winner",
              final["state"].get("winner") == (wa or wb),
              "bridge winner=%s" % final["state"].get("winner"))

        # --- H: no page errors ---------------------------------------------
        check("H no page errors (A)", not errors["a"], "%s" % errors["a"][:2])
        check("H no page errors (B)", not errors["b"], "%s" % errors["b"][:2])

        ctx_a.close()
        ctx_b.close()
        ctx_c.close()
        browser.close()

    print("\nFAILED: " + ", ".join(fails) if fails else "\nRESULT: ALL PASS", flush=True)
    return 1 if fails else 0


PROC = None

if __name__ == "__main__":
    proc = start_bridge()
    PROC = proc
    try:
        up = wait_until(lambda: get("/health").get("ok") is True or "ok" in json.dumps(get("/health")), timeout=20)
        if not up:
            print("FAIL  bridge did not come up on " + BRIDGE)
            sys.exit(1)
        rc = main()
    finally:
        stop_bridge(PROC)
    sys.exit(rc)
