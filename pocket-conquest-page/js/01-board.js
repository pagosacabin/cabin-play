
"use strict";
/* ============ Board definition ============ */
// v1.1 (task 0292a): 7 columns (A-G) x 7 rows (1-7), seven fixed hills, four
// towns, and town militia growth. A v1.0 game (6x5, three towns) still loads
// from its own share code and is rendered at its own size.
// 0369 Part D: eight columns. A 6x5 or 7x7 board simply uses a prefix of this
// list, and tileId()/parseId() are index-based, so adding H changes no existing
// coordinate.
var COLS = ["A","B","C","D","E","F","G","H"];
var VERSION = "v1.1";          // the RULES version that travels to the bridge
// 0330: the PRODUCT version, shown on the menu, in the How to Play header and in
// the tab title. One constant, rendered by applyProductVersion() -- there is no
// second literal to drift. (VERSION above is the rules/game protocol version and
// is unrelated: it is what the bridge reads, not what a player sees.)
// 0373 Part E: the preview build identifies itself. Juno's brief: reviewers and
// playtesters read the footer mark "POCKET CONQUEST 0.8" as the build version and
// reviewed the wrong thing, so the preview carries the next product version AND a
// preview/build marker. The live 0.8 file is a separate artifact on the host and is
// not rebuilt from this branch, so its label cannot move with this constant.
var PRODUCT_VERSION = "0.9";
var PRODUCT_STAGE = " preview";
var PRODUCT_BUILD = " \u00b7 build 0373";
function applyProductVersion() {
  // The static <title> carries no version on purpose: the constant above is the
  // only version literal in the file, so the title, the menu mark and the How to
  // Play header cannot drift apart (Copilot 0330 NIT).
  document.title = "Pocket Conquest " + PRODUCT_VERSION + PRODUCT_STAGE + PRODUCT_BUILD;
  var els = document.querySelectorAll("[data-product-version]");
  for (var i = 0; i < els.length; i++) els[i].textContent = PRODUCT_VERSION + PRODUCT_STAGE;
  var bt = document.querySelectorAll("[data-product-build]");
  for (var j = 0; j < bt.length; j++) bt[j].textContent = PRODUCT_BUILD;
}
// v1.1 fog of war + barbarians (0292c): three hidden camps of two armies each.
var BARBARIAN_CAMPS = 3;
var BARBARIAN_ARMIES = 2;
var V11_SHAPE = { cols: 7, rows: 7 };
var V10_SHAPE = { cols: 6, rows: 5 };
// 0369 Part D: the third board size. Same rules generation as 7x7 (fog,
// barbarians, town growth, tech tree); only the counts and the fixed layout scale
// with board area. 64/49 = 1.31x the tiles of the baseline.
var V12_SHAPE = { cols: 8, rows: 8 };
var HILLS = { B1:1, C2:1, D4:1, F1:1, A5:1, D6:1, G3:1 };
// Nine fixed hills on 8x8 (7 x 1.31 = 9.2, rounded to 9), spread so no capital and
// no town sits on one and no half of the board is bare.
var HILLS_8 = { B1:1, D2:1, F1:1, G2:1, H4:1, C4:1, A6:1, E6:1, D8:1 };
var TOWNS = {
  D1: { name: "Northford", militia: 1 },
  G5: { name: "Crossroads", militia: 2 },
  C5: { name: "Southmere", militia: 1 },
  E3: { name: "Millbrook", militia: 1 }
};
var CAPITALS = {
  B2: { side: "nord", name: "Nordhold" },
  F6: { side: "ember", name: "Emberhold" }
};
var TOWN_DEFS = [
  { name: "Northford", militia: 1 },
  { name: "Crossroads", militia: 2 },
  { name: "Southmere", militia: 1 },
  { name: "Millbrook", militia: 1 }
];
var TOWN_GROWTH_TURNS = 3; // every third turn...
var TOWN_GROWTH_MAX = 4;   // ...each town gains 1 militia, capped here
/* 0369 Part D: the board-size table. One place decides what a size looks like, so
   the "v1.1 rules" tests below are a properties of the SHAPE, not a `cols === 7`
   literal repeated in nine functions.

     size   tiles  towns  camps  treasures  hills   rules
     6x5     30      3      0      2-3        0     v1.0 (legacy, open board)
     7x7     49      4      3      3-4        7     v1.1
     8x8     64      5      4      4-5        9     v1.1

   The 8x8 counts are the 7x7 baseline scaled by board area (64/49 = 1.31):
   towns 4 -> 5.2 -> 5, camps 3 -> 3.9 -> 4, treasures 3-4 -> 4-5, hills 7 -> 9.2
   -> 9. Loot per tile therefore FALLS very slightly (treasure density 0.071 ->
   0.070), which is deliberate: a bigger board already means longer marches, and
   more loot on top of that would shorten the game, not lengthen it. */
function rulesV11(shape) { return !!(shape && shape.cols >= 7); }
function hillsFor(shape) {
  if (!rulesV11(shape)) return {};
  return shape.cols >= 8 ? HILLS_8 : HILLS;
}
/* 0404 (ported onto the split tree for the preview integration): forest generation
   in clusters (2-5 tiles), 12-18% density. Capitals must have a path to center
   without crossing forest. Unchanged from the 0404 branch's generator. */
