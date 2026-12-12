"use strict";
/* ============ Friend mode: share codes ============ */
function encodeState() {
  var shape = boardShape();
  var legacy = shape.cols === 6 && shape.rows === 5; // a v1.0 game keeps the old format
  var slim = legacy
    ? { v: 2, layout: S.layout ? cloneLayout(S.layout) : fixedLayout(V10_SHAPE), gold: S.gold, turn: S.turn, ply: S.ply, winner: S.winner, tiles: {}, treasure: {} }
    : { v: 4, shape: { cols: shape.cols, rows: shape.rows }, layout: S.layout ? cloneLayout(S.layout) : fixedLayout(shape), gold: S.gold, turn: S.turn, ply: S.ply, winner: S.winner, tiles: {}, treasure: {}, fog: S.fog ? { nord: S.fog.nord.slice(), ember: S.fog.ember.slice() } : null };
  slim.spent = {};
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    slim.tiles[id] = legacy ? [t.owner, t.armies, t.acquiredPly] : [t.owner, t.armies, t.acquiredPly, t.militia || 0, t.barbarians || 0, t.camp ? 1 : 0];
    if (t.spent > 0) slim.spent[id] = t.spent; // 0312: counts, not a marker (v4)
    if (t.treasure) slim.treasure[id] = { kind: t.treasure.kind, bonus: t.treasure.bonus };
  });
  slim.arch = S.arch || null;   // 0326: the drawn archetype travels with the game
  // 0331: the fog switch travels too, and so does the parked snapshot when it is
  // off -- a share-code game flips consistently on both sides. A code from
  // before the switch carries neither field and decodes as fog On (below).
  // 0361 (Nova MINOR): the split cap is game state, so it travels in the code.
  // Without it a saved or shared game resets the two-split cap and a side can
  // keep splitting after a reload. Only written when one was used, so an
  // untouched game's code is byte-identical to iteration 2's. Written for the
  // legacy (6x5) shape too -- Nova's re-review: a v1.0 board runs the same
  // Advanced bot, so gating this on `!legacy` was a hole.
  if (S.splitCount && ((S.splitCount.nord | 0) > 0 || (S.splitCount.ember | 0) > 0)) {
    slim.splitCount = { nord: S.splitCount.nord | 0, ember: S.splitCount.ember | 0 };
  }
  if (!legacy) {
    slim.fogOn = S.fogOn !== false;
    if (S.fogOn === false && S.fogSnap && S.fogSnap.nord && S.fogSnap.ember) {
      slim.fogSnap = { nord: S.fogSnap.nord.slice(), ember: S.fogSnap.ember.slice() };
    }
    // 0335: the Cartography map travels as an OPTIONAL field (an older page
    // simply ignores it), so a mid-game share keeps the map its buyer paid for.
    if (S.map && ((S.map.nord || []).length || (S.map.ember || []).length)) {
      slim.map = { nord: (S.map.nord || []).slice(), ember: (S.map.ember || []).slice() };
    }
    // 0335 correction: the task assumed research already travelled in share
    // codes; it did not (the tech list was never encoded), which would hand a
    // reloaded game a Cartography MAP with no tech behind it. The list is now an
    // optional field, so a map and its tech always arrive together.
    if ((S.techs.nord || []).length || (S.techs.ember || []).length) {
      slim.techs = { nord: techsOf("nord"), ember: techsOf("ember") };
    }
  }
  var json = JSON.stringify(slim);
  var b64 = btoa(unescape(encodeURIComponent(json))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return (legacy ? "PC1." : "PC3.") + b64;
}
function decodeState(code, opts) {
  code = code.trim();
  if (code.indexOf("PC1.") !== 0 && code.indexOf("PC2.") !== 0 && code.indexOf("PC3.") !== 0) throw new Error("That doesn't look like a Pocket Conquest code (it should start with PC1. or PC3.).");
  var b64 = code.slice(4).replace(/-/g, "+").replace(/_/g, "/");
  while (b64.length % 4) b64 += "=";
  var slim = JSON.parse(decodeURIComponent(escape(atob(b64))));
  if (!slim.tiles || !slim.gold) throw new Error("Code is incomplete.");
  // Shape: named in a PC3 code; otherwise inferred from the code's own tiles,
  // and an old code with no tiles at all is the v1.0 fixed board.
  var shape = slim.shape;
  if (!shape || !shape.cols || !shape.rows) {
    var probe = {};
    Object.keys(slim.tiles).forEach(function (id) { probe[id] = 1; });
    shape = shapeFromTiles(probe);
    if (!shape.cols || !shape.rows) shape = { cols: 6, rows: 5 };
  }
  // 0364 A: a share code is pasted input, so the board shape is bounded before
  // it reaches newState -- a crafted "cols: 10000" would otherwise ask this
  // page to build a hundred-million-tile board. The board sizes this game has
  // ever written are 6x5 and 7x7; 4..12 leaves room for both with margin.
  var wantCols = +shape.cols, wantRows = +shape.rows;
  if (!isFinite(wantCols) || !isFinite(wantRows) ||
      wantCols !== (wantCols | 0) || wantRows !== (wantRows | 0) ||
      wantCols < 4 || wantCols > 12 || wantRows < 4 || wantRows > 12) {
    throw new Error("That code asks for a " + wantCols + "x" + wantRows +
      " board; Pocket Conquest plays boards from 4 to 12 columns and rows.");
  }
  shape = { cols: wantCols, rows: wantRows };
  var layoutForGame = (slim.v >= 2 && slim.layout) ? slim.layout : fixedLayout(shape);
  layoutForGame.shape = { cols: shape.cols, rows: shape.rows };
  var fresh = newState(layoutForGame);
  // 0364 A (Nova finding 2): every numeric field a code carries is a count or a
  // turn marker, so each is clamped to a state-safe range. The engine never
  // writes outside these, so valid codes decode exactly as before; a crafted
  // negative or absurd count cannot reach the engine.
  var clampInt = function (v, lo, hi) {
    var n = v | 0;
    return n < lo ? lo : (n > hi ? hi : n);
  };
  Object.keys(fresh.tiles).forEach(function (id) {
    var a = slim.tiles[id];
    if (a) {
      // 0364 A: the owner string comes from pasted input. The engine writes
      // null for an unowned tile and "neutral" for a town, so both are kept;
      // any other string decodes as neutral instead of becoming a side the
      // rules do not know.
      var ow = a[0];
      fresh.tiles[id].owner = (ow === null || ow === undefined ||
        ow === "nord" || ow === "ember" || ow === "neutral") ? (ow || null) : "neutral";
      fresh.tiles[id].armies = clampInt(a[1], 0, 9999);
      fresh.tiles[id].acquiredPly = clampInt(a[2], 0, 99999);
      fresh.tiles[id].immobile = 0; // incoming side is fresh
      fresh.tiles[id].militia = clampInt(a[3] !== undefined
        ? a[3]
        : (fresh.tiles[id].terrain === "town" && a[0] === "neutral" ? a[1] : 0), 0, 9999);
      fresh.tiles[id].barbarians = clampInt(a[4] !== undefined ? a[4] : 0, 0, 9999);
      fresh.tiles[id].camp = !!a[5];
    }
  });
  // Restore the sender's treasures exactly; codes from before treasures
  // existed carry no treasure field, so clear the fresh random placement.
  // 0364 A: treasure kind comes from pasted input too; only the kinds the
  // engine itself places are honoured, and an unknown kind decodes as no
  // treasure rather than as a field the rest of the rules do not understand.
  Object.keys(fresh.tiles).forEach(function (id) {
    var tr = slim.treasure && slim.treasure[id];
    var kindOk = tr && (tr.kind === "gold" || tr.kind === "armies" || tr.kind === "relic");
    fresh.tiles[id].treasure = kindOk
      ? { kind: tr.kind, bonus: (tr.bonus === "attack" || tr.bonus === "defense") ? tr.bonus : null }
      : null;
  });
  // The spent counts travel with the code (0306 marker, 0312 counts): a
  // mid-turn position keeps exactly the armies that already moved spent.
  // A v3 or older code carries the old 1-per-tile marker, where a moved tile
  // meant a fully spent stack, so it decodes to spent = armies.
  if (slim.spent) {
    Object.keys(slim.spent).forEach(function (id) {
      var ft = fresh.tiles[id];
      if (!ft) return;
      var v = slim.spent[id];
      if (!v) return;
      if (slim.v >= 4) ft.spent = Math.max(0, Math.min(ft.armies, v | 0));
      else ft.spent = ft.armies;
    });
  }
  // Fog came in with v1.1: a code that carries it restores the sender's exact
  // reveal state; an older code (no fog) plays as the open board it was.
  if (slim.v >= 3 && slim.fog && slim.fog.nord && slim.fog.ember) {
    fresh.fog = { nord: slim.fog.nord.slice(), ember: slim.fog.ember.slice() };
  } else if (slim.v >= 3) {
    fresh.fog = null;
  }
  // 0331: the switch. A code written with fog off says so and carries the parked
  // snapshot (if any); a code from before the switch carries no flag and decodes
  // as fog On whenever it carries fog -- today's behaviour. A fogless 6x5 code is
  // fog-off by construction, because that board has no fog to switch.
  if (typeof slim.fogOn === "boolean") fresh.fogOn = slim.fogOn && !!fresh.fog;
  else fresh.fogOn = !!fresh.fog;
  // 0335: research travels (optional field). A pre-0335 code carries none, so
  // it decodes with the empty tech lists it always did.
  if (slim.techs && Array.isArray(slim.techs.nord) && Array.isArray(slim.techs.ember)) {
    fresh.techs = {
      nord: slim.techs.nord.filter(function (t) { return !!TECHS[t]; }),
      ember: slim.techs.ember.filter(function (t) { return !!TECHS[t]; })
    };
  }
  // 0335: restore the buyer's Cartography map when the code carries one. Absent
  // (every pre-0335 code) leaves both sides unmapped -- and since those codes
  // were written with both capitals in the reveal sets, capitals stay face-up
  // there exactly as they were.
  if (slim.map) {
    fresh.map = {
      nord: (slim.map.nord || []).filter(function (id) { return !!fresh.tiles[id]; }),
      ember: (slim.map.ember || []).filter(function (id) { return !!fresh.tiles[id]; })
    };
  }
  if (fresh.fogOn) {
    fresh.fogSnap = null;
  } else {
    fresh.fog = null;
    fresh.fogSnap = (slim.fogSnap && slim.fogSnap.nord && slim.fogSnap.ember)
      ? { nord: slim.fogSnap.nord.slice(), ember: slim.fogSnap.ember.slice() }
      : null;
  }
  // 0331 review pass: a loaded game's switch becomes this device's setting too,
  // so the Settings control, the board and the next new game all agree instead
  // of the control reporting a preference the game in front of you contradicts.
  if (rulesV11(shape) && opts && opts.adopt) storageSet(FOG_KEY, fresh.fogOn ? "on" : "off");
  // 0326: a code written by an Advanced game carries its archetype; codes from
  // before it (and all Normal/Noob games) carry nothing and start undrawn.
  fresh.arch = (slim.arch && ARCH_NAMES[slim.arch]) ? slim.arch : null;
  // 0361 (Nova MINOR): the split cap, decoded. A code from before this field
  // carries none and decodes as 0/0 -- the cap is unspent, exactly as it was on
  // the page that wrote it.
  fresh.splitCount = {
    nord: Math.max(0, (slim.splitCount && slim.splitCount.nord) | 0),
    ember: Math.max(0, (slim.splitCount && slim.splitCount.ember) | 0)
  };
  // 0364 A: gold is clamped the way the engine's own economy expects it --
  // 0..9999 -- so a crafted code cannot start a game at a negative or absurd
  // treasury. Valid codes are untouched (the engine never writes past the cap).
  var clampGold = function (v) { return Math.max(0, Math.min(9999, v | 0)); };
  fresh.gold = { nord: clampGold(slim.gold.nord), ember: clampGold(slim.gold.ember) };
  fresh.turn = slim.turn === "ember" ? "ember" : "nord";
  // 0364 A (Nova findings 1-2): the turn counter is a positive integer and the
  // winner is one of the two sides -- the code's own strings otherwise reach
  // the banner, which indexes FACTION/SIDE_NAME by that value.
  fresh.ply = clampInt(slim.ply, 1, 99999) || 1;
  fresh.winner = (slim.winner === "nord" || slim.winner === "ember") ? slim.winner : null;
  fresh.log = [{ ply: fresh.ply, side: fresh.turn, kind: "note", text: "Game loaded from a share code (" + shape.cols + "x" + shape.rows + " board). " + SIDE_NAME[fresh.turn] + " to move." }];
  return fresh;
}

