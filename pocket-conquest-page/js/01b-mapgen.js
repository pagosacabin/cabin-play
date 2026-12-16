"use strict";
/* ============ Map generation ============ */
// 0440 progress 4: lifted verbatim out of js/01-board.js. Every line below is
// byte-identical to the text that sat in 01-board.js at 679f95d; no code was
// edited in the move (see mailbox/files/0440/progress-4/proof-js-split.txt).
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