function forestsFor(shape, layout) {
  if (!rulesV11(shape)) return {};
  var width = shape.cols, height = shape.rows;
  var hills = hillsFor(shape);
  var capitals = layout ? layout.capitals : {};
  var towns = layout ? layout.towns : {};

  // 0404 fix: neighbours bounded by THIS layout's shape, not the global board.
  var localNeighbors = function (id) {
    var p = parseId(id), out = [];
    var dc = [[1, 0], [-1, 0], [0, 1], [0, -1]];
    for (var i = 0; i < dc.length; i++) {
      var c = p.col + dc[i][0], r = p.row + dc[i][1];
      if (c >= 0 && c < width && r >= 1 && r <= height) out.push(tileId(c, r));
    }
    return out;
  };

  var all = [];
  for (var r = 1; r <= height; r++) {
    for (var c = 0; c < width; c++) {
      all.push(tileId(c, r));
    }
  }

  // Tiles unavailable for forest: hills, capitals, towns
  var blocked = {};
  for (var h in hills) blocked[h] = 1;
  for (var s in capitals) blocked[capitals[s]] = 1;
  for (var t in towns) blocked[t] = 1;

  var landTiles = all.length;
  var targetCount = Math.floor(landTiles * 0.15); // 15% target

  var forests = {};
  var attempts = 0;
  while (Object.keys(forests).length < targetCount && attempts < 100) {
    attempts++;
    var candidates = all.filter(function(id) {
      return !blocked[id] && !forests[id];
    });
    if (!candidates.length) break;
    var start = candidates[Math.floor(Math.random() * candidates.length)];
    var budget = targetCount - Object.keys(forests).length;
    if (budget < 2) break;   // never leave a one-tile singleton behind
    var clusterSize = Math.min(2 + Math.floor(Math.random() * 4), budget); // 2-5

    var cluster = [start];
    var frontier = [start];
    var inCluster = { [start]: 1 };

    while (cluster.length < clusterSize && frontier.length > 0) {
      var current = frontier.shift();
      var ns = localNeighbors(current);
      shuffleArr(ns);
      for (var i = 0; i < ns.length && cluster.length < clusterSize; i++) {
        var n = ns[i];
        if (!inCluster[n] && !blocked[n] && !forests[n]) {
          inCluster[n] = 1;
          cluster.push(n);
          frontier.push(n);
        }
      }
    }

    // 0404 fix: a cluster that could not grow past its seed would be the singleton
    // the spec forbids -- drop it and try another seed instead.
    if (cluster.length < 2) continue;
    cluster.forEach(function(id) { forests[id] = 1; });

    // Check capital isolation: each capital must reach center without forest
    if (capitals.nord && capitals.ember) {
      var center = tileId(Math.floor(width/2), Math.floor(height/2) + 1);
      var nordPath = hasPathWithoutForest(capitals.nord, center, forests, shape);
      var emberPath = hasPathWithoutForest(capitals.ember, center, forests, shape);
      if (!nordPath || !emberPath) {
        cluster.forEach(function(id) { delete forests[id]; });
      }
    }
  }

  return forests;
}

function hasPathWithoutForest(start, target, forests, shape) {
  if (start === target) return true;
  var visited = {};
  var queue = [start];
  visited[start] = 1;
  while (queue.length > 0) {
    var current = queue.shift();
    if (current === target) return true;
    var p = parseId(current), ns = [];
    var dc = [[1, 0], [-1, 0], [0, 1], [0, -1]];
    for (var d = 0; d < dc.length; d++) {
      var c = p.col + dc[d][0], r = p.row + dc[d][1];
      if (c >= 0 && c < shape.cols && r >= 1 && r <= shape.rows) ns.push(tileId(c, r));
    }
    for (var i = 0; i < ns.length; i++) {
      var n = ns[i];
      if (!visited[n] && !forests[n]) {
        visited[n] = 1;
        queue.push(n);
      }
    }
  }
  return false;
}
var TOWN_DEFS_8 = TOWN_DEFS.concat([{ name: "Eastwatch", militia: 2 }]);
function townDefsFor(shape) { return shape.cols >= 8 ? TOWN_DEFS_8 : TOWN_DEFS; }
function townCountFor(shape) { return shape.cols >= 8 ? 5 : (rulesV11(shape) ? 4 : 3); }
function campCountFor(shape) { return shape.cols >= 8 ? 4 : (rulesV11(shape) ? 3 : 0); }
function treasureBaseFor(shape) { return shape.cols >= 8 ? 4 : (rulesV11(shape) ? 3 : 2); }
function minCapitalGapFor(shape) { return shape.cols >= 8 ? 6 : (rulesV11(shape) ? 5 : 4); }
/* 0369 Part D: the board size is a player choice, presented beside 6x5 and 7x7.
   Persisted like the fog and drama switches; a stored value that this page does
   not know falls back to 7x7 rather than dealing an unknown board. */
var BOARD_SIZE_KEY = "pc-boardsize";
var BOARD_SIZES = { "6x5": V10_SHAPE, "7x7": V11_SHAPE, "8x8": V12_SHAPE };
function preferredSize() {
  var v = storageGet(BOARD_SIZE_KEY);
  return BOARD_SIZES[v] ? v : "7x7";
}
function preferredShape() { return BOARD_SIZES[preferredSize()]; }
function shapeLabel(shape) { return shape.cols + "\u00d7" + shape.rows; }
function setBoardSize(key) {
  if (!BOARD_SIZES[key]) return;
  storageSet(BOARD_SIZE_KEY, key);
  renderBoardSizeControl();
}
var CAPITAL_NAMES = { nord: "Frosthold", ember: "Emberhold" };
/* 0308: the two courts and their sigils. Nordhold flies the wolf in steel and
   frost; the Ember Court flies the phoenix in fire and gold. The barbarians
   fly nothing — that absence is their identity, so EMBLEM has no entry for
   them and every caller that draws a faction badge is guarded. */
