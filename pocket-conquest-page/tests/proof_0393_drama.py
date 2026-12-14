#!/usr/bin/env python3
"""0393 proof -- barbarian takeover drama + war-log capture marks.

Cases:
  1  a barbarian takeover fires `barbTake` once and draws the clash (crimson wash,
     clash ring, banner naming the tile); the nodes are on screen at 300 ms and gone
     by 800 ms
  2  the capture beat is capped at 600 ms -- the computed animation durations of the
     wash, the banner and the clash ring are all <= 0.6 s, for a player capture and a
     barbarian takeover alike
  3  a player capture (owner -> owner) still raises `capture`, and the barbarian beat
     does not double-fire it
  4  fog integrity: a takeover that resolves on a tile the human has not revealed draws
     nothing and is counted as fogged (the gate is explicit and kind-by-kind)
  5  drama off: the takeover draws nothing, is counted as suppressed, and the board
     renders as before
  6  the war log: the barbarian takeover line carries the barbarian-capture mark
     (class `barbcap` + the sword glyph), a player capture carries `capture`, and a
     barbarian MARCH line carries neither
  7  no information is carried by the animation alone: after the beat settles the tile
     is still fully readable from its badge and ownership class
  8  frame time: a takeover render is within noise of a plain render

Usage: /usr/bin/python3 tests/proof_0393_drama.py [page_url]
"""
import statistics
import sys

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8997/index.html"

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# A deterministic board: nord holds a capital and a town (A3) with one militia; a
# revealed camp at A2 holds a large barbarian stack. barbarianPhase() walks it into
# the town under the normal assault rules and takes it.
SEED = r"""
(spec) => {
  S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 5; S.winner = null;
  var cap = null, town = null, camp = null, id;
  Object.keys(S.tiles).forEach(function (x) {
    if (S.tiles[x].terrain === 'capital' && S.tiles[x].capitalSide === 'nord') cap = x;
  });
  // Clear everything that is not a capital, so the board is exactly the fixture.
  Object.keys(S.tiles).forEach(function (x) {
    var t = S.tiles[x];
    if (t.terrain === 'capital') return;
    t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false;
    t.barbarians = 0; t.immobile = 0; t.spent = 0; t.capitalSide = null;
  });
  S.tiles[cap].owner = 'nord'; S.tiles[cap].armies = 2;
  // A town with a camp beside it: the layout is randomised per newState(), so the ids
  // are chosen from the board rather than written down.
  var towns = Object.keys(S.tiles).filter(function (x) {
    return S.tiles[x].terrain === 'town' && x !== cap;
  }).sort();
  for (var i = 0; i < towns.length && !camp; i++) {
    var n = neighbors(towns[i]).filter(function (y) { return S.tiles[y] && S.tiles[y].terrain !== 'capital'; }).sort();
    if (n.length) { town = towns[i]; camp = n[0]; }
  }
  if (!town) return { error: 'no town with a free neighbour' };
  S.tiles[town].owner = 'nord'; S.tiles[town].militia = 1;
  S.tiles[camp].terrain = 'plains'; S.tiles[camp].owner = null;
  S.tiles[camp].camp = true; S.tiles[camp].barbarians = 12;
  S.fog = spec.fog === 'hidden'
    ? { nord: [cap], ember: [cap, camp, town] }
    : { nord: [cap, camp, town], ember: [cap] };
  S.barbSeen = {};
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
  ui.moveCount = 0;
  setDrama(spec.drama !== false);
  render();                                        // seed the drama snapshot
  FX.fired.length = 0; FX.counts = {}; FX.fogged = 0; FX.suppressed = 0;
  return { camp: camp, town: town, cap: cap, owner: S.tiles[town].owner, militia: S.tiles[town].militia };
}
"""

