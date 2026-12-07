#!/usr/bin/env python3
"""0359 iteration 2 proof -- Advanced split-scout.

  A  fog-off suite: 40 seeded games per archetype, nord=balanced, 24-ply cap,
     seeds 1000+g*17+len(arch); off-path / on-path claim rates, baseline vs new.
     off-path = manhattan(t, emberCap) + manhattan(t, nordCap) > capitalLine + 2.
  B  fog-on suite: the same games with fog on.
  C  split counts + revealed@ply6 (iteration 2's new measurements).
  D  strength mirror: new Advanced vs old Advanced (the same build with the
     detour disabled for that seat via ADV_DETOUR_OFF), both seats, N games;
     win rate of the new side and first-contact ply vs the 0354 page.
  D  fog honesty: an unrevealed, unmapped treasure two tiles east changes no
     decision; the same treasure revealed attracts a detour that claims it
     within 2 turns.
  E  Dec 6 position: scripted fog-off board, ember capital with gold two tiles
     east, nord far west, no contact -- ember claims >= 1 eastern treasure by
     ply 10, for every archetype.
  F  gating: with the detour disabled for BOTH sides the new page is move-for-
     move identical to the 0354 page on seeded games (the control is honest).

Usage: /usr/bin/python3 proof_0359_bot.py [new_url] [base_url]
"""
import json
import socket
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


PRELUDE = r"""
window.__seed = 1;
Math.random = function () { window.__seed = (window.__seed * 1103515245 + 12345) % 2147483648; return window.__seed / 2147483648; };
window.__setSeed = function (s) { window.__seed = s; };
window.__clearBoardExtras = function () {
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    t.treasure = null; t.camp = false; t.barbarians = 0;
  });
};
"""

SUITE_JS = PRELUDE + r"""
window.__suite = function (fog) {
  function play(arch, seed) {
    window.__setSeed(seed);
    S = newState(randomLayout(V11_SHAPE));
    S.winner = null; S.arch = arch;
    S.fogOn = fog;
    if (!fog) { S.fog = null; S.fogSnap = null; }
    var caps = { nord: capitalOf('nord'), ember: capitalOf('ember') };
    var line = manhattan(caps.nord, caps.ember);
    var inv = [];
    Object.keys(S.tiles).forEach(function (id) {
      var t = S.tiles[id];
      if (!t.treasure) return;
      inv.push({ id: id, off: (manhattan(id, caps.ember) + manhattan(id, caps.nord)) > line + 2 });
    });
    var claims = [], seen = {}, plies = 0, rev6 = null;
    while (!S.winner && plies < 24) {
      aiTakeTurn(S.turn, 'advanced', S.turn === 'nord' ? 'balanced' : arch);
      for (var i = 0; i < inv.length; i++) {
        var id = inv[i].id;
        if (seen[id]) continue;
        if (S.tiles[id].owner === 'ember') { seen[id] = 1; claims.push({ id: id, ply: S.ply }); }
      }
      plies++;
      if (!S.winner) endPly();
      // 0359i2: ember tiles revealed once ply 6 is on the clock
      if (rev6 === null && S.ply >= 6) {
        rev6 = Object.keys(S.tiles).filter(function (t) { return isRevealed('ember', t); }).length;
      }
    }
    var splits = (S.splitLog || []).filter(function (s) { return s.side === 'ember'; }).length;
    var rend = Object.keys(S.tiles).filter(function (t) { return isRevealed('ember', t); }).length;
    // "revealed after ply 6": everything ember has revealed at the end, less
    // what it had already seen when ply 6 came up.
    var after6 = (rev6 === null) ? null : (rend - rev6);
    return { arch: arch, seed: seed, inv: inv, claims: claims, rev6: rev6, after6: after6, splits: splits };
  }
  var out = [];
  ['conqueror', 'explorer', 'economist', 'balanced'].forEach(function (arch) {
    for (var g = 0; g < 40; g++) out.push(play(arch, 1000 + g * 17 + arch.length));
  });
  return out;
};
"""

MIRROR_JS = PRELUDE + r"""
window.__mirror = function (n, useDetour) {
  var out = [];
  var _ar = assaultRound;
  for (var g = 0; g < n; g++) {
    var seed = 3000 + g * 101;
    var newSide = g % 2 === 0 ? 'nord' : 'ember';
    window.__setSeed(seed);
    var arch = ARCH_ORDER[Math.floor(Math.random() * ARCH_ORDER.length)];
    S = newState(randomLayout(V11_SHAPE));
    S.winner = null; S.fogOn = true; S.arch = arch;
    if (typeof ADV_DETOUR_OFF === 'object') {
      ADV_DETOUR_OFF = {};
      if (useDetour) ADV_DETOUR_OFF[newSide === 'nord' ? 'ember' : 'nord'] = true;
    }
    var fc = null;
    assaultRound = function (a) { if (fc === null) fc = S.ply; return _ar(a); };
    var plies = 0;
    while (!S.winner && plies < 80) {
      aiTakeTurn(S.turn, 'advanced', arch);
      plies++;
      if (!S.winner) endPly();
    }
    assaultRound = _ar;
    out.push({ seed: seed, newSide: newSide, arch: arch, winner: S.winner, plies: plies, fc: fc });
  }
  if (typeof ADV_DETOUR_OFF === 'object') ADV_DETOUR_OFF = {};
  return out;
};
"""