var FACTION = {
  nord: { name: "Nordhold", capital: "Frosthold", emblem: "wolf" },
  ember: { name: "Ember Court", capital: "Emberhold", emblem: "phoenix" }
};
var EMBLEM = {
  wolf: '<img class="emblem-img" src="art/emblem-wolf.4e3b86a25b.webp" alt="" aria-hidden="true">',
  phoenix: '<img class="emblem-img" src="art/emblem-phoenix.68bf19c570.webp" alt="" aria-hidden="true">'
};
var BANNER = {
  wolf: BANNER_FRAME("art/emblem-wolf.4e3b86a25b.webp"),
  phoenix: BANNER_FRAME("art/emblem-phoenix.68bf19c570.webp")
};
function BANNER_FRAME(src) {
  return '<svg viewBox="0 0 40 66" aria-hidden="true" focusable="false">' +
    '<image href="' + src + '" x="3" y="4" width="34" height="54" preserveAspectRatio="xMidYMid slice"/>' +
    '<path d="M4 3 H36 V55 L20 63 L4 55 Z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>' +
    '<path d="M4 3 H36 V55 L20 63 L4 55 Z" fill="currentColor" fill-opacity=".10"/>' +
    '</svg>';
}
function fillEmblems(root) {
  var nodes = (root || document).querySelectorAll("[data-emblem]");
  for (var i = 0; i < nodes.length; i++) {
    var kind = nodes[i].getAttribute("data-emblem");
    var src = nodes[i].getAttribute("data-banner") ? BANNER[kind] : EMBLEM[kind];
    if (src) nodes[i].innerHTML = src;
  }
}
function shuffleArr(arr) {
  for (var i = arr.length - 1; i > 0; i--) {
    var j = Math.floor(Math.random() * (i + 1));
    var tmp = arr[i]; arr[i] = arr[j]; arr[j] = tmp;
  }
  return arr;
}
function cloneLayout(layout) { return JSON.parse(JSON.stringify(layout)); }
function fixedLayout(shape) {
  var sh = shape || V11_SHAPE;
  if (sh.cols === 6) {
    return {
      shape: { cols: 6, rows: 5 },
      capitals: { nord: "B5", ember: "E1" },
      towns: {
        D1: { name: "Northford", militia: 1 },
        B3: { name: "Crossroads", militia: 2 },
        E5: { name: "Southmere", militia: 1 }
      }
    };
  }
  // 0369 Part D: 8x8. Capitals stay in opposite corners exactly as 7x7 does
  // (B2 vs G7 mirrors B2 vs F6 on the larger grid); five towns, no town and no
  // hill on a capital, and the same names with Eastwatch added as the fifth.
  if (sh.cols >= 8) {
    return {
      shape: { cols: 8, rows: 8 },
      capitals: { nord: "B2", ember: "G7" },
      towns: {
        D1: { name: "Northford", militia: 1 },
        G4: { name: "Crossroads", militia: 2 },
        C6: { name: "Southmere", militia: 1 },
        E4: { name: "Millbrook", militia: 1 },
        F8: { name: "Eastwatch", militia: 2 }
      },
      forests: { C3:1, D3:1, E3:1, F6:1, G6:1, B7:1, C7:1, D7:1 }
    };
  }
  return {
    shape: { cols: 7, rows: 7 },
    capitals: { nord: "B2", ember: "F6" },
    towns: {
      D1: { name: "Northford", militia: 1 },
      G5: { name: "Crossroads", militia: 2 },
      C5: { name: "Southmere", militia: 1 },
      E3: { name: "Millbrook", militia: 1 }
    },
    forests: { C3:1, D3:1, C4:1, E4:1, F4:1, F5:1 }
  };
}
function randomLayout(shape) {
  var sh = shape || V11_SHAPE;
  var width = sh.cols, height = sh.rows;
  var hills = hillsFor(sh);
  var minGap = minCapitalGapFor(sh);      // capitals never closer than this
  var townCount = townCountFor(sh);
  var top = [], bottom = [], all = [];
  for (var r = 1; r <= height; r++) {
    for (var c = 0; c < width; c++) {
      var id = tileId(c, r);
      all.push(id);
      if (hills[id]) continue;
      if (r <= 2) top.push(id);
      if (r >= height - 1) bottom.push(id);
    }
  }
  var sides = shuffleArr(["nord", "ember"].slice());
  var topSide = sides[0], bottomSide = sides[1];
  var capitals = null;
  for (var attempt = 0; attempt < 500 && !capitals; attempt++) {
    var tp = top[Math.floor(Math.random() * top.length)];
    var bp = bottom[Math.floor(Math.random() * bottom.length)];
    if (manhattan(tp, bp) >= minGap) {
      capitals = {};
      capitals[topSide] = tp;
      capitals[bottomSide] = bp;
    }
  }
  if (!capitals) {
    // Deterministic fallback: scan shuffled candidates for a valid pair.
    var tops = shuffleArr(top.slice()), bots = shuffleArr(bottom.slice());
    for (var ti = 0; ti < tops.length && !capitals; ti++) {
      for (var bi = 0; bi < bots.length; bi++) {
        if (manhattan(tops[ti], bots[bi]) >= minGap) {
          capitals = {};
          capitals[topSide] = tops[ti];
          capitals[bottomSide] = bots[bi];
          break;
        }
      }
    }
  }
  if (!capitals) capitals = fixedLayout(sh).capitals;
  var used = {};
  used[capitals.nord] = 1;
  used[capitals.ember] = 1;
  var plains = all.filter(function (id) { return !hills[id] && !used[id]; });
  shuffleArr(plains);
  var townDefs = shuffleArr(townDefsFor(sh).slice());
  var towns = {};
  for (var k = 0; k < townCount && k < plains.length; k++) {
    towns[plains[k]] = { name: townDefs[k].name, militia: townDefs[k].militia };
  }
  // 0404: generate forests in clusters, ensuring capitals can reach center
  var layoutForForest = { shape: { cols: width, rows: height }, capitals: capitals, towns: towns };
  var forests = forestsFor({ cols: width, rows: height }, layoutForForest);

  return { shape: { cols: width, rows: height }, capitals: capitals, towns: towns, forests: forests };
}
var SIDE_NAME = { nord: "Nordhold", ember: "Ember Court", neutral: "Neutral" };
var ARMY_COST = 5;
// v1.1 tech tree (task 0292b; ordering relaxed by 0297): flat, no prerequisites,
// four techs. At most one research per turn, at any point in your own turn before
// you end it -- after moving or building is fine. Cost is paid at once and the
// effect is immediate. Every effect is paper-playable: a token on a small chart
// plus arithmetic.
var TECHS = {
  smithing:      { cost: 10, name: "Smithing",      blurb: "+1 attack in assaults" },
  fortification: { cost: 10, name: "Fortification", blurb: "+1 defense when defending" },
  logistics:     { cost: 15, name: "Logistics",     blurb: "move 2 tiles (no attack after)" },
  banking:       { cost: 15, name: "Banking",       blurb: "each town you own pays 5 instead of 4" },
  // 0335: capital fog + Cartography. The map is a fixed-feature reveal, never a
  // spy: the foe capital and every town/camp/treasure tile become known for the
  // rest of the game, but no enemy stack or army number is exposed.
  cartography:   { cost: 10, name: "Cartography",   blurb: "reveal the foe capital and all fixed terrain (towns, camps, treasures)" },
  // 0336: Siege. Contact on a 7x7 board is six-plus tiles away, so Smithing and
  // Fortification bought first sit idle while Banking compounds. Siege pays
  // against the targets that exist from turn two: +2 when attacking a town or a
  // capital, and nothing against armies in the open or against camps.
  siege:         { cost: 10, name: "Siege",         blurb: "+2 attacking towns and capitals" }
};
var TECH_ORDER = ["smithing", "fortification", "logistics", "banking", "siege", "cartography"];