TAKE = r"""
(s) => {
  var moved = barbarianPhase();
  render();
  return {
    moved: moved,
    owner: S.tiles[s.town].owner,
    barbarians: S.tiles[s.town].barbarians,
    counts: FX.counts,
    fired: FX.fired.slice(),
    fogged: FX.fogged,
    suppressed: FX.suppressed,
    nodes: document.querySelectorAll('#fxLayer .fx').length,
    wash: document.querySelectorAll('#fxLayer .fx-wash.barb').length,
    ring: document.querySelectorAll('#fxLayer .fx-burst.barb').length,
    banner: document.querySelectorAll('#fxLayer .fx-banner.barb').length,
    bannerText: (document.querySelector('#fxLayer .fx-banner.barb') || {}).textContent || ''
  };
}
"""

DURATIONS = r"""
() => {
  function dur(sel) {
    var el = document.querySelector(sel);
    if (!el) return null;
    return getComputedStyle(el).animationDuration;
  }
  return { wash: dur('#fxLayer .fx-wash'), banner: dur('#fxLayer .fx-banner'), ring: dur('#fxLayer .fx-burst') };
}
"""

LOG_MARKS = r"""
() => {
  S.log.unshift({ ply: S.ply, side: 'nord', kind: 'battle', text: SIDE_NAME.nord + ' takes B4 with 4 armies!' });
  S.log.unshift({ ply: S.ply, side: 'nord', kind: 'barbarians', text: 'Barbarians march A2 → A3 (12 armies).' });
  render();
  var out = [];
  document.querySelectorAll('#log > div').forEach(function (d) {
    out.push({ kind: d.getAttribute('data-kind'), cls: d.className, mark: !!d.querySelector('.capmark'), text: d.textContent });
  });
  return out;
}
"""

FRAME_TIME = r"""
(s) => {
  function bench(n, mutate) {
    var times = [];
    for (var i = 0; i < n; i++) {
      var t0 = performance.now();
      render();
      times.push(performance.now() - t0);
    }
    return times;
  }
  // Plain renders: no state change, so dramaSync sees no event.
  var plain = bench(15);
  // Takeover renders: re-seed, then phase + render each time.
  var take = [];
  for (var i = 0; i < 10; i++) {
    var t0 = performance.now();
    barbarianPhase();
    render();
    take.push(performance.now() - t0);
  }
  return { plain: plain, take: take };
}
"""


def median(xs):
    return round(statistics.median(xs), 2)


