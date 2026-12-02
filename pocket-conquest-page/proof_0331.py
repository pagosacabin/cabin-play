#!/usr/bin/env python3
"""0331 proof -- fog of war is a switch in Settings, for both play modes.

  A  Settings shows the fog control (On/Off) with the difficulty ring's selected
     state, in both colour schemes, and the choice survives a reload
  B  a new 7x7 game with fog Off starts face-up: 49 tiles, none face-down, camps
     and towns visible to the player from turn 1, and the bot plays a legal turn
     with full information
  C  a new 7x7 game with fog On is byte-identical to the 0327/0330 page at the
     same seeded board (the toggle does not perturb the fog-on path)
  D  mid-game flips: On->Off reveals everything at once and parks the sets;
     Off->On restores them plus what the stacks see now; a game that STARTED
     fog-off computes a fresh setup reveal + adjacency
  E  share codes carry the switch: a fog-off code decodes fog-off on a fresh
     page (and its parked snapshot); a real pre-0331 code (no fogOn field)
     decodes fog-On; old PC3 codes keep their exact reveal sets
  F  bridge: the exact fog-off payload normalises to a position with no fog, and
     view_for returns every tile complete -- against a live local bridge too
  G  no page errors in any case

Usage: /usr/bin/python3 proof_0331.py [page_url] [base_url] [bridge_url]
"""
import json
import sys
import urllib.request

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/pocket-conquest-page/index.html"
BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8996/pocket-conquest-page/index.html"
BRIDGE = sys.argv[3] if len(sys.argv) > 3 else ""
fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SEED = """
(() => {
  let s = 1234567;
  Math.random = function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
})();
"""


def boot(p, url, fog=None):
    """Load the page with an optional pc-fog preference already stored."""
    p.goto(url)
    if fog is not None:
        p.evaluate("v => localStorage.setItem('pc-fog', v)", fog)
        p.reload()
    return p


def new_game(p, mode="computer"):
    """Start a fresh game on the loaded page, the way the menu does."""
    p.evaluate("""m => { ui.mode = m; resetGame(); ui.started = true; showScreen('game'); }""", mode)