FOGHONESTY_JS = PRELUDE + r"""
window.__fogHonesty = function (detourOn) {
  function build(reveal) {
    window.__setSeed(777);
    S = newState(fixedLayout(V11_SHAPE));
    window.__clearBoardExtras();
    S.winner = null; S.fogOn = true; S.fog = { nord: [], ember: [] };
    var cap = { nord: capitalOf('nord'), ember: capitalOf('ember') };
    // a private pocket: stack at A4, treasure two tiles east at C4 (no town or
    // camp adjacent to the stack, so the attack and claim phases cannot fire)
    var stack = 'A4', mid = 'B4', tre = 'C4';
    S.tiles[stack].owner = 'ember'; S.tiles[stack].armies = 5; S.tiles[stack].immobile = 1; S.tiles[stack].militia = 0;
    if (reveal) S.tiles[tre].treasure = { kind: 'gold', bonus: null };
    S.fog.ember = [cap.ember, stack, mid].concat(neighbors(cap.ember)).concat(neighbors(stack));
    // 0361 (Nova NIT 4): the revealed fixture must actually REVEAL the treasure.
    // Iteration 2 set the treasure but left C4 out of the fog set, so "claimed
    // within two turns" could only ever have been proved against a hidden tile.
    if (reveal) S.fog.ember.push(tre);
    S.fog.nord = [cap.nord].concat(neighbors(cap.nord));
    S.techs.ember = []; S.techs.nord = [];
    S.gold.nord = 0; S.gold.ember = 0;
    return { stack: stack, mid: mid, tre: tre };
  }
  function oneTurn(reveal) {
    var at = build(reveal);
    var before = JSON.stringify(S.tiles);
    aiTakeTurn('ember', 'advanced', 'balanced');
    return {
      moved: S.tiles[at.stack].armies !== 5 || S.tiles[at.stack].owner !== 'ember',
      hash: JSON.stringify(S.tiles),
      at: at,
      treOwner: S.tiles[at.tre].owner,
      midOwner: S.tiles[at.mid].owner
    };
  }
  var hidden = oneTurn(false);
  var visible = oneTurn(true);
  // two ember turns with the treasure revealed: it must be claimed by turn 2
  var at = build(true);
  if (typeof ADV_DETOUR_OFF === "object") ADV_DETOUR_OFF = detourOn === false ? { ember: true } : {};
  var claimedTurn = null;
  for (var k = 0; k < 4 && claimedTurn === null; k++) {
    aiTakeTurn('ember', 'advanced', 'balanced');     // ember's k-th turn
    if (S.tiles[at.tre].owner === 'ember') claimedTurn = k;
    endPly();                                        // nord
    if (S.winner) break;
    endPly();                                        // back to ember
  }
  if (typeof ADV_DETOUR_OFF === "object") ADV_DETOUR_OFF = {};
  return { hidden: hidden, visible: visible, claimedTurn: claimedTurn };
};
// 0361 (Nova NIT 4): the two-tile fixture above is claimed even with NO treasure
// in it -- the stack's natural opening path crosses C4 -- so its "within two
// turns" reading cannot be evidence of attraction. This probe puts the treasure
// three tiles out, off that path: with it revealed the pull walks the stack east
// and claims, with the tile empty the stack never goes there.
window.__fogAttract = function (turns) {
  function run(reveal) {
    window.__setSeed(778);
    S = newState(fixedLayout(V11_SHAPE));
    window.__clearBoardExtras();
    S.winner = null; S.fogOn = true; S.fog = { nord: [], ember: [] };
    var capE = capitalOf('ember'), capN = capitalOf('nord');
    S.tiles['A4'].owner = 'ember'; S.tiles['A4'].armies = 5; S.tiles['A4'].immobile = 1;
    if (reveal) S.tiles['D4'].treasure = { kind: 'gold', bonus: null };
    S.fog.ember = [capE, 'A4', 'B4', 'C4'].concat(neighbors(capE)).concat(neighbors('A4'));
    if (reveal) S.fog.ember.push('D4');
    S.fog.nord = [capN].concat(neighbors(capN));
    S.techs.ember = []; S.techs.nord = [];
    S.gold.nord = 0; S.gold.ember = 0;
    S.splitLog = []; S.splitCount = { nord: 0, ember: 0 };
    var claimed = null;
    for (var k = 0; k < turns && claimed === null; k++) {
      aiTakeTurn('ember', 'advanced', 'balanced');
      if (S.tiles['D4'].owner === 'ember') claimed = k;
      endPly(); if (S.winner) break; endPly();
    }
    return claimed;
  }
  return { revealed: run(true), hidden: run(false) };
};
"""