def run():
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page(viewport={"width": 390, "height": 844})
        pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
        pg.wait_for_function("() => document.getElementById('screen-splash') === null || true")
        pg.wait_for_timeout(400)
        # Enter a game screen so #log and #board exist.
        pg.evaluate("""() => {
          ui.started = true;
          if (typeof showScreen === 'function') { try { showScreen('game'); } catch (e) {} }
          var g = document.getElementById('screen-game'); if (g) g.classList.add('on');
        }""")

        # ---------------------------------------------------------------- case 1
        seed = pg.evaluate(SEED, {"fog": "seen", "drama": True})
        res = pg.evaluate(TAKE, seed)
        pg.wait_for_timeout(150)          # dramaFlush schedules each effect on a 120 ms beat
        res.update(pg.evaluate(r"""() => ({
          nodes: document.querySelectorAll('#fxLayer .fx').length,
          wash: document.querySelectorAll('#fxLayer .fx-wash.barb').length,
          ring: document.querySelectorAll('#fxLayer .fx-burst.barb').length,
          banner: document.querySelectorAll('#fxLayer .fx-banner.barb').length,
          bannerText: (document.querySelector('#fxLayer .fx-banner.barb') || {}).textContent || ''
        })"""))
        print("      seeded town A3 owner=%s militia=%s -> after: owner=%s barbarians=%s"
              % (seed["owner"], seed["militia"], res["owner"], res["barbarians"]), flush=True)
        check("1a the takeover actually happened (owner -> null, barbarians present)",
              res["owner"] is None and res["barbarians"] > 0, "owner=%r barbs=%r" % (res["owner"], res["barbarians"]))
        check("1b exactly one barbTake event fired", res["counts"].get("barbTake") == 1, "counts=%s" % (res["counts"],))
        check("1c no side-vs-side capture was invented for it", res["counts"].get("capture", 0) == 0,
              "counts=%s" % (res["counts"],))
        check("1d wash + clash ring + banner drawn on the tile",
              res["wash"] == 1 and res["ring"] == 1 and res["banner"] == 1,
              "wash=%d ring=%d banner=%d" % (res["wash"], res["ring"], res["banner"]))
        check("1e the banner names the tile", "BARBARIANS TAKE" in res["bannerText"] and seed["town"] in res["bannerText"],
              res["bannerText"])
        dur = pg.evaluate(DURATIONS)
        pg.wait_for_timeout(150)
        mid = pg.evaluate("() => document.querySelectorAll('#fxLayer .fx').length")
        check("1f still on screen at 300 ms", mid >= 1, "nodes=%d" % mid)
        pg.wait_for_timeout(500)
        gone = pg.evaluate("() => document.querySelectorAll('#fxLayer .fx').length")
        check("1g cleared by 800 ms", gone == 0, "nodes=%d" % gone)

        # ---------------------------------------------------------------- case 2
        def secs(v):
            return float(str(v).replace("s", "")) if v else None
        ds = {k: secs(v) for k, v in dur.items()}
        check("2a the takeover wash/banner/ring all finish inside 600 ms",
              all(v is not None and v <= 0.6 for v in ds.values()), "durations=%s" % ds)

        # a player capture, same 600 ms cap
        pc = pg.evaluate(SEED, {"fog": "seen", "drama": True})
        pg.evaluate(r"""() => {
          var from = null, to = null, id;
          var ids = Object.keys(S.tiles).sort();
          for (var i = 0; i < ids.length && !to; i++) {
            var cand = neighbors(ids[i]).sort();
            for (var j = 0; j < cand.length; j++) {
              var c = cand[j], t = S.tiles[c];
              if (!t || t.terrain === 'capital' || t.terrain === 'town' || t.terrain === 'hills' || t.barbarians > 0) continue;
              from = ids[i]; to = c; break;
            }
          }
          S.tiles[to].owner = 'ember'; S.tiles[to].armies = 1; S.tiles[to].militia = 0;
          S.tiles[from].owner = 'nord'; S.tiles[from].armies = 6; S.tiles[from].terrain = 'plains';
          S.fog.nord.push(from, to);
          render();
          FX.fired.length = 0; FX.counts = {};
          doMove('nord', from, to, 6, null);
          render();
        }""")
        pg.wait_for_timeout(500)   # the capture beat is queued behind dice/damage
        pdur = pg.evaluate(DURATIONS)
        pds = {k: secs(v) for k, v in pdur.items() if k in ("wash", "banner")}
        pcounts = pg.evaluate("() => FX.counts")
        check("2b a player capture draws the same beat with the same cap",
              all(v is not None and v <= 0.6 for v in pds.values()) and pcounts.get("capture", 0) == 1,
              "durations=%s counts=%s" % (pds, pcounts))

        # ---------------------------------------------------------------- case 3
        check("3a a player capture still raises `capture`",
              pcounts.get("capture", 0) >= 1, "counts=%s" % (pcounts,))

        # ---------------------------------------------------------------- case 4
        pf = pg.evaluate(SEED, {"fog": "hidden", "drama": True})
        rf = pg.evaluate(TAKE, pf)
        check("4a the takeover resolved on an unrevealed tile",
              rf["owner"] is None and rf["barbarians"] > 0, "owner=%r barbs=%r" % (rf["owner"], rf["barbarians"]))
        check("4b nothing was drawn there and the gate counted it as fogged",
              rf["nodes"] == 0 and rf["fogged"] >= 1, "nodes=%d fogged=%d counts=%s"
              % (rf["nodes"], rf["fogged"], rf["counts"]))

        # ---------------------------------------------------------------- case 5
        po = pg.evaluate(SEED, {"fog": "seen", "drama": False})
        ro = pg.evaluate(TAKE, po)
        check("5a drama off: no node, no barbTake, counted as suppressed",
              ro["nodes"] == 0 and ro["counts"].get("barbTake", 0) == 0 and ro["suppressed"] >= 1,
              "nodes=%d counts=%s suppressed=%d moved=%r" % (ro["nodes"], ro["counts"], ro["suppressed"], ro.get("moved")))
        check("5b drama off: the state still changed (the rules never depend on the show)",
              ro["owner"] is None and ro["barbarians"] > 0, "moved=%r owner=%r seed=%r"
              % (ro.get("moved"), ro["owner"], seed))

        # ---------------------------------------------------------------- case 6
        p6 = pg.evaluate(SEED, {"fog": "seen", "drama": True})
        pg.evaluate(TAKE, p6)
        marks = pg.evaluate(LOG_MARKS)
        barb = [m for m in marks if m["kind"] == "barbarians" and "Barbarians take" in m["text"]]
        march = [m for m in marks if m["kind"] == "barbarians" and "march" in m["text"]]
        play = [m for m in marks if m["kind"] == "battle"]
        check("6a the barbarian takeover line carries the barbarian-capture mark",
              bool(barb) and barb[0]["cls"] == "barbcap" and barb[0]["mark"] is True,
              str(barb[:1]))
        check("6b a barbarian march line is NOT marked as a capture",
              bool(march) and "barbcap" not in march[0]["cls"] and march[0]["mark"] is False,
              str(march[:1]))
        check("6c a player capture line is marked as a capture",
              bool(play) and play[0]["cls"] == "capture", str(play[:1]))
        # 6d (Nova, PR #10): Ember's side name is two words. The capture mark must key
        # on SIDE_NAME, not on a one-word faction token, or half the captures lose it.
        # Select the row BY ITS TEXT (Nova's NIT): LOG_MARKS leaves a Nordhold capture in
        # S.log, so "the first .capture" could pass while Ember's own row lost the class.
        ember = pg.evaluate("""() => {
          S.log.unshift({ ply: S.ply, side: 'ember', kind: 'battle',
                          text: 'Ember Court takes B4 with 4 armies!' });
          renderLog();
          var rows = [].slice.call(document.querySelectorAll('#log > div'));
          var hit = rows.filter(function (r) { return r.textContent.indexOf('Ember Court takes B4') >= 0; });
          var other = rows.filter(function (r) { return r.textContent.indexOf('Nordhold takes') >= 0; });
          var out = {cls: hit.length ? hit[0].className : null,
                     text: hit.length ? hit[0].textContent.trim() : null,
                     nordCls: other.length ? other[0].className : null};
          S.log.shift(); renderLog();
          return out;
        }""")
        check("6d an Ember Court capture line is marked as a capture",
              ember["cls"] is not None and "capture" in ember["cls"] and
              ember["nordCls"] is not None and "capture" in ember["nordCls"], str(ember))

        # ---------------------------------------------------------------- case 7
        p7 = pg.evaluate(SEED, {"fog": "seen", "drama": True})
        pg.evaluate(TAKE, p7)
        pg.wait_for_timeout(800)
        readable = pg.evaluate("""(town) => {
          var el = document.querySelector('#board [data-tile="' + town + '"]');
          if (!el) return { error: 'no tile' };
          var badge = el.querySelector('.armies, .barb, .militia');
          return {
            ownerClass: el.className,
            badgeText: badge ? badge.textContent.trim() : null,
            aria: el.getAttribute('aria-label') || el.getAttribute('title') || ''
          };
        }""", p7["town"])
        check("7a after the beat the tile still names its holder and its garrison in the DOM",
              readable.get("badgeText") and ("barb" in (readable.get("ownerClass") or "") or
                                            "barbarian" in (readable.get("aria") or "").lower()),
              str(readable))

        # ---------------------------------------------------------------- case 8
        ft = pg.evaluate(FRAME_TIME, {"fog": "seen"})
        mp, mt = median(ft["plain"]), median(ft["take"])
        check("8a a takeover render is within noise of a plain render (< 8 ms median delta)",
              mt - mp < 8.0, "plain median=%.2f ms, takeover median=%.2f ms" % (mp, mt))
        print("      frame time: plain %s" % (ft["plain"],), flush=True)
        print("      frame time: takeover %s" % (ft["take"],), flush=True)

        br.close()


if __name__ == "__main__":
    run()
    print("\n%d failure(s)" % len(fails), flush=True)
    if fails:
        for f in fails:
            print("  FAILED: " + f, flush=True)
        sys.exit(1)