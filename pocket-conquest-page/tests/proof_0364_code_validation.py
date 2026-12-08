#!/usr/bin/env python3
"""0364 proof -- decodeState hardening (pasted share codes are untrusted input).

Cases (task 0364, part A):
  1  giant board shape rejected with the friendly error, and *fast* -- a crafted
     "cols: 10000" code must not reach newState (the pre-fix page tries to build
     a 10,000 x 10,000 board); a shape inferred from out-of-range tile ids is
     rejected the same way
  2  tile owner is whitelisted: an unknown owner string decodes as neutral,
     while nord/ember/neutral decode unchanged
  3  gold is clamped to 0..9999: negative -> 0, huge -> 9999, in-range unchanged
  4  treasure kind is whitelisted: an unknown kind decodes as no treasure; the
     engine's own kinds (gold/armies/relic) survive, as does a legal bonus
  4b (Nova findings 1-2) winner is nord/ember/null, ply is a positive integer,
     and army/militia/barbarian/acquiredPly counts clamp to state-safe ranges
  5  a valid current code still round-trips identically -- both the PC3 (7x7)
     and legacy PC1 (6x5) formats re-encode byte-for-byte

Every case runs against the page's own decodeState/encodeState in headless
Chromium -- no re-implementation of the parser here.

Usage: /usr/bin/python3 tests/proof_0364_code_validation.py [page_url]
"""
import sys

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# Crafted-code helper and the case bodies, all evaluated in the page.
JS = r"""
(cases) => {
  function mkCode(obj) {
    var json = JSON.stringify(obj);
    var b64 = btoa(unescape(encodeURIComponent(json)))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    return "PC3." + b64;
  }
  function base(extra) {
    var o = { v: 4, shape: { cols: 7, rows: 7 }, tiles: { A1: ["nord", 3, 0] },
              gold: { nord: 10, ember: 10 }, turn: "nord", ply: 1 };
    for (var k in extra) o[k] = extra[k];
    return o;
  }
  var out = {};

  // 1 -- giant shape, named
  var t0 = performance.now();
  try {
    decodeState(mkCode(base({ shape: { cols: 10000, rows: 10000 } })));
    out.giant = { threw: false };
  } catch (e) {
    out.giant = { threw: true, msg: String(e && e.message), ms: performance.now() - t0 };
  }
  // 1b -- out-of-range shape inferred from tile ids only (A20 -> 1x20 board)
  var t1 = performance.now();
  try {
    decodeState(mkCode({ v: 1, tiles: { A20: ["nord", 1, 0] }, gold: { nord: 10, ember: 10 } }));
    out.inferred = { threw: false };
  } catch (e) {
    out.inferred = { threw: true, msg: String(e && e.message), ms: performance.now() - t1 };
  }
  // 1c -- a legal shape is not rejected
  try {
    var ok = decodeState(mkCode(base({})));
    out.legal = { threw: false, cols: ok.layout.shape.cols, rows: ok.layout.shape.rows };
  } catch (e) {
    out.legal = { threw: true, msg: String(e && e.message) };
  }

  // 2 -- owner whitelist
  var ow = decodeState(mkCode(base({ tiles: { A1: ["pink", 5, 0], B1: ["ember", 4, 0], C1: ["neutral", 0, 0] } })));
  out.owner = { a1: ow.tiles.A1.owner, b1: ow.tiles.B1.owner, c1: ow.tiles.C1.owner };

  // 3 -- gold clamp
  var g = decodeState(mkCode(base({ gold: { nord: -5, ember: 99999 } })));
  var g2 = decodeState(mkCode(base({ gold: { nord: 12, ember: 40 } })));
  out.gold = { low: g.tiles ? g.gold.nord : null, high: g.gold.ember, normal: [g2.gold.nord, g2.gold.ember] };

  // 4 -- treasure kind whitelist
  var tr = decodeState(mkCode(base({
    treasure: { A3: { kind: "dragon", bonus: "attack" }, B1: { kind: "gold", bonus: "attack" }, B3: { kind: "relic", bonus: "wood" } }
  })));
  out.treasure = {
    bad: tr.tiles.A3.treasure,
    good: tr.tiles.B1.treasure,
    badBonus: tr.tiles.B3.treasure
  };

  // 4b -- winner / ply / counts (Nova findings 1-2): a code cannot name a
  // third side as the winner, a negative army count, or an absurd ply.
  var w = decodeState(mkCode(base({ winner: "dragon", ply: -3, tiles: { A1: ["nord", -7, -2, -1, -4, 0] } })));
  var w2 = decodeState(mkCode(base({ winner: "ember", ply: 12, tiles: { A1: ["nord", 999999, 0] } })));
  out.bounds = {
    winner: w.winner, ply: w.ply,
    armies: w.tiles.A1.armies, acquiredPly: w.tiles.A1.acquiredPly,
    militia: w.tiles.A1.militia, barbarians: w.tiles.A1.barbarians,
    bigArmies: w2.tiles.A1.armies,
    winnerOk: w2.winner, plyOk: w2.ply
  };

  // 5 -- valid codes round-trip byte-for-byte (7x7 PC3 and 6x5 PC1)
  var saved = S;
  S = newState(fixedLayout({ cols: 7, rows: 7 }));
  S.gold = { nord: 14, ember: 9 };
  S.turn = "ember";
  S.ply = 4;
  var c7 = encodeState();
  S = decodeState(c7);
  var c7b = encodeState();
  var legacy = newState(fixedLayout({ cols: 6, rows: 5 }));
  var savedLegacy = S;
  S = legacy;
  var c6 = encodeState();
  S = decodeState(c6);
  var c6b = encodeState();
  S = saved;
  out.roundtrip = { c7_eq: c7 === c7b, c6_eq: c6 === c6b, c7_prefix: c7.slice(0, 4), c6_prefix: c6.slice(0, 4) };
  return out;
}
"""


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE)
        page.wait_for_timeout(800)
        r = page.evaluate(JS, {})

        # 1 -- rejected, friendly, and not by hanging
        check("1 giant shape code is rejected", r["giant"].get("threw") is True, r["giant"])
        check("1 ... with the friendly board-size message",
              "board" in r["giant"].get("msg", "").lower() and "4 to 12" in r["giant"].get("msg", ""),
              r["giant"].get("msg", ""))
        check("1 ... in well under a second (no giant board was built)",
              r["giant"].get("ms", 9e9) < 1000, "%.1f ms" % r["giant"].get("ms", -1))
        check("1b a shape inferred from huge tile ids is rejected too",
              r["inferred"].get("threw") is True and "4 to 12" in r["inferred"].get("msg", ""),
              r["inferred"])
        check("1c a legal 7x7 code still decodes",
              r["legal"].get("threw") is False and r["legal"].get("cols") == 7 and r["legal"].get("rows") == 7,
              r["legal"])

        # 2 -- owner whitelist
        check("2 unknown owner decodes as neutral", r["owner"]["a1"] == "neutral", r["owner"]["a1"])
        check("2 ember owner decodes unchanged", r["owner"]["b1"] == "ember", r["owner"]["b1"])
        check("2 neutral owner decodes unchanged", r["owner"]["c1"] == "neutral", r["owner"]["c1"])

        # 3 -- gold clamp
        check("3 negative gold clamps to 0", r["gold"]["low"] == 0, r["gold"]["low"])
        check("3 huge gold clamps to 9999", r["gold"]["high"] == 9999, r["gold"]["high"])
        check("3 in-range gold is unchanged", r["gold"]["normal"] == [12, 40], r["gold"]["normal"])

        # 4 -- treasure kinds
        check("4 unknown treasure kind decodes as no treasure", r["treasure"]["bad"] is None, r["treasure"]["bad"])
        check("4 a legal treasure survives intact",
              r["treasure"]["good"] == {"kind": "gold", "bonus": "attack"}, r["treasure"]["good"])
        check("4 an illegal bonus is dropped, the legal kind kept",
              r["treasure"]["badBonus"] == {"kind": "relic", "bonus": None}, r["treasure"]["badBonus"])

        # 4b -- winner / ply / count bounds (Nova findings 1-2)
        bd = r["bounds"]
        check("4b a third-side winner decodes as no winner", bd["winner"] is None, bd["winner"])
        check("4b a negative ply decodes as 1", bd["ply"] == 1, bd["ply"])
        check("4b a negative army count clamps to 0", bd["armies"] == 0, bd["armies"])
        check("4b negative militia/barbarians clamp to 0",
              bd["militia"] == 0 and bd["barbarians"] == 0,
              "militia=%r barbarians=%r" % (bd["militia"], bd["barbarians"]))
        check("4b a negative acquiredPly clamps to 0", bd["acquiredPly"] == 0, bd["acquiredPly"])
        check("4b an absurd army count clamps to 9999", bd["bigArmies"] == 9999, bd["bigArmies"])
        check("4b a real winner and ply survive unchanged",
              bd["winnerOk"] == "ember" and bd["plyOk"] == 12,
              "winner=%r ply=%r" % (bd["winnerOk"], bd["plyOk"]))

        # 5 -- round-trip
        check("5 a valid 7x7 PC3 code re-encodes identically", r["roundtrip"]["c7_eq"] is True, r["roundtrip"])
        check("5 a valid legacy 6x5 PC1 code re-encodes identically", r["roundtrip"]["c6_eq"] is True, r["roundtrip"])

        check("no page errors", errors == [], errors)
        b.close()

    print("\nRESULT:", "ALL PASS" if not fails else "FAILURES: %s" % fails)
    return 0 if not fails else 1


sys.exit(main())