function tileId(col, row) { return COLS[col] + row; }
function parseId(id) { return { col: COLS.indexOf(id.charAt(0)), row: parseInt(id.slice(1), 10) }; }
// The board in play is whichever shape its own tiles form: 7x7 for v1.1,
// 6x5 for a v1.0 game loaded from an old share code.
function shapeFromTiles(tiles) {
  var cols = 0, rows = 0;
  for (var id in tiles) {
    var p = parseId(id);
    if (p.col + 1 > cols) cols = p.col + 1;
    if (p.row > rows) rows = p.row;
  }
  return { cols: cols, rows: rows };
}
function boardShape() {
  if (S && S.tiles && Object.keys(S.tiles).length) return shapeFromTiles(S.tiles);
  if (S && S.layout && S.layout.shape) return S.layout.shape;
  return V11_SHAPE;
}
function neighbors(id) {
  var p = parseId(id), out = [];
  var sh = boardShape();
  var dc = [[1,0],[-1,0],[0,1],[0,-1]];
  for (var i = 0; i < dc.length; i++) {
    var c = p.col + dc[i][0], r = p.row + dc[i][1];
    if (c >= 0 && c < sh.cols && r >= 1 && r <= sh.rows) out.push(tileId(c, r));
  }
  return out;
}
function manhattan(a, b) {
  var x = parseId(a), y = parseId(b);
  return Math.abs(x.col - y.col) + Math.abs(x.row - y.row);
}
// Reach for a stack: range 1, or range 2 with Logistics. The intermediate tile
// of a two-tile move must not be a fight (enemy stack or militia town), and a
// two-tile move may never end on one -- a stack that moves two tiles cannot
// attack that turn.
function moveDestinations(id, side) {
  var out = {};
  var ns = neighbors(id);
  ns.forEach(function (n) { out[n] = 1; });
  if (!side || !hasTech(side, "logistics")) return out;
  ns.forEach(function (mid) {
    var mt = S.tiles[mid];
    if (defenseOf(mt) > 0 && mt.owner !== side) return; // path blocked by a fight
    if (mt.terrain === "forest") return; // 0404: forest ends movement
    neighbors(mid).forEach(function (dst) {
      if (dst === id || out[dst]) return;
      var dt = S.tiles[dst];
      if (defenseOf(dt) > 0 && dt.owner !== side) return; // no attack after two tiles
      out[dst] = 2;
    });
  });
  return out;
}
// 0319 fog honesty: reach as one side sees it. A face-down tile is unknown, so
// it never blocks a two-tile path and never reads as a fight; a plan that walks
// into a hidden defender is resolved by the engine, exactly as it is for a human.
function viewDefense(side, id) {
  var t = S.tiles[id];
  if (!t || t.owner === side) return 0;
  if (!isRevealed(side, id)) return 0;
  return defenseOf(t);
}
function moveDestinationsView(id, side) {
  var out = {};
  var ns = neighbors(id);
  ns.forEach(function (n) { out[n] = 1; });
  if (!side || !hasTech(side, "logistics")) return out;
  ns.forEach(function (mid) {
    if (viewDefense(side, mid) > 0) return;
    if (S.tiles[mid] && S.tiles[mid].terrain === "forest") return; // 0404: forest ends movement
    neighbors(mid).forEach(function (dst) {
      if (dst === id || out[dst]) return;
      if (viewDefense(side, dst) > 0) return;
      out[dst] = 2;
    });
  });
  return out;
}
// 0401 (Stephen's rule, 2026-12-14, relayed by Juno): you move only as far as you
// can see, even with Logistics. A two-tile destination is OFFERED to the human side
// only when every tile on its path -- the source, the intermediate and the
// destination -- is revealed for that side. The as-seen reach above cannot express
// this: a face-down intermediate never blocks it, so a destination revealed from
// elsewhere was highlighted through a fogged middle and the tap's doMove then
// refused it -- a highlight that did nothing and an oracle for the hidden defender.
// A one-tile destination is unchanged: moving onto a face-down neighbour is still
// how a tile gets flipped. The AI planner keeps moveDestinationsView (its range is
// a plan, not an offer, and a refused two-tile plan falls through to a one-tile
// step -- 0371), so this is a human render/tap gate only and the engine is untouched.
function moveDestinationsHuman(id, side) {
  var out = {};
  var ns = neighbors(id);
  ns.forEach(function (n) { out[n] = 1; });
  if (!side || !hasTech(side, "logistics")) return out;
  if (!isRevealed(side, id)) return out;
  ns.forEach(function (mid) {
    if (!isRevealed(side, mid)) return;
    if (viewDefense(side, mid) > 0) return;
    if (S.tiles[mid] && S.tiles[mid].terrain === "forest") return; // 0404: forest ends movement
    neighbors(mid).forEach(function (dst) {
      if (dst === id || out[dst]) return;
      if (!isRevealed(side, dst)) return;
      if (viewDefense(side, dst) > 0) return;
      out[dst] = 2;
    });
  });
  return out;
}
function d6() { return 1 + Math.floor(Math.random() * 6); }