FAR_JS = PRELUDE + r"""
// A discriminating mechanism probe: the treasure is THREE tiles east of the
// stack, so the adjacent-claim phase cannot reach it in one step. With the pull
// the stack walks east and claims; without it, it does not.
window.__fogHonestyFar = function (detourOn) {
  window.__setSeed(778);
  S = newState(fixedLayout(V11_SHAPE));
  window.__clearBoardExtras();
  S.winner = null; S.fogOn = true; S.fog = { nord: [], ember: [] };
  var capE = capitalOf('ember'), capN = capitalOf('nord');
  S.tiles['A4'].owner = 'ember'; S.tiles['A4'].armies = 5; S.tiles['A4'].immobile = 1;
  S.tiles['D4'].treasure = { kind: 'gold', bonus: null };
  S.fog.ember = [capE, 'A4', 'B4', 'C4', 'D4'].concat(neighbors(capE)).concat(neighbors('A4'));
  S.fog.nord = [capN].concat(neighbors(capN));
  S.techs.ember = []; S.techs.nord = []; S.gold.nord = 0; S.gold.ember = 0;
  if (typeof ADV_DETOUR_OFF === "object") ADV_DETOUR_OFF = detourOn === false ? { ember: true } : {};
  var claimedTurn = null;
  for (var k = 0; k < 6 && claimedTurn === null; k++) {
    aiTakeTurn('ember', 'advanced', 'balanced');
    if (S.tiles['D4'].owner === 'ember') claimedTurn = k;
    endPly(); if (S.winner) break; endPly();
  }
  if (typeof ADV_DETOUR_OFF === "object") ADV_DETOUR_OFF = {};
  return { claimedTurn: claimedTurn };
};
"""

DEC6_JS = PRELUDE + r"""
window.__dec6 = function () {
  var res = [];
  ['conqueror', 'explorer', 'economist', 'balanced'].forEach(function (arch) {
    window.__setSeed(4242);
    var layout = {
      shape: { cols: 7, rows: 7 },
      capitals: { nord: 'A1', ember: 'C5' },
      towns: { G1: { name: 'Northford', militia: 1 }, A7: { name: 'Southmere', militia: 1 } }
    };
    S = newState(layout);
    window.__clearBoardExtras();
    S.winner = null; S.fogOn = false; S.fog = null; S.fogSnap = null; S.arch = arch;
    S.tiles['D5'].treasure = { kind: 'gold', bonus: null };
    S.tiles['E5'].treasure = { kind: 'gold', bonus: null };
    var plies = 0, got = null;
    while (!S.winner && plies < 10) {
      aiTakeTurn(S.turn, 'advanced', S.turn === 'nord' ? 'balanced' : arch);
      if (got === null && (S.tiles['D5'].owner === 'ember' || S.tiles['E5'].owner === 'ember')) got = S.ply;
      plies++;
      if (!S.winner) endPly();
    }
    res.push({ arch: arch, firstClaimPly: got, d5: S.tiles['D5'].owner, e5: S.tiles['E5'].owner });
  });
  return res;
};
"""

GATE_JS = PRELUDE + r"""
window.__gateTrace = function (n, arch) {
  var out = [];
  if (typeof ADV_DETOUR_OFF === 'object') ADV_DETOUR_OFF = { nord: true, ember: true };
  for (var g = 0; g < n; g++) {
    window.__setSeed(5000 + g * 53);
    S = newState(randomLayout(V11_SHAPE));
    S.winner = null; S.fogOn = true; S.arch = arch;
    var trace = [];
    // 0361 (Nova NIT 5): compare the FULL state per ply, not a tile/resource
    // summary -- every per-tile counter (spent, immobile, militia, barbarians,
    // camp, acquiredPly, treasure kind+bonus) plus gold, ply, turn, fog, map,
    // techs and winner. encodeState()'s code is version-tagged (0361 adds a
    // splitCount field), so a cross-page byte compare of the code would fail by
    // construction; this serialisation is the same on both pages and is the
    // stronger claim the summary could not make.
    function fullHash() {
      var parts = Object.keys(S.tiles).sort().map(function (id) {
        var t = S.tiles[id];
        return [id, t.owner || '-', t.armies, t.spent || 0, t.immobile || 0, t.militia || 0,
                t.barbarians || 0, t.camp ? 1 : 0, t.acquiredPly || 0,
                t.treasure ? (t.treasure.kind + '/' + (t.treasure.bonus || '')) : '-'].join(':');
      });
      return JSON.stringify({
        tiles: parts.join(','),
        gold: [S.gold.nord, S.gold.ember], ply: S.ply, turn: S.turn,
        winner: S.winner || null, arch: S.arch || null, fogOn: S.fogOn !== false,
        fog: S.fog ? { nord: S.fog.nord.slice().sort(), ember: S.fog.ember.slice().sort() } : null,
        techs: { nord: techsOf('nord').slice().sort(), ember: techsOf('ember').slice().sort() },
        map: S.map ? { nord: (S.map.nord || []).slice().sort(), ember: (S.map.ember || []).slice().sort() } : null
      });
    }
    for (var p = 0; p < 12 && !S.winner; p++) {
      aiTakeTurn(S.turn, 'advanced', arch);
      trace.push(fullHash());
      if (!S.winner) endPly();
    }
    out.push(trace);
  }
  if (typeof ADV_DETOUR_OFF === 'object') ADV_DETOUR_OFF = {};
  return out;
};
"""