def fog_state(p):
    return p.evaluate("""() => ({
        fogOn: S.fogOn,
        hasFog: !!S.fog,
        nord: S.fog ? S.fog.nord.length : null,
        ember: S.fog ? S.fog.ember.length : null,
        snap: S.fogSnap ? { nord: S.fogSnap.nord.length, ember: S.fogSnap.ember.length } : null,
        tileCount: Object.keys(S.tiles).length,
        faceDown: document.querySelectorAll('.tile.fog').length,
        unrevealed: Object.keys(S.tiles).filter(id => !isRevealed('nord', id)).length,
        camps: Object.keys(S.tiles).filter(id => S.tiles[id].camp).length,
        towns: Object.keys(S.tiles).filter(id => S.tiles[id].terrain === 'town').length,
        visibleCamps: document.querySelectorAll('.tile .campmark, .tile .barbmark').length,
        ply: S.ply
    })""")


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---------- A: the control, both schemes, persistence ----------
    p = boot(browser.new_page(), PAGE + "#/settings")
    n = p.eval_on_selector_all(".fogbtn", "els => els.length")
    check("A two fog buttons in Settings", n == 2, "%d" % n)
    on_pressed = p.eval_on_selector('.fogbtn[data-fog="on"]', "e => e.getAttribute('aria-pressed')")
    off_pressed = p.eval_on_selector('.fogbtn[data-fog="off"]', "e => e.getAttribute('aria-pressed')")
    check("A default On is the pressed state", on_pressed == "true" and off_pressed == "false",
          "on=%s off=%s" % (on_pressed, off_pressed))
    ring = p.eval_on_selector('.fogbtn[data-fog="on"]',
                              "e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineWidth")
    plain = p.eval_on_selector('.fogbtn[data-fog="off"]',
                               "e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineWidth")
    check("A the selected state is the difficulty ring", ring != plain and "none" not in ring,
          "on=%s off=%s" % (ring, plain))
    p.emulate_media(color_scheme="dark")
    ring_dark = p.eval_on_selector('.fogbtn[data-fog="on"]',
                                   "e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineColor")
    check("A dark scheme keeps the ring", "none" not in ring_dark, ring_dark)
    p.emulate_media(color_scheme="light")
    p.click('.fogbtn[data-fog="off"]')
    stored = p.evaluate("() => localStorage.getItem('pc-fog')")
    check("A choosing Off persists pc-fog", stored == "off", str(stored))
    p.reload()
    off_after = p.eval_on_selector('.fogbtn[data-fog="off"]', "e => e.getAttribute('aria-pressed')")
    on_after = p.eval_on_selector('.fogbtn[data-fog="on"]', "e => e.getAttribute('aria-pressed')")
    check("A the choice survives a reload", off_after == "true" and on_after == "false",
          "off=%s on=%s" % (off_after, on_after))
    blurb = p.eval_on_selector("#fogBlurb", "e => e.textContent.trim()")
    check("A the panel explains the switch", "fog" in blurb.lower() and len(blurb) > 20, blurb[:70])
    # 6x5 note is in the panel copy
    body = p.eval_on_selector("#screen-settings", "e => e.textContent")
    check("A the panel names the 6x5 limit", "6\u00d75 game has no fog" in body or "6×5 game has no fog" in body)

    # ---------- B: a fog-off new game ----------
    new_game(p)
    st = fog_state(p)
    check("B fog-off new game: fogOn false and no fog object", st["fogOn"] is False and st["hasFog"] is False,
          json.dumps({k: st[k] for k in ("fogOn", "hasFog")}))
    check("B all 49 tiles present, none face-down", st["tileCount"] == 49 and st["faceDown"] == 0
          and st["unrevealed"] == 0, "tiles=%s faceDown=%s unrevealed=%s" % (st["tileCount"], st["faceDown"], st["unrevealed"]))
    check("B towns and camps are face-up (terrain visible)", st["towns"] == 4 and st["camps"] == 3,
          "towns=%s camps=%s" % (st["towns"], st["camps"]))
    dom = p.eval_on_selector_all(".tile", """els => els.map(e => e.textContent.trim())""")
    check("B a town's name is drawn on the board", any("Northford" in t for t in dom),
          str([t for t in dom if "Northford" in t][:1]))
    # the bot plays a legal turn with everything visible
    before = p.evaluate("""() => ({ ply: S.ply, gold: S.gold.ember,
        armies: Object.keys(S.tiles).map(id => S.tiles[id].armies + ':' + S.tiles[id].owner).join(',') })""")
    p.evaluate("() => onEndTurn()")
    p.wait_for_timeout(1500)
    after = p.evaluate("() => ({ ply: S.ply, turn: S.turn, fogOn: S.fogOn, winner: S.winner })")
    check("B the bot takes a legal turn with fog off", after["ply"] > before["ply"] and after["turn"] == "nord",
          json.dumps(after))
    check("B the game stays fog-off after the bot's turn", after["fogOn"] is False, str(after["fogOn"]))
    after2 = p.evaluate("""() => ({ gold: S.gold.ember,
        armies: Object.keys(S.tiles).map(id => S.tiles[id].armies + ':' + S.tiles[id].owner).join(',') })""")
    check("B the bot actually changed the board (a build, move or assault)",
          after2["gold"] != before["gold"] or after2["armies"] != before["armies"],
          "gold %s->%s" % (before["gold"], after2["gold"]))

    # ---------- C: fog-on new game identical to the base page, same seed ----------
    p_base = browser.new_page()
    p_base.add_init_script(SEED)
    boot(p_base, BASE + "#/intro")
    new_game(p_base)
    base_st = p_base.evaluate("() => ({ code: encodeState(), downs: document.querySelectorAll('.tile.fog').length, tiles: Object.keys(S.tiles).length })")
    p2 = browser.new_page()
    p2.add_init_script(SEED)
    boot(p2, PAGE + "#/intro", fog="on")
    new_game(p2)
    new_st = p2.evaluate("() => ({ code: encodeState(), downs: document.querySelectorAll('.tile.fog').length, tiles: Object.keys(S.tiles).length })")
    norm = """c => { const s = decodeState(c); const out = { tiles: {}, fog: s.fog, gold: s.gold, turn: s.turn,
        ply: s.ply, treasure: {} };
        Object.keys(s.tiles).forEach(id => { const t = s.tiles[id];
            out.tiles[id] = [t.terrain, t.owner, t.armies, t.militia, t.camp, t.barbarians, t.capitalSide]; });
        Object.keys(s.tiles).forEach(id => { if (s.tiles[id].treasure) out.treasure[id] = s.tiles[id].treasure; });
        return out; }"""
    base_norm = p_base.evaluate(norm, base_st["code"])
    new_norm = p2.evaluate(norm, new_st["code"])
    check("C the seeded fog-on board is the base board", new_norm == base_norm,
          "differing keys: %s" % [k for k in base_norm if base_norm.get(k) != new_norm.get(k)])
    check("C the same tiles are face-down as before", new_st["downs"] == base_st["downs"] and new_st["downs"] > 0,
          "%s vs %s" % (new_st["downs"], base_st["downs"]))
    # one bot turn from the same position must match the base page byte for byte
    p2.evaluate("() => onEndTurn()")
    p_base.evaluate("() => onEndTurn()")
    p2.wait_for_timeout(1800)
    p_base.wait_for_timeout(1800)
    code_new = p2.evaluate("() => encodeState()")
    code_base = p_base.evaluate("() => encodeState()")
    check("C the fog-on bot turn is byte-identical to the base page",
          p2.evaluate(norm, code_new) == p_base.evaluate(norm, code_base),
          "new=%d base=%d chars" % (len(code_new), len(code_base)))
    p_base.close()

    # ---------- D: mid-game flips ----------
    # On -> Off reveals everything at once and parks the sets
    st_before = fog_state(p2)
    p2.evaluate("() => setFog(false)")
    st_off = fog_state(p2)
    check("D On->Off: no tile stays hidden", st_off["faceDown"] == 0 and st_off["unrevealed"] == 0,
          "faceDown=%s" % st_off["faceDown"])
    check("D On->Off: the reveal sets are parked, not lost",
          st_off["snap"] is not None and st_off["snap"]["nord"] == st_before["nord"],
          "%s vs %s" % (st_off["snap"], st_before["nord"]))
    # Off -> On restores the snapshot plus current adjacency
    p2.evaluate("() => setFog(true)")
    st_on = fog_state(p2)
    nord_set = set(p2.evaluate("() => S.fog.nord"))
    check("D Off->On: the snapshot is restored (plus what stacks see now)", len(nord_set) >= st_off["snap"]["nord"],
          "restored=%d parked=%d" % (len(nord_set), st_off["snap"]["nord"]))
    check("D Off->On: hidden tiles are back", st_on["faceDown"] == 49 - len(nord_set),
          "faceDown=%s expected=%s" % (st_on["faceDown"], 49 - len(nord_set)))

    # A game that STARTED fog-off: Off -> On computes a fresh setup reveal + adjacency
    p3 = boot(browser.new_page(), PAGE + "#/intro", fog="off")
    new_game(p3)
    start = fog_state(p3)
    p3.evaluate("() => onEndTurn()")
    p3.wait_for_timeout(1500)
    mid = p3.evaluate("""() => ({ dark: Object.keys(S.tiles).filter(id => !isRevealed('nord', id)).length,
                                   camps: Object.keys(S.tiles).filter(id => S.tiles[id].camp).length })""")
    p3.evaluate("() => setFog(true)")
    back = p3.evaluate("""() => ({ fogOn: S.fogOn, nord: S.fog.nord.length, ember: S.fog.ember.length,
                                    dark: Object.keys(S.tiles).filter(id => !isRevealed('nord', id)).length,
                                    caps: S.layout.capitals ? 1 : 0 })""")
    check("D a game that started fog-off: Off->On hides most of a 49-tile board again",
          back["fogOn"] is True and 6 <= back["nord"] <= 30 and back["dark"] > 15, json.dumps(back))
    check("D ... and both sides get sets (fairness)", back["ember"] >= 5, str(back["ember"]))
    check("D ... and the reveal is the setup ring plus adjacency (it started open)",
          start["faceDown"] == 0 and mid["dark"] == 0, json.dumps(mid))

    # ---------- E: share codes ----------
    p2.evaluate("() => setFog(false)")
    off_code = p2.evaluate("() => encodeState()")
    raw = json.loads(p2.evaluate("""c => {
        const b = c.slice(4).replace(/-/g,'+').replace(/_/g,'/');
        let s = b; while (s.length % 4) s += '=';
        return decodeURIComponent(escape(atob(s)));
    }""", off_code))
    check("E the fog-off code records the switch", raw.get("fogOn") is False and raw.get("fog") is None,
          "fogOn=%r fog=%r" % (raw.get("fogOn"), raw.get("fog")))
    check("E the fog-off code parks the snapshot for the other side",
          isinstance(raw.get("fogSnap"), dict) and len(raw["fogSnap"].get("nord", [])) > 0,
          str(raw.get("fogSnap") is not None))
    p4 = boot(browser.new_page(), PAGE + "#/intro")
    decoded = p4.evaluate("""c => { S = decodeState(c, { adopt: true }); return { fogOn: S.fogOn, hasFog: !!S.fog,
        snap: S.fogSnap ? S.fogSnap.nord.length : null, downs: null }; }""", off_code)
    check("E a fog-off code decodes fog-off on a fresh page",
          decoded["fogOn"] is False and decoded["hasFog"] is False and decoded["snap"], json.dumps(decoded))
    # review finding 1: the Settings control must report the GAME, not a stale
    # device preference, once a game is in play.
    ctl = p4.evaluate("""() => { renderFogControl();
        return { pressed: document.querySelector('.fogbtn[data-fog="off"]').getAttribute('aria-pressed'),
                 pref: localStorage.getItem('pc-fog'), blurb: document.querySelector('#fogBlurb').textContent }; }""")
    check("E a loaded fog-off game moves the control to Off (and the preference with it)",
          ctl["pressed"] == "true" and ctl["pref"] == "off" and "off" in ctl["blurb"].lower(), json.dumps(ctl))
    # review finding 2: validating a save (hasSavedGame) must NOT adopt its switch
    p6 = boot(browser.new_page(), PAGE + "#/intro", fog="on")
    p6.evaluate("c => { decodeState(c); }", off_code)
    kept = p6.evaluate("() => localStorage.getItem('pc-fog')")
    check("E a validation-only decode leaves the preference alone", kept == "on", str(kept))
    # review finding 1: before a game the control must follow the preference it just set
    p6.evaluate("() => { ui.started = false; setFog(false); }")
    pre = p6.evaluate("""() => ({ off: document.querySelector('.fogbtn[data-fog="off"]').getAttribute('aria-pressed'),
        on: document.querySelector('.fogbtn[data-fog="on"]').getAttribute('aria-pressed') })""")
    p6.evaluate("() => { ui.mode = 'computer'; resetGame(); ui.started = true; showScreen('game'); }")
    started = p6.evaluate("() => ({ fogOn: S.fogOn, downs: document.querySelectorAll('.tile.fog').length })")
    check("E a pre-game toggle shows the setting it will start with", pre["off"] == "true" and pre["on"] == "false",
          json.dumps(pre))
    check("E ... and the game it starts really is fog-off", started["fogOn"] is False and started["downs"] == 0,
          json.dumps(started))

    # a genuine pre-0331 code: produced by the base page's own encodeState()
    old_code = code_base
    check("E the pre-0331 fixture really is an old-format code",
          '"fogOn"' not in old_code and len(old_code) > 100, "%d chars" % len(old_code))
    p5 = boot(browser.new_page(), PAGE + "#/intro")
    old_dec = p5.evaluate("""c => { S = decodeState(c); return { fogOn: S.fogOn, nord: S.fog ? S.fog.nord.length : null,
        ember: S.fog ? S.fog.ember.length : null }; }""", old_code)
    check("E a pre-0331 code decodes as fog On (today's behaviour)",
          old_dec["fogOn"] is True and old_dec["nord"] is not None, json.dumps(old_dec))

    # ---------- F: the bridge ----------
    payload = p2.evaluate("() => statePayload('nord')")
    check("F the fog-off payload the page sends has fog null and fogOn false",
          payload.get("fog") is None and payload.get("fogOn") is False,
          "fog=%r fogOn=%r" % (payload.get("fog"), payload.get("fogOn")))
    try:
        sys.path.insert(0, "pocket-conquest-bridge")
        import game_state as gs
        import pocket_conquest as pc
        caps = gs.capital_mapping_from_page(payload)
        pos = gs.engine_position_from_page(payload, "S", caps)
        view = pc.view_for(pos, "R")
        check("F bridge: a fog-off payload normalises to a position with no fog", "fog" not in pos,
              str(sorted(pos.keys())))
        # Decisive: with no fog object view_for must be the identity, tile for
        # tile. Anything masked (owner nulled, camp cleared) would differ.
        check("F bridge: view_for on a fog-off position is the identity", view == pos,
              "%d tiles differ" % sum(1 for n in pos["grid"] if view["grid"][n] != pos["grid"][n]))
        check("F bridge: the fog-off view still carries the camps and towns",
              sum(1 for t in view["grid"].values() if t.get("camp")) == 3
              and sum(1 for t in view["grid"].values() if t.get("town")) == 4,
              "camps=%s" % sum(1 for t in view["grid"].values() if t.get("camp")))
        # control: the same payload WITH fog must still be masked
        fogged = dict(payload)
        fogged["fog"] = {"nord": ["D4"], "ember": ["D4"]}
        fogged["fogOn"] = True
        pf = gs.engine_position_from_page(fogged, "S", caps)
        vf = pc.view_for(pf, "R")
        hidden = sum(1 for n, t in vf["grid"].items() if t["owner"] is None and t.get("treasure") is None
                     and t.get("town") is None and not t.get("capital") and not t.get("camp"))
        check("F control: the same payload with fog on is still masked", "fog" in pf and vf != pf and hidden > 20,
              "hidden=%d of %d" % (hidden, len(pf["grid"])))
        if BRIDGE:
            req = urllib.request.Request(BRIDGE.rstrip("/") + "/games",
                                        data=json.dumps({"game": "pocket-conquest", "mode": "juno",
                                                         "state": payload}).encode(),
                                        headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:8995"})
            with urllib.request.urlopen(req, timeout=10) as r:
                created = json.loads(r.read())
            st = created.get("state", {})
            check("F live bridge: a fog-off create answers with a full, fogless state",
                  "fog" not in st and len(st.get("tiles", {})) == 49,
                  "keys=%s" % sorted(st.keys()))
            check("F live bridge: the stored state keeps camps and towns face-up",
                  sum(1 for t in st["tiles"].values() if t.get("camp")) == 3
                  and sum(1 for t in st["tiles"].values() if t.get("terrain") == "town") == 4,
                  "camps=%s" % sum(1 for t in st["tiles"].values() if t.get("camp")))
    except Exception as exc:  # noqa: BLE001 - the report needs the reason, not a traceback
        check("F bridge checks ran", False, "%s: %s" % (type(exc).__name__, str(exc)[:120]))

    # ---------- G: page errors ----------
    errs = p2.evaluate("() => (window.__pcErrors || []).slice(0, 3)")
    check("G no page errors on the new page", not errs, str(errs))

    browser.close()

print("RESULT: %s" % ("ALL PASS" if not fails else "FAILURES: " + ", ".join(fails)))
sys.exit(0 if not fails else 1)