/* ============ Treasures ============ */
// 3-4 plain tiles carry a treasure (2-3 in a v1.0 6x5 game), at least 2
// spaces (Manhattan) from any capital or town. Each is randomly a gold
// cache, reinforcements, or a relic; a relic is randomly attack or
// defense and gives +2 while its tile is held.
function placeTreasures(tiles, layout) {
  var strongholds = [];
  for (var s in layout.capitals) strongholds.push(layout.capitals[s]);
  for (var tid in layout.towns) strongholds.push(tid);
  var eligible = Object.keys(tiles).filter(function (id) {
    var t = tiles[id];
    if (t.terrain !== "plains" || t.owner !== null) return false;
    for (var i = 0; i < strongholds.length; i++) {
      if (manhattan(id, strongholds[i]) < 2) return false;
    }
    return true;
  });
  shuffleArr(eligible);
  var base = treasureBaseFor((layout && layout.shape) || boardShape());
  var count = Math.min(eligible.length, base + (Math.random() < 0.5 ? 1 : 0));
  var kinds = ["gold", "armies", "relic"];
  for (var i = 0; i < count; i++) {
    var kind = kinds[Math.floor(Math.random() * kinds.length)];
    tiles[eligible[i]].treasure = {
      kind: kind,
      bonus: kind === "relic" ? (Math.random() < 0.5 ? "attack" : "defense") : null
    };
  }
}
// Resolve a treasure claim when a side takes ownership of a treasure
// tile. Gold and reinforcements pay out once and clear the field; a
// relic stays on the tile and its new owner is the holder.
function claimTreasure(side, id) {
  var t = S.tiles[id];
  if (!t || !t.treasure) return;
  var tr = t.treasure;
  if (tr.kind === "gold") {
    S.gold[side] += 10;
    logLine("treasure", SIDE_NAME[side] + " claims a gold cache at " + id + " — <span class='gold'>+10 gold</span> (now " + S.gold[side] + ").");
    t.treasure = null;
  } else if (tr.kind === "armies") {
    t.armies += 3; t.immobile += 3;
    logLine("treasure", SIDE_NAME[side] + " claims reinforcements at " + id + " — 3 armies join the claiming stack (now " + t.armies + " there).");
    t.treasure = null;
  } else if (tr.kind === "relic") {
    logLine("treasure", SIDE_NAME[side] + " claims the " + tr.bonus + " relic at " + id + " — +2 to " +
      (tr.bonus === "attack" ? "assaults launched from " + id : "the defense of " + id) + " while they hold the tile.");
  }
  flavorLine("treasure", side);
}

/* ============ Game state ============ */
var S = null;         // game state
var ui = {
  sel: null,          // selected tile id
  moveCount: 1,
  pendingAttack: null, // {from,to,count,supports:[ids]}
  supportPicked: [],   // support tile ids combined into the pending assault
  assault: null,       // in-progress assault {side,from,to,parts,round}
  mode: "computer",
  busy: false,         // opponent thinking / animations running
  locked: false,       // friend-mode lock or juno waiting
  junoGameId: null,
  junoPollTimer: null,
  // 0340: the online friend session {base, id, token, side, ply}, or null.
  online: null,
  // 0352: in friend code play, the side THIS device pins its view to. Set on
  // creation (the side to move first) and on every code load (the side to move
  // after decode); null in computer/juno/agent games and in legacy saves.
  localSide: null,
  onlineTimer: null,
  // 0353: the shelf slot the live board belongs to (null until it is first
  // saved). Resuming a parked game sets it; a new game clears it.
  activeId: null,
  newGameArmed: false,
  started: false,     // 0303: has the player entered a game on this page load?
  // 0308: the capital-fall moment and the in-page sound.
  fallKey: null,      // "<winner>|<ply>" of the fall already announced
  fallTimer: null,
  audioUnlocked: false, // set by the first real user gesture; no sound before it
  muted: false,         // persisted in localStorage
  soundLog: [],         // cues that actually played, for the proof harness
  // 0354: Undo is UI-layer state. The stack holds PC3 snapshots of the state
  // BEFORE each undoable action (move/build), capped at 50; researchConfirm is
  // the tech a tap has armed and not yet committed. The engine never reads either.
  undoStack: [],
  researchConfirm: null
};