ORDER_JS = PRELUDE + r"""
// 0361 (Nova MAJOR): the ordering invariant. Every assault (a doMove onto an
// attack target) must run BEFORE any split in the same turn, so a split can
// never reduce the support a later stack's assault reads or receives. Same
// source runs on the iteration-2 page, which is where the violation is shown.
window.__splitOrder = function (games) {
  var out = { games: games, turns: 0, assaults: 0, splits: 0, splitLogSplits: 0,
              splitBeforeAssault: 0, supportSplitEarlier: 0, unclassified: 0 };
  for (var g = 0; g < games; g++) {
    window.__setSeed(7000 + g * 37);
    S = newState(randomLayout(V11_SHAPE));
    S.winner = null; S.fogOn = (g % 2 === 1); S.arch = ARCH_ORDER[g % ARCH_ORDER.length];
    var arch = S.arch;
    // A split needs movable >= 4, and a capital starts with 3 (nord) / 4 (ember),
    // so the ordering only has anything to order from the second turn on: play
    // eight plies and judge each side's turn separately, which is the scope of
    // the invariant.
    for (var turn = 0; turn < 8 && !S.winner; turn++) {
      var log = [];
      var _dm = doMove;
      doMove = function (side2, from, to, count, support) {
        var mv = movable(S.tiles[from]);
        // an assault is a step onto an ADJACENT attack target; a two-tile
        // Logistics move at an enemy two squares out is not one (it fails in
        // moveDestinations and never fights).
        var attack = isAttackTarget(S.tiles[to], side2) && manhattan(from, to) === 1;
        // a split is a partial move that leaves two or more armies behind; a
        // garrison move leaves exactly one, so this cannot be mistaken for one.
        var isSplit = !attack && count < mv && (mv - count) >= 2;
        var sup = support ? movable(S.tiles[support]) : null;
        var r = _dm.apply(null, arguments);
        log.push({ k: attack ? 'a' : (isSplit ? 's' : 'm'), from: from, to: to,
                   count: count, support: support, sup: sup, r: !!r });
        return r;
      };
      aiTakeTurn(S.turn, 'advanced', S.turn === 'nord' ? 'balanced' : arch);
      doMove = _dm;
      out.turns++;
      var nS = 0, splitLogs = (S.splitLog || []).length;
      for (var i = 0; i < log.length; i++) {
        if (log[i].k === 's') nS++;
        if (log[i].k === 'a') {
          out.assaults++;
          for (var j = 0; j < i; j++) if (log[j].k === 's') { out.splitBeforeAssault++; break; }
          if (log[i].support) {
            for (var m = 0; m < i; m++) if (log[m].k === 's' && log[m].from === log[i].support) { out.supportSplitEarlier++; break; }
          }
        }
      }
      out.splits += nS;
      if (!S.winner) endPly();
    }
    out.splitLogSplits += (S.splitLog || []).length;
  }
  if (out.splits !== out.splitLogSplits) out.unclassified = Math.abs(out.splits - out.splitLogSplits);
  return out;
};
"""


FIXTURE_JS = PRELUDE + r"""
// 0361 (Nova MAJOR) -- the scripted position. A splitter with no adjacent enemy
// (G7, 8 armies) and an attacker with a winnable one (B2, 5 armies next to a
// 2-army nord stack). Pre-fix the split runs first, in the splitter's own
// iteration; post-fix every assault has already been decided and executed.
window.__orderFixture = function () {
  window.__setSeed(31337);
  S = newState(fixedLayout(V11_SHAPE));
  window.__clearBoardExtras();
  var capE = capitalOf('ember'), capN = capitalOf('nord');
  S.winner = null; S.fogOn = true; S.fog = { nord: [], ember: [] };
  S.techs.ember = []; S.techs.nord = []; S.gold.nord = 0; S.gold.ember = 0;
  S.splitCount = { nord: 0, ember: 0 }; S.splitLog = [];
  S.tiles['G7'].owner = 'ember'; S.tiles['G7'].armies = 8; S.tiles['G7'].spent = 0; S.tiles['G7'].immobile = 0;
  S.tiles['F7'].owner = null; S.tiles['F7'].armies = 0;
  S.tiles['G6'].owner = null; S.tiles['G6'].armies = 0;
  S.tiles['B2'].owner = 'ember'; S.tiles['B2'].armies = 5; S.tiles['B2'].spent = 0; S.tiles['B2'].immobile = 0;
  S.tiles['B1'].owner = 'nord'; S.tiles['B1'].armies = 2; S.tiles['B1'].spent = 0; S.tiles['B1'].immobile = 0;
  S.fog.ember = [capE, 'G7', 'B2', 'B1', 'F7', 'G6'];
  S.fog.nord = [capN, 'B1'];
  var log = [], _dm = doMove;
  doMove = function (side2, from, to, count, support) {
    var mv = movable(S.tiles[from]);
    var attack = isAttackTarget(S.tiles[to], side2) && manhattan(from, to) === 1;
    var isSplit = !attack && count < mv && (mv - count) >= 2;
    var r = _dm.apply(null, arguments);
    log.push({ k: attack ? 'a' : (isSplit ? 's' : 'm'), from: from, to: to, count: count, mv: mv, ok: !!r });
    return r;
  };
  aiTakeTurn('ember', 'advanced', 'explorer');
  doMove = _dm;
  return {
    order: log.map(function (e) { return e.k + ':' + e.from + '>' + e.to; }).join(' '),
    kinds: log.map(function (e) { return e.k; }).join(''),
    assaultSupport: (function () {
      for (var i = 0; i < log.length; i++) if (log[i].k === 'a') return log[i].count;
      return null;
    })(),
    splitLog: (S.splitLog || []).length,
    b1Owner: S.tiles['B1'].owner
  };
};
"""

