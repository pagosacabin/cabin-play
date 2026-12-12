#!/usr/bin/env python3
"""0404 generation audit: 200 fresh maps per board size (7x7, 8x8, 6x5).

Run against the built page:  python3 tests/audit_0404_generation.py out.json
Passes when every size reports isolated=0, walled=0, badTerrain=0 and density in 12-18%.

Measured independently
of the generator's own isolation check (local shape-bounded flood fill)."""
import json, sys
from playwright.sync_api import sync_playwright

JS = r"""
(sizes) => {
  function parseId(id) { var m = /^([A-Z]+)(\d+)$/.exec(id); return { col: m[1].charCodeAt(0) - 65, row: parseInt(m[2], 10) }; }
  function nb(id, sh) {
    var p = parseId(id), out = [], dc = [[1,0],[-1,0],[0,1],[0,-1]];
    for (var i = 0; i < dc.length; i++) {
      var c = p.col + dc[i][0], r = p.row + dc[i][1];
      if (c >= 0 && c < sh.cols && r >= 1 && r <= sh.rows) out.push(String.fromCharCode(65 + c) + r);
    }
    return out;
  }
  function reaches(start, target, blocked, sh) {
    var seen = {}, q = [start]; seen[start] = 1;
    while (q.length) {
      var cur = q.shift();
      if (cur === target) return true;
      var ns = nb(cur, sh);
      for (var i = 0; i < ns.length; i++) if (!seen[ns[i]] && !blocked[ns[i]]) { seen[ns[i]] = 1; q.push(ns[i]); }
    }
    return false;
  }
  var out = [];
  sizes.forEach(function (sz) {
    var shape = BOARD_SIZES[sz];
    var per = { maps: 0, throws: 0, isolated: 0, walled: 0, badTerrain: 0,
                forestTiles: [], density: [], clusters: [], minCapFree: [] };
    for (var i = 0; i < 200; i++) {
      var st;
      try { st = newState(randomLayout(shape)); } catch (e) { per.throws++; continue; }
      if (!st || !st.tiles) { per.throws++; continue; }
      var sh = st.layout.shape;
      if (sh.cols !== shape.cols) continue;
      per.maps++;
      var forest = {}, caps = [], count = 0;
      for (var id in st.tiles) {
        var t = st.tiles[id];
        if (t.terrain === 'forest') { forest[id] = 1; count++; }
        if (t.terrain === 'capital') caps.push(id);
      }
      per.forestTiles.push(count);
      per.density.push(Math.round(1000 * count / (sh.cols * sh.rows)) / 10);
      for (var f in forest) if (!st.tiles[f] || st.tiles[f].terrain !== 'forest') per.badTerrain++;
      var centre = String.fromCharCode(65 + Math.floor(sh.cols / 2)) + (Math.floor(sh.rows / 2) + 1);
      caps.forEach(function (cap) {
        if (!reaches(cap, centre, forest, sh)) per.isolated++;
        var free = nb(cap, sh).filter(function (n) { return !forest[n]; });
        per.minCapFree.push(free.length);
        if (free.length === 0) per.walled++;
      });
      var seen = {};
      for (var fid in forest) {
        if (seen[fid]) continue;
        var q2 = [fid], n2 = 0; seen[fid] = 1;
        while (q2.length) {
          var cur2 = q2.shift(); n2++;
          var n2s = nb(cur2, sh);
          for (var z = 0; z < n2s.length; z++) if (forest[n2s[z]] && !seen[n2s[z]]) { seen[n2s[z]] = 1; q2.push(n2s[z]); }
        }
        per.clusters.push(n2);
      }
    }
    function stat(a) {
      if (!a.length) return null;
      var s = a.slice().sort(function (x, y) { return x - y; });
      var sum = s.reduce(function (x, y) { return x + y; }, 0);
      return { mean: Math.round(1000 * sum / s.length) / 1000, min: s[0], max: s[s.length - 1], p50: s[Math.floor(s.length / 2)] };
    }
    out.push({ size: sz, maps: per.maps, throws: per.throws, isolated: per.isolated,
               capitalsWithNoFreeNeighbour: per.walled, badTerrain: per.badTerrain,
               forestTiles: stat(per.forestTiles), densityPct: stat(per.density),
               clusterSize: stat(per.clusters), clusterCount: per.clusters.length,
               minFreeNeighbours: stat(per.minCapFree) });
  });
  return out;
}
"""

with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page()
    pg.goto("file:///tmp/0404-fixed.html", wait_until="load", timeout=120000)
    pg.wait_for_function("() => typeof newState === 'function' && typeof BOARD_SIZES === 'object'", timeout=30000)
    res = pg.evaluate(JS, ["7x7", "8x8", "6x5"])
    json.dump(res, open(sys.argv[1] if len(sys.argv) > 1 else "/tmp/audit_0404.json", "w"), indent=1)
    for r in res:
        print(r["size"], "maps", r["maps"], "throws", r["throws"], "isolated", r["isolated"],
              "walled", r["capitalsWithNoFreeNeighbour"], "badTerrain", r["badTerrain"])
        print("   forest", r["forestTiles"], "density%", r["densityPct"])
        print("   clusters", r["clusterSize"], "count", r["clusterCount"], "capFreeNb", r["minFreeNeighbours"])
    br.close()