function newState(layout) {
  // 0326: a new game has drawn nothing yet; decodeState restores it afterwards.
  var useLayout = layout ? cloneLayout(layout) : randomLayout(preferredShape());
  if (!useLayout.shape) useLayout.shape = { cols: 6, rows: 5 }; // v1.0 layout
  // Normalise an alternate capital map shaped as { tileId: side } or
  // { tileId: { side: ... } } into the canonical { nord: id, ember: id }.
  if (useLayout.capitals && !useLayout.capitals.nord && !useLayout.capitals.ember) {
    var converted = {};
    for (var capKey in useLayout.capitals) {
      var capVal = useLayout.capitals[capKey];
      var capSideVal = typeof capVal === "string" ? capVal : (capVal && capVal.side);
      if (capSideVal === "nord" || capSideVal === "ember") converted[capSideVal] = capKey;
    }
    if (converted.nord && converted.ember) useLayout.capitals = converted;
  }
  // Validate layout shape; fall back to the fixed board if malformed.
  if (!useLayout.capitals || !useLayout.capitals.nord || !useLayout.capitals.ember || !useLayout.towns) {
    useLayout = fixedLayout(useLayout.shape);
  }
  var capByTile = {};
  for (var capSide in useLayout.capitals) capByTile[useLayout.capitals[capSide]] = capSide;
  var tiles = {};
  var shape = useLayout.shape;
  var hills = hillsFor(shape);
  for (var r = 1; r <= shape.rows; r++) {
    for (var c = 0; c < shape.cols; c++) {
      var id = tileId(c, r);
      var t = { id: id, terrain: "plains", name: "", owner: null, armies: 0, immobile: 0, spent: 0, acquiredPly: 0, capitalSide: null, militia: 0, treasure: null, camp: false, barbarians: 0 };
      if (hills[id]) t.terrain = "hills";
      if (useLayout.forests && useLayout.forests[id]) t.terrain = "forest";
      if (useLayout.towns[id]) { t.terrain = "town"; t.name = useLayout.towns[id].name; t.owner = "neutral"; t.militia = useLayout.towns[id].militia; t.armies = t.militia; }
      if (capByTile[id]) {
        var sideForCap = capByTile[id];
        t.terrain = "capital"; t.name = CAPITAL_NAMES[sideForCap] || (sideForCap === "nord" ? "Nordhold" : "Emberhold");
        t.owner = sideForCap;
        // 0322: in v1.1 Nordhold (nord) always moves first, so Ember starts with
        // 4 armies at its capital to Nordhold's 3 — the second player's tempo
        // compensation. A v1.0 6x5 game keeps the old 3/3 setup. 0369: the rule
        // follows the RULES generation (cols >= 7), so 8x8 gets it too.
        t.armies = (rulesV11(shape) && sideForCap === "ember") ? 4 : 3;
        t.acquiredPly = 0; t.capitalSide = sideForCap;
      }
      tiles[id] = t;
    }
  }
  placeTreasures(tiles, useLayout);
  var state = {
    tiles: tiles,
    layout: useLayout,
    gold: { nord: 10, ember: 10 },
    turn: "nord",
    ply: 1,
    techs: { nord: [], ember: [] },
    // 0335: Cartography's fixed-feature map. Separate from `fog` on purpose: a
    // mapped tile is KNOWN (terrain, name, treasure, camp) but not SCOUTED, so no
    // army number, militia or barbarian count is exposed by it.
    map: { nord: [], ember: [] },
    researchedPly: { nord: 0, ember: 0 },
    winner: null,
    fog: null,
    // 0331: the fog switch. `fogOn` is the per-game flag; `fog` is the reveal
    // sets and exists only while fog is on (a fogless board is exactly what a
    // v1.0 game is, and every fog reader already treats a null `fog` as "all
    // revealed"). `fogSnap` keeps the sets while the switch is off so a
    // mid-game Off -> On can restore them.
    fogOn: fogOnPref(),
    fogSnap: null,
    log: []
  };
  if (rulesV11(shape)) {
    // v1.1: hidden camps, and every tile starts face-down except the capitals'
    // rings. A v1.0 six-wide game keeps the open board -- fog and barbarians are
    // v1.1 rules, and an old share code must play as it did.
    placeCamps(tiles, useLayout);
    if (state.fogOn) {
      state.fog = { nord: [], ember: [] };
      setupReveal(state);
    }
  }
  return state;
}

/* 0347 — has anything happened on this board?
   A start path may hand the player the board already on screen only if it is a
   real game in progress. The boot board is a complete, untouched deal
   (ply 1, 10/10 gold, no techs, nothing spent), and adopting it made every
   MENU "New Game" -> opponent-card start reuse the same capitals for ever.
   This inspects the state rather than a flag, so it is also right for a board
   restored from a save or a share code, and it cannot drift when a new action
   path is added without remembering to set a flag. */
function boardTouched() {
  if (!S) return false;
  if (S.winner) return true;
  if ((S.ply | 0) > 1) return true;
  if (S.techs && ((S.techs.nord && S.techs.nord.length) || (S.techs.ember && S.techs.ember.length))) return true;
  if (S.gold && (S.gold.nord !== 10 || S.gold.ember !== 10)) return true;
  var tiles = S.tiles || {};
  for (var id in tiles) {
    if (!Object.prototype.hasOwnProperty.call(tiles, id)) continue;
    var t = tiles[id];
    if ((t.spent | 0) > 0 || (t.immobile | 0) > 0) return true;
  }
  return false;
}