MINOR_JS = r"""
window.__splitCount = function (oldCode) {
  var res = {};
  // 1) encode -> decode round-trip preserves the split cap
  window.__setSeed(91);
  S = newState(randomLayout(V11_SHAPE));
  S.winner = null; S.fogOn = true;
  S.splitCount = { nord: 1, ember: 2 };
  var back = decodeState(encodeState());
  res.roundTrip = { nord: back.splitCount.nord, ember: back.splitCount.ember };
  // 2) a code written before the field existed (iteration 2's page) decodes as 0
  res.old = null;
  if (oldCode) {
    try {
      var ob = decodeState(oldCode);
      res.old = ob.splitCount;
      res.oldOk = !!ob.tiles;
    } catch (e) { res.old = String(e); res.oldOk = false; }
  }
  // 3) at the cap a side splits no more; the same position with the cap unspent
  //    is the control that the fixture is a splitting position at all.
  function fixture(cap) {
    window.__setSeed(4242);
    S = newState({ shape: { cols: 7, rows: 7 }, capitals: { nord: 'A1', ember: 'C5' }, towns: {} });
    window.__clearBoardExtras();
    S.winner = null; S.fogOn = true;
    S.fog = { nord: [capitalOf('nord')], ember: [capitalOf('ember')] };
    S.tiles[capitalOf('ember')].owner = 'ember';
    S.tiles[capitalOf('ember')].armies = 8;
    S.splitCount = { nord: 0, ember: cap };
    S.splitLog = [];
    aiTakeTurn('ember', 'advanced', 'explorer');
    return { splits: (S.splitLog || []).length, log: (S.splitLog || []).slice() };
  }
  res.free = fixture(0);
  res.capped = fixture(2);
  // 4) the legacy 6x5 shape keeps the cap as well (Nova re-review finding): a
  //    v1.0 board runs the same Advanced bot, so the field must not be gated
  //    behind the v4 code path.
  try {
    S = newState(fixedLayout(V10_SHAPE));
    S.splitCount = { nord: 0, ember: 2 };
    var lc = encodeState();
    res.legacyPrefix = lc.slice(0, 4);
    res.legacy = decodeState(lc).splitCount;
  } catch (e) { res.legacy = String(e); res.legacyPrefix = null; }
  return res;
};
"""

def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def serve(path):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                            cwd=path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc, "http://127.0.0.1:%d/index.html" % port
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("no server")


def rates(games):
    agg = {}
    for g in games:
        a = agg.setdefault(g["arch"], {"offT": 0, "offC": 0, "onT": 0, "onC": 0, "claims": 0, "games": 0})
        a["games"] += 1
        a["claims"] += len(g["claims"])
        a["splits"] = a.get("splits", 0) + g.get("splits", 0)
        if g.get("after6") is not None:
            a["after6"] = a.get("after6", 0) + g["after6"]; a["after6n"] = a.get("after6n", 0) + 1
        claimed = set(c["id"] for c in g["claims"])
        for t in g["inv"]:
            k = "off" if t["off"] else "on"
            a[k + "T"] += 1
            if t["id"] in claimed:
                a[k + "C"] += 1
    return agg