// Three camps on plains at least 3 apart from either capital, so the setup
// reveal never lands on one and the camps stay hidden until a stack comes near.
function placeCamps(tiles, layout) {
  var caps = [layout.capitals.nord, layout.capitals.ember];
  var shape = layout.shape || boardShape();
  var want = campCountFor(shape);
  var eligible = Object.keys(tiles).filter(function (id) {
    var t = tiles[id];
    if (t.terrain !== "plains" || t.treasure) return false;
    for (var i = 0; i < caps.length; i++) {
      if (!caps[i] || manhattan(caps[i], id) < 3) return false;
    }
    return true;
  });
  shuffleArr(eligible);
  // Camps keep at least two tiles apart, so no two stacks are ever adjacent.
  var chosen = [];
  eligible.forEach(function (id) {
    if (chosen.length >= want) return;
    if (chosen.some(function (c) { return manhattan(c, id) < 2; })) return;
    chosen.push(id);
  });
  chosen.forEach(function (id) {
    tiles[id].camp = true;
    tiles[id].barbarians = BARBARIAN_ARMIES;
  });
}

// Tiles a side may see. A game with no fog object (v1.0) reveals everything.
// 0331/0338: a fog-OFF game is the open board for reads as well, whatever the
// parked sets hold -- the switch's contract is that both sides' sets are
// irrelevant while fog is off, and the bot reads the same function.
function isRevealed(side, id) {
  if (!S || S.fogOn === false || !S.fog || !S.fog[side]) return true;
  return S.fog[side].indexOf(id) >= 0;
}
function revealFor(side) {
  if (!S || !S.fog || !S.fog[side]) return;
  var seen = {};
  S.fog[side].forEach(function (id) { seen[id] = 1; });
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.owner === side && t.armies > 0) {
      seen[id] = 1;
      neighbors(id).forEach(function (n) { if (S.tiles[n]) seen[n] = 1; });
    }
  });
  var before = {};
  S.fog[side].forEach(function (id) { before[id] = 1; });
  S.fog[side] = Object.keys(S.tiles).filter(function (id) { return seen[id]; }).sort();
  // 0299 flavour: a barbarian stack that just came into view is an event once,
  // not a rule. Flavour only — nothing about the reveal itself changes here.
  if (side === humanSide()) {
    S.barbSeen = S.barbSeen || {};
    S.fog[side].forEach(function (id) {
      var t = S.tiles[id];
      if (!t || t.barbarians <= 0 || before[id] || S.barbSeen[id]) return;
      S.barbSeen[id] = 1;
      flavorLine("barbarianReveal", side);
    });
  }
}
// 0335: capital fog. The setup reveal used to hand BOTH capitals and their rings
// to BOTH sides, so neither side ever had to find the foe's seat. Now each side
// starts knowing only its own capital and that capital's ring; the foe capital is
// an ordinary face-down tile until adjacency (a stack of that side) reveals it.
function setupReveal(state) {
  var sh = state.layout.shape || { cols: 7, rows: 7 };
  function ring(cap) {
    var p = parseId(cap), out = [cap];
    [[1, 0], [-1, 0], [0, 1], [0, -1]].forEach(function (dc) {
      var c = p.col + dc[0], r = p.row + dc[1];
      if (c >= 0 && c < sh.cols && r >= 1 && r <= sh.rows) out.push(tileId(c, r));
    });
    return out.filter(function (id) { return !!state.tiles[id]; });
  }
  ["nord", "ember"].forEach(function (side) {
    var cap = state.layout.capitals[side];
    state.fog[side] = cap ? ring(cap).sort() : [];
  });
}

// 0335: is the capital-fog rule in play? It is the 7x7 game with fog ON. A 6x5
// game has no fog, and a fog-off game is the open board: both keep the old
// "capitals are face-up" behaviour exactly.
function capsFogInPlay() {
  return !!(S && S.fog && S.fogOn !== false && rulesV11(boardShape()));
}
// The foe capital as THIS side knows it: its tile id once the side's fog set
// contains it, otherwise null. Every bot read of the foe capital goes through
// this gate, so an unrevealed capital is not usable knowledge.
function foeCapitalKnown(side) {
  var id = capitalOf(other(side));
  if (!capsFogInPlay()) return id;
  // The capital is a FIXED feature: scouting it or a Cartography map of it both
  // make its location usable knowledge (its garrison stays hidden either way).
  return isKnown(side, id) ? id : null;
}
// Cartography: the buyer learns the foe capital and every FIXED feature
// (towns, camps, treasure tiles). Enemy stacks and their numbers stay fogged --
// a map, not spies.
function revealFixedFor(side) {
  if (!S || !S.fog || !S.fog[side]) return;
  S.map = S.map || { nord: [], ember: [] };
  var add = {};
  var foeCap = capitalOf(other(side));
  if (foeCap) add[foeCap] = 1;
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === "town" || t.camp || t.treasure) add[id] = 1;
  });
  var set = S.map[side] = (S.map[side] || []).slice();
  Object.keys(add).forEach(function (id) { if (set.indexOf(id) < 0) set.push(id); });
  set.sort();
}
// 0335: a tile this side has a map of (Cartography) but has not scouted.
function isMapped(side, id) {
  return !!(S && S.map && S.map[side] && S.map[side].indexOf(id) >= 0);
}
// A tile that may be DRAWN (terrain and fixed features) -- scouted or mapped.
function isKnown(side, id) { return isRevealed(side, id) || isMapped(side, id); }

// 0312: what a stack can still do is a COUNT, not a per-tile flag. `spent`
// is how many armies on the tile have already moved or fought this turn, and
// `immobile` is how many were raised this turn; `movable` is the stack minus
// both. Splitting a stack therefore spends only the armies that moved, so the
// remainder can still march -- and a merge spends only the arrivals, so the
// armies that were already there keep their own spent state (no leapfrogging
// a single army through merges for a second move). endPly() zeroes both
// counters for the side whose turn is beginning.
function movable(t) { return Math.max(0, t.armies - (t.immobile || 0) - (t.spent || 0)); }
// Every army that fought is spent.
function spendAll(t) { t.spent = t.armies; t.immobile = 0; }
// 0433: spend only the slice that actually fought; the unsent remainder keeps
// its move (a split-attack sends `count` and leaves the rest fresh).
function spendPortion(t, n) {
  t.spent = Math.min(t.armies, (t.spent | 0) + Math.max(0, n | 0));
  t.immobile = Math.min(Math.max(0, t.immobile | 0), t.armies - t.spent);
}
// 0344: a loss can shrink `armies` under a spent/immobile count that was set
// before it -- a stack that fought is spent to its full strength, and then a
// barbarian round (after its turn ended) or a defence loss takes armies off
// it. The bridge is the referee and requires 0 <= spent <= armies and
// immobile + spent <= armies per tile (game_state.py), so every loss site
// clamps: the survivors keep the spent state they had, capped at what is left,
// and the armies raised this turn take only what the spent count does not.
function clampStack(t) {
  if (!t) return t;
  var armies = Math.max(0, t.armies | 0);
  t.spent = Math.min(Math.max(0, t.spent | 0), armies);
  t.immobile = Math.min(Math.max(0, t.immobile | 0), armies - t.spent);
  return t;
}
// A town's militia is its own garrison: while any is left it fights instead
// of the owner's stack (v1.1 town growth, and the engine's rule).
function defenseOf(t) {
  if (t && t.barbarians > 0) return t.barbarians;
  if (t && t.terrain === "town" && t.militia > 0) return t.militia;
  return t ? t.armies : 0;
}
// 0336: Siege. +2 to the attacker's round total when the TARGET is a town or a
// capital -- fixed places, not armies in the open and not a camp. It stacks with
// Smithing (+1) and with an attack relic (+2): the arithmetic stays one line.
var TECH_SIEGE_BONUS = 2;
function siegeBonus(side, t) {
  if (!t || !hasTech(side, "siege")) return 0;
  // Review finding (0336): a barbarian stack occupying a town is fought as
  // barbarians, not as the town -- the spec excludes them, so no siege bonus.
  if (t.barbarians > 0) return 0;
  return (t.terrain === "town" || t.terrain === "capital") ? TECH_SIEGE_BONUS : 0;
}
// A tile is an attack target when someone there will fight: an enemy stack, a
// town militia, or a barbarian stack (ownerless, so `side` may be null).
function isAttackTarget(t, side) {
  if (!t) return false;
  if (t.barbarians > 0) return true;
  if (defenseOf(t) > 0 && t.owner !== side) return true;
  return false;
}
function applyDefenseLoss(t, n) {
  if (t.barbarians > 0) {
    t.barbarians = Math.max(0, t.barbarians - n);
    return clampStack(t);
  }
  if (t.terrain === "town" && t.militia > 0) {
    t.militia = Math.max(0, t.militia - n);
    if (t.owner === "neutral") t.armies = t.militia;
    return clampStack(t);
  }
  t.armies -= n;
  // 0344: the defender's stack can already be spent (it acted on its own
  // turn), so a loss here can take armies below that count.
  return clampStack(t);
}
// v1.1 town growth: at the start of every third turn (ply 3, 6, 9 ...), every
// town on the board adds one militia, capped at TOWN_GROWTH_MAX. A v1.0 6x5
// game keeps its old rules, so growth applies to 7x7 boards only.
function growTownsIfDue() {
  if (!rulesV11(boardShape())) return [];
  if (S.ply % TOWN_GROWTH_TURNS) return [];
  var grown = [];
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.terrain !== "town") continue;
    // 0318: an occupied town has 0 militia and does not regrow until the
    // occupying barbarians are destroyed (rules.md, Barbarians).
    if (t.barbarians > 0) continue;
    if (t.militia >= TOWN_GROWTH_MAX) continue;
    t.militia += 1;
    if (t.owner === "neutral") t.armies = t.militia;
    // 0401 review MAJOR 1: every growth entry carries its tile id, so the war-log fog
    // gate in 03-view.js (logLineFogged) can drop the entry for a town this side has
    // not revealed. One log line per town, so a hidden town cannot suppress the
    // growth note for revealed ones.
    grown.push(id + " " + (t.name || id) + " " + t.militia);
  }
  if (grown.length) {
    grown.forEach(function (g) {
      logLine("note", "Town growth — every third turn: " + g + " militia.");
    });
  }
  return grown;
}
function other(side) { return side === "nord" ? "ember" : "nord"; }
function capitalOf(side) {
  if (S && S.tiles) {
    for (var id in S.tiles) {
      var t = S.tiles[id];
      if (t.terrain === "capital" && t.capitalSide === side) return id;
    }
  }
  if (S && S.layout && S.layout.capitals && S.layout.capitals[side]) return S.layout.capitals[side];
  return side === "nord" ? "B5" : "E1";
}

function sideStats(side) {
  var tiles = 0, armies = 0;
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.owner === side) { tiles++; armies += t.armies; }
  }
  return { tiles: tiles, armies: armies };
}
function incomeFor(side) {
  var gold = 0, bank = hasTech(side, "banking") ? 1 : 0;
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.owner !== side) continue;
    gold += t.terrain === "capital" ? 5 : t.terrain === "town" ? 4 + bank : 2;
  }
  return gold;
}