def table(name, agg):
    tot = {"offT": 0, "offC": 0, "onT": 0, "onC": 0}
    print("  -- %s" % name)
    for arch in ["conqueror", "explorer", "economist", "balanced"]:
        a = agg[arch]
        for k in tot:
            tot[k] += a[k]
        print("     %-10s off %2d/%2d (%5.1f%%)  on %2d/%2d (%5.1f%%)  claims/game %.2f  splits/game %.2f  revealed>6 %.2f"
              % (arch, a["offC"], a["offT"], 100.0 * a["offC"] / max(1, a["offT"]),
                 a["onC"], a["onT"], 100.0 * a["onC"] / max(1, a["onT"]), a["claims"] / a["games"],
                 a.get("splits", 0) / a["games"], a.get("after6", 0) / max(1, a.get("after6n", 1))))
    print("     %-10s off %2d/%2d (%5.1f%%)  on %2d/%2d (%5.1f%%)  splits/game %.2f  revealed>6 %.2f"
          % ("POOLED", tot["offC"], tot["offT"], 100.0 * tot["offC"] / max(1, tot["offT"]),
             tot["onC"], tot["onT"], 100.0 * tot["onC"] / max(1, tot["onT"]),
             sum(a.get("splits", 0) for a in agg.values()) / max(1, sum(a["games"] for a in agg.values())),
             sum(a.get("after6", 0) for a in agg.values()) / max(1, sum(a.get("after6n", 1) for a in agg.values()))))
    return tot


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def main():
    new_dir = sys.argv[1] if len(sys.argv) > 1 else "/home/astroboy/wt/0359/pocket-conquest-page"
    base_dir = sys.argv[2] if len(sys.argv) > 2 else "/home/astroboy/wt/0354/pocket-conquest-page"
    pre_dir = sys.argv[3] if len(sys.argv) > 3 else None   # iteration-2 build (d4d81f2)
    servers = []
    try:
        pn, new_url = serve(new_dir)
        servers.append(pn)
        pb, base_url = serve(base_dir)
        servers.append(pb)
        prepg = None
        if pre_dir:
            pp, pre_url = serve(pre_dir)
            servers.append(pp)
        with sync_playwright() as p:
            b = p.chromium.launch()
            errs = []
            newpg = b.new_page()
            newpg.on("pageerror", lambda e: errs.append("new: " + str(e)))
            newpg.goto(new_url, wait_until="load")
            basepg = b.new_page()
            basepg.on("pageerror", lambda e: errs.append("base: " + str(e)))
            basepg.goto(base_url, wait_until="load")
            if pre_dir:
                pre_pg = b.new_page()
                pre_pg.on("pageerror", lambda e: errs.append("pre: " + str(e)))
                pre_pg.goto(pre_url, wait_until="load")
                pre_pg.evaluate(ORDER_JS)
                prepg_ctx = pre_pg

            print("== A fog-off suite")
            newpg.evaluate(SUITE_JS)
            basepg.evaluate(SUITE_JS)
            base_off = rates(basepg.evaluate("() => window.__suite(false)"))
            new_off = rates(newpg.evaluate("() => window.__suite(false)"))
            tbase = table("baseline 0354", base_off)
            tnew = table("new 0359", new_off)
            pooled_new = 100.0 * tnew["offC"] / max(1, tnew["offT"])
            per_arch_ok = all(100.0 * new_off[a]["offC"] / max(1, new_off[a]["offT"]) >= 20.0
                              for a in new_off)
            print("  baseline pooled off-path: %.1f%%  new: %.1f%%" % (100.0 * tbase["offC"] / max(1, tbase["offT"]), pooled_new))
            check("A1 fog-off off-path pooled >= 40%", pooled_new >= 40.0, "%.1f%%" % pooled_new)
            check("A2 fog-off every archetype >= 20%", per_arch_ok,
                  json.dumps({a: round(100.0 * new_off[a]["offC"] / max(1, new_off[a]["offT"]), 1) for a in new_off}))

            print("== B fog-on suite")
            base_on = rates(basepg.evaluate("() => window.__suite(true)"))
            new_on = rates(newpg.evaluate("() => window.__suite(true)"))
            tb2 = table("baseline 0354", base_on)
            tn2 = table("new 0359", new_on)
            pooled_on = 100.0 * tn2["offC"] / max(1, tn2["offT"])
            print("  baseline pooled off-path: %.1f%%  new: %.1f%%" % (100.0 * tb2["offC"] / max(1, tb2["offT"]), pooled_on))
            check("B1 fog-on off-path pooled >= 45%", pooled_on >= 45.0, "%.1f%%" % pooled_on)
            sp_on = sum(a.get("splits", 0) for a in new_on.values()) / max(1, sum(a["games"] for a in new_on.values()))
            def after6(aggd):
                return sum(a.get("after6", 0) for a in aggd.values()) / max(1, sum(a.get("after6n", 1) for a in aggd.values()))
            rev_new, rev_base = after6(new_on), after6(base_on)
            # iteration 1's published per-archetype figures (19.0 / 27.6 / 22.1 / 25.4)
            it1 = {"conqueror": 19.0, "explorer": 27.6, "economist": 22.1, "balanced": 25.4}
            it1_pooled = sum(it1.values()) / 4.0
            per_arch_rev = {a: 100.0 * 0 + new_on[a].get("after6", 0) / max(1, new_on[a].get("after6n", 1)) for a in new_on}
            print("   fog-on scout splits/game %.2f" % sp_on)
            print("   revealed after ply6 new %.2f  base-0354 %.2f  iteration-1 (published) %.2f"
                  % (rev_new, rev_base, it1_pooled))
            print("   per archetype: new %s  iteration-1 %s"
                  % (json.dumps({a: round(v, 1) for a, v in per_arch_rev.items()}), json.dumps(it1)))
            check("B2 mean scout splits per game >= 1.0", sp_on >= 1.0, "%.2f" % sp_on)
            check("B3 revealed-after-ply6 pooled improves >= 2 vs the iteration-1 baseline",
                  rev_new - it1_pooled >= 2.0, "new %.1f vs it1 %.1f (%+.2f)" % (rev_new, it1_pooled, rev_new - it1_pooled))

            print("== C strength mirror (800 games) + first-contact ply")
            newpg.evaluate(MIRROR_JS)
            basepg.evaluate(MIRROR_JS)
            mir = newpg.evaluate("() => window.__mirror(800, true)")
            base_mir = basepg.evaluate("() => window.__mirror(600, false)")
            wins = sum(1 for m in mir if m["winner"] == m["newSide"])
            losses = sum(1 for m in mir if m["winner"] and m["winner"] != m["newSide"])
            draws = sum(1 for m in mir if not m["winner"])
            wr = 100.0 * wins / max(1, wins + losses)
            print("  new-side wins %d, losses %d, draws %d -> win rate %.1f%% (of decided)" % (wins, losses, draws, wr))
            fc_new = median([m["fc"] for m in mir])
            fc_base = median([m["fc"] for m in base_mir])
            print("  median first-contact ply: new %.1f  base %.1f" % (fc_new or -1, fc_base or -1))
            check("C1 new-vs-old win rate >= 47%", wr >= 47.0, "%.1f%%" % wr)
            check("C2 median first-contact ply shift <= 1",
                  fc_new is not None and fc_base is not None and abs(fc_new - fc_base) <= 1,
                  "new %s base %s" % (fc_new, fc_base))

            print("== D fog honesty")
            newpg.evaluate(FOGHONESTY_JS)
            SIG_JS = """(reveal_or_absent) => {
              window.__setSeed(777);
              S = newState(fixedLayout(V11_SHAPE)); window.__clearBoardExtras();
              S.winner = null; S.fogOn = true; S.fog = { nord: [], ember: [] };
              var capE = capitalOf('ember'), capN = capitalOf('nord');
              S.tiles['A4'].owner = 'ember'; S.tiles['A4'].armies = 5; S.tiles['A4'].immobile = 1;
              if (reveal_or_absent === 'hidden' || reveal_or_absent === 'revealed') S.tiles['C4'].treasure = { kind: 'gold', bonus: null };
              S.fog.ember = [capE, 'A4', 'B4'].concat(neighbors(capE)).concat(neighbors('A4'));
              if (reveal_or_absent === 'revealed') S.fog.ember.push('C4');
              S.fog.nord = [capN].concat(neighbors(capN));
              S.techs.ember = []; S.techs.nord = []; S.gold.nord = 0; S.gold.ember = 0;
              function sig() {
                return Object.keys(S.tiles).sort().map(function (id) {
                  var t = S.tiles[id];
                  return id + '=' + (t.owner || '-') + '/' + t.armies + '/' + (t.spent || 0) + '/' + (t.immobile || 0);
                }).join(',');
              }
              aiTakeTurn('ember', 'advanced', 'balanced');
              return sig();
            }"""
            sig_absent = newpg.evaluate(SIG_JS, 'absent')
            sig_hidden = newpg.evaluate(SIG_JS, 'hidden')
            check("D1 an unrevealed, unmapped treasure changes no decision", sig_absent == sig_hidden,
                  "identical=%s" % (sig_absent == sig_hidden))
            # and the same probe must DISCRIMINATE once the tile is revealed: the
            # revealed run's chosen position differs from the absent one.
            fh = newpg.evaluate("() => window.__fogHonesty(true)")

            print("   two-tile fixture (C4), revealed: claimed on ember turn %s (0-based; the"
                  " same fixture with no treasure is claimed on turn 1, so this fixture"
                  " measures the opening path, not the pull -- see the three-tile probe below)"
                  % fh["claimedTurn"])
            fa = newpg.evaluate("() => window.__fogAttract(6)")
            print("   three-tile attraction probe: revealed claimed on turn %s, no-treasure %s"
                  % (fa["revealed"], fa["hidden"]))
            check("D2 a revealed treasure is claimed (attraction, treasure three tiles out)",
                  fa["revealed"] is not None, "turn %s" % fa["revealed"])
            check("D2c the SAME position with the treasure absent is never claimed (test discriminates)",
                  fa["hidden"] is None, "hidden %s" % fa["hidden"])
            # attribution: the same 160 fog-off games with the detour disabled for
            # ember. If the claim rate collapses to the baseline, the pull is the
            # cause and not the adjacent-claim phase or the scout.
            det_off = rates(newpg.evaluate("""() => { ADV_DETOUR_OFF = { ember: true }; var r = window.__suite(false); ADV_DETOUR_OFF = {}; return r; }"""))
            det_off_rate = 100.0 * sum(a["offC"] for a in det_off.values()) / max(1, sum(a["offT"] for a in det_off.values()))
            print("   off-path claim rate with the detour disabled: %.1f%% (baseline 0.8%%)" % det_off_rate)
            check("D2b the mechanism is the cause: disabling the detour drops the rate back to baseline",
                  det_off_rate <= 5.0 and pooled_new >= 4 * max(det_off_rate, 1.0),
                  "on %.1f%% vs off %.1f%%" % (pooled_new, det_off_rate))

            print("== E Dec 6 scripted position")
            newpg.evaluate(DEC6_JS)
            dec6 = newpg.evaluate("() => window.__dec6()")
            ok6 = all(d["firstClaimPly"] is not None and d["firstClaimPly"] <= 10 for d in dec6)
            for d in dec6:
                print("   %-10s first eastern claim at ply %s (D5=%s E5=%s)"
                      % (d["arch"], d["firstClaimPly"], d["d5"], d["e5"]))
            check("E1 every archetype claims an eastern treasure by ply 10", ok6)

            print("== F control gating (detour off == 0354 page)")
            newpg.evaluate(GATE_JS)
            basepg.evaluate(GATE_JS)
            for arch in ["balanced", "conqueror"]:
                tn = newpg.evaluate("() => window.__gateTrace(6, '%s')" % arch)
                tb3 = basepg.evaluate("() => window.__gateTrace(6, '%s')" % arch)
                check("F1 detour-off traces identical to 0354 (%s, 6 games x 12 plies)" % arch, tn == tb3,
                      "%d traces" % len(tn))

            print("== H MAJOR: assaults decide before any split")
            newpg.evaluate(ORDER_JS)
            newpg.evaluate(FIXTURE_JS)
            if pre_dir:
                prepg_ctx.evaluate(FIXTURE_JS)
            fx_new = newpg.evaluate("() => window.__orderFixture()")
            fx_pre = prepg_ctx.evaluate("() => window.__orderFixture()") if pre_dir else None
            print("   fixture new: %s" % fx_new["order"])
            if fx_pre is not None:
                print("   fixture it2: %s" % fx_pre["order"])
            check("H1 scripted position: the assault runs and the split follows it",
                  fx_new["kinds"].startswith("a") and "s" in fx_new["kinds"] and fx_new["b1Owner"] == "ember",
                  fx_new["order"])
            if fx_pre is not None:
                check("H1b the iteration-2 build splits BEFORE that assault (test discriminates)",
                      fx_pre["kinds"].index("s") < fx_pre["kinds"].index("a"),
                      fx_pre["order"])
            ord_new = newpg.evaluate("() => window.__splitOrder(60)")
            ord_pre = prepg_ctx.evaluate("() => window.__splitOrder(60)") if pre_dir else None
            print("   randomised 60 games x 8 plies")
            print("     new : %s" % json.dumps(ord_new))
            if ord_pre is not None:
                print("     it2 : %s" % json.dumps(ord_pre))
            check("H2 no split precedes an assault in 60 randomised games",
                  ord_new["splitBeforeAssault"] == 0 and ord_new["assaults"] > 0,
                  "new %d/%d assaults" % (ord_new["splitBeforeAssault"], ord_new["assaults"]))
            check("H3 no assault ever runs with a support stack that already split",
                  ord_new["supportSplitEarlier"] == 0, "new %d" % ord_new["supportSplitEarlier"])
            check("H4 split classification matches the page's own split log",
                  ord_new["unclassified"] == 0,
                  "splits %d logged %d" % (ord_new["splits"], ord_new["splitLogSplits"]))
            if ord_pre is not None:
                print("   (iteration-2 randomised violations: %d of %d assaults; the scripted"
                      " position above is what makes the defect visible)"
                      % (ord_pre["splitBeforeAssault"], ord_pre["assaults"]))

            print("== I MINOR: splitCount travels in the share code")
            old_code = None
            if pre_dir:
                old_code = prepg_ctx.evaluate(
                    "() => { window.__setSeed(777); S = newState(randomLayout(V11_SHAPE));"
                    " S.fogOn = true; aiTakeTurn(S.turn, 'advanced', 'balanced'); return encodeState(); }")
            mn = newpg.evaluate(MINOR_JS, old_code)
            print("   round trip %s | old code %s | free splits %d | capped splits %d"
                  % (json.dumps(mn["roundTrip"]), json.dumps(mn["old"]), mn["free"]["splits"], mn["capped"]["splits"]))
            check("I1 encode -> decode preserves splitCount", mn["roundTrip"] == {"nord": 1, "ember": 2},
                  json.dumps(mn["roundTrip"]))
            check("I2 an old code with no splitCount field decodes as 0/0",
                  mn.get("oldOk") and mn["old"] == {"nord": 0, "ember": 0}, json.dumps(mn["old"]))
            check("I3 a game resumed at the cap splits no more", mn["capped"]["splits"] == 0,
                  "%d splits" % mn["capped"]["splits"])
            check("I3b the control fixture does split with the cap unspent (test discriminates)",
                  mn["free"]["splits"] >= 1, "%d splits" % mn["free"]["splits"])
            check("I4 a legacy 6x5 code keeps the cap too (Nova re-review)",
                  mn.get("legacy") == {"nord": 0, "ember": 2},
                  "%s %s" % (mn.get("legacyPrefix"), json.dumps(mn.get("legacy"))))

            check("G no page errors", not errs, json.dumps(errs[:3]))
            b.close()
    finally:
        for s in servers:
            s.terminate()
    print()
    print("RESULT: %d checks, %d failures" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILED:", fails)
        sys.exit(1)


if __name__ == "__main__":
    main()