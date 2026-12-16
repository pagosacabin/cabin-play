/* ============ 0440: the graphics layer (board rendering) ============
   Extracted verbatim from js/03-view.js so the drawing layer is one module a
   graphics overhaul (0440) can swap without touching the engine, panels or
   interaction code.

   What lives here: the board's art tables (terrain glyphs, piece/terrain/capital
   artwork, the crown mark, die faces), the per-tile DOM cache, and renderBoard()
   which turns board state into tile buttons.

   Interface to the model (all READ, never write):
     S, ui               game state and view selection
     isHumanTurn(), humanSide(), boardShape(), tileId(), label()
     isRevealed(side,id), isMapped(side,id)   fog / cartography visibility
     movable(tile), moveDestinationsHuman(tile,side)   legal-move highlights
     dramaEnabled(), capitalPressureTarget(side)       optional drama decoration
     SIDE_NAME, FACTION, COLS, $                        shared constants/helpers

   Nothing in this module mutates S or ui; it only writes #board DOM (and the
   column header row). Every other module reaches the board through
   renderBoard(), called from render() in js/03-view.js. */
/* 0299: illustrated tile marks. Still plain inline SVG (no images, no
   dependencies); each terrain reads at a glance at 24 px. */
var GLYPH = {
  hills: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="M2 20 L8.5 6.5 L13 14 L16.5 8.5 L22 20 Z" fill="currentColor" fill-opacity=".16"/><path d="M8.5 6.5 L9.8 10.4 M16.5 8.5 L15.6 11.6"/><path d="M2 20h20"/></svg>',
  town: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M3 20v-6.5l3.4-3 3.4 3V20" fill="currentColor" fill-opacity=".14"/><path d="M10.4 20v-8l4-3.4 4 3.4V20" fill="currentColor" fill-opacity=".2"/><path d="M17.8 20v-5.4l2-1.7 2 1.7V20" fill="currentColor" fill-opacity=".12"/><path d="M2 20h20"/><path d="M12 16.2h1.6v3.8H12z" fill="currentColor"/></svg>',
  capital: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M5 20V9l3-2v13" fill="currentColor" fill-opacity=".2"/><path d="M16 20V9l3-2v13" fill="currentColor" fill-opacity=".2"/><path d="M9 20V6l3-3 3 3v14" fill="currentColor" fill-opacity=".26"/><path d="M2 20h20"/><path d="M11.2 11.5h1.6v2.4h-1.6z" fill="currentColor"/><path d="M12 3v-1.2"/></svg>',
  treasureGold: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M3.5 10.5h17V19a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1Z" fill="currentColor" fill-opacity=".18"/><path d="M4.5 10.5V8a1 1 0 0 1 1-1h13a1 1 0 0 1 1 1v2.5"/><path d="M10.2 12.6h3.6v3.2h-3.6z" fill="currentColor" fill-opacity=".55"/><path d="M6 4.5l1.6 2.4M18 4.5l-1.6 2.4"/></svg>',
  treasureArmies: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5v11"/><path d="M9 6.5h6l-3-3z" fill="currentColor"/><path d="M8.5 20.5v-2.2a3.5 3.5 0 0 1 7 0v2.2" fill="currentColor" fill-opacity=".2"/><path d="M4.5 20.5v-1.6a2.6 2.6 0 0 1 3.2-2.5M19.5 20.5v-1.6a2.6 2.6 0 0 0-3.2-2.5"/></svg>',
  relicAttack: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M5 19l9.5-9.5" /><path d="M12.5 4.5L19 11l-2.2 2.2L10.3 6.7Z" fill="currentColor" fill-opacity=".22"/><path d="M4 20l2.6-.6.6-2.6-2.6.6z" fill="currentColor"/><path d="M8.6 12.4l3 3"/></svg>',
  relicDefense: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M12 2.8l7.4 3v6.4c0 4.6-3.1 7.8-7.4 9.5-4.3-1.7-7.4-4.9-7.4-9.5V5.8Z" fill="currentColor" fill-opacity=".16"/><path d="M8.6 12.1l2.4 2.4 4.4-4.6"/></svg>',
  /* 0299: the barbarian mark used to be drawn in the badge (BARB_ICON), which is why
     it is not in the tile glyph slot. 0374 Part E removed that mark: the chip is now
     "b" + count text only, so there is no barb svg to size. */
};

/* 0374 Part C: the board pieces. Stephen's two painted knight miniatures, shipped
   as the figure-only 512 px crops (unit-nord.webp / unit-ember.webp) and embedded
   as data URIs like every other asset, so the single file stays self-contained.
   Full-miniature variants stay staged in the repo for a one-line swap after the
   playtest; they are not shipped. One piece per stack, whatever its size -- the
   badge carries the count. */
var PIECE = {
  nord: "art/unit-nord.7ae57a25cb.webp",
  ember: "art/unit-ember.84a43a7e29.webp",
  /* 0374 Part D: the treasure chest, Stephen's approved art (512 px, open chest with
     gold and gems). Terrain-level dressing: it replaces the flat chest glyph on a
     REVEALED treasure tile and stands behind any stack's knight. */
  /* 0393: the barbarian stack piece -- Stephen-approved art (Juno-generated), the
     same 512 px figure-height and embedded-webp pattern as the knights. The
     source plate is keyed off and the edge feathered to alpha; see the branch
     notes for the extraction numbers. */
  barb: "art/unit-barbarian.243ce31278.webp",
  chest: "art/treasure-chest.882452c36f.webp"
};

/* ============ 0379: terrain icons ============
   Stephen approved the three 3/4-view miniatures (Dec 9, 2026); they ride the same
   embedded-webp pattern as PIECE. terrain-icon is drawn only on a tile the human
   can SEE or has CARTOGRAPHY-mapped -- exactly when the flat glyph was drawn -- and
   yields to a stack piece or barbarian chip, as the glyph did. */
var TERRAIN_ICON = {
  hills: "art/hills-icon.ad72a903d2.webp",
  forest: "art/forest-icon.dc52fdb16a.webp",
  town: "art/town-icon.1ad56a00bf.webp",
  capital: "art/capital-icon.7a08d76ed5.webp"
};
/* 0403 — capitals get their own miniature instead of the 24 px terrain glyph.
   Two 3/4 ISO keeps (Juno-generated, Stephen-approved), cropped and re-encoded to
   portrait crops (369x768 / 383x768) for the build. They are drawn as a board piece, so the diamond
   presentation billboards them upright exactly as it does the knights; the small
   terrain icon would be a second, redundant capital mark on top of the painting. */
var CAPITAL_ART = {
  nord: "art/capital-frosthold.0867d6f399.webp",
  ember: "art/capital-emberhold.b6b318fef5.webp"
};
/* The identity marker: a crown in the court's colour, drawn as a layer ABOVE the
   stacks and their badges (z-index 8 against the badges' 3), so a pile of knights
   can never impersonate the capital. The dark stroke is inside the path
   (paint-order) so the glyph holds its edge on both the warm and the cool art. */
var CROWN_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
  '<path d="M2.6 18.4h18.8l1.1-9.1-4.7 3.1-2.7-6.2-2.4 4.9L12 5.4l-.7 5.7-2.4-4.9-2.7 6.2L1.5 9.3z" ' +
  'fill="currentColor" stroke="#160f08" stroke-width="2.4" stroke-linejoin="round" paint-order="stroke"/>' +
  '<path d="M4 20.2h16" fill="none" stroke="#160f08" stroke-width="3.4" stroke-linecap="round"/>' +
  '<path d="M4 20.2h16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
/* A die face as inline SVG: nine pip slots, the rolled face's pips filled.
   0299: the assault log draws the actual roll instead of printing a number. */
var PIP_SLOTS = {
  1: [[1, 1]],
  2: [[0, 0], [2, 2]],
  3: [[0, 0], [1, 1], [2, 2]],
  4: [[0, 0], [2, 0], [0, 2], [2, 2]],
  5: [[0, 0], [2, 0], [1, 1], [0, 2], [2, 2]],
  6: [[0, 0], [2, 0], [0, 1], [2, 1], [0, 2], [2, 2]]
};
function dieFace(n) {
  var face = PIP_SLOTS[n] || PIP_SLOTS[1];
  var pips = face.map(function (p) {
    return '<circle cx="' + (4 + p[0] * 8) + '" cy="' + (4 + p[1] * 8) + '" r="2.1" fill="#3a2d1c"/>';
  }).join("");
  return '<span class="die" data-face="' + n + '" aria-label="die roll ' + n +
    '" role="img"><svg viewBox="0 0 24 24">' + pips + '</svg></span>';
}
function resetBoardCache() {
  var b = $("board");
  if (b) b.innerHTML = "";
  RCACHE.tiles = {};
  RCACHE.order = [];
  RCACHE.shapeKey = "";
  // 0372 Part A: the measured marker anchors belong to the old layout.
  readyDirty();
}
function onTileClick() { onTileTap(this.getAttribute("data-tile")); }
/* 0372 Part C: a tile that just stopped being fog gets its fog veil in the SAME
   innerHTML write that reveals it, so the first painted frame already carries the
   veil over the new ground; the veil then fades out. No frame exists in which the
   tile is naked while its neighbours are finished. */
function fadeVeil(node) {
  var veil = node.querySelector(".fogveil");
  if (!veil) return;
  requestAnimationFrame(function () {
    requestAnimationFrame(function () { veil.classList.add("gone"); });
  });
  setTimeout(function () { if (veil.parentNode) veil.parentNode.removeChild(veil); }, 700);
}

// 0374 Part A: on the diamond the chip must fit a 23 x 13 px inscribed box, so a
// three- or four-character count steps the type down instead of widening the chip
// past its own tile. Flat boards never need it (their tiles are much wider).
function chipCls(txt) {
  var n = String(txt).length;
  return n <= 2 ? "" : (n === 3 ? " n3" : (n === 4 ? " n4" : " n5"));
}
// 0374 Part A: the diamond chip holds four characters comfortably, so a count past
// that reads "999" (the true number stays in the title and the tap panel). This is
// what keeps the label inside the tile without clipping any of it.
function chipTxt(n) {
  n = n | 0;
  return n >= 1000 ? "999" : String(n);
}
function renderBoard() {
  var human = isHumanTurn();
  var reach = {};
  if (ui.sel && human) {
    var st = S.tiles[ui.sel];
    if (st && st.owner === S.turn && movable(st) > 0) {
      // 0401 review MAJOR 2 + Stephen's rule (2026-12-14): the highlight is the
      // reach AS THIS SIDE SEES IT (never the true state, or a hidden defender reads
      // off the absence of a highlight) and a two-tile Logistics destination is only
      // offered when every tile on its path is revealed (moveDestinationsHuman) --
      // otherwise a revealed destination behind a fogged intermediate glows and the
      // tap's doMove refuses it.
      var rch = moveDestinationsHuman(ui.sel, S.turn);
      for (var rid in rch) reach[rid] = 1;
    }
  }
  var shape = boardShape();
  var capPressure = dramaEnabled() && human ? capitalPressureTarget(humanSide()) : null;
  var boardEl = $("board");
  if (boardEl) boardEl.style.setProperty("--cols", shape.cols);
  var headEl = $("colheads");
  if (headEl) {
    headEl.style.setProperty("--cols", shape.cols);
    if (headEl.getAttribute("data-cols") !== String(shape.cols)) {
      var hh = "";
      for (var hc = 0; hc < shape.cols; hc++) hh += "<span>" + COLS[hc] + "</span>";
      headEl.innerHTML = hh;
      headEl.setAttribute("data-cols", String(shape.cols));
    }
  }
  var shapeKey = shape.cols + "x" + shape.rows;
  if (RCACHE.shapeKey !== shapeKey) resetBoardCache();
  RCACHE.shapeKey = shapeKey;
  var order = [];
  for (var r = 1; r <= shape.rows; r++) {
    for (var c = 0; c < shape.cols; c++) {
      var id = tileId(c, r), t = S.tiles[id];
      // Fog: a tile this side has not revealed shows only its coordinate. Its
      // contents (town, camp, treasure, enemy stack) are never drawn, so the
      // page cannot leak what the state says is hidden. 0335: a Cartography-
      // mapped tile is drawn for its FIXED features only -- terrain, name and
      // treasure presence -- never an army, militia or barbarian count.
      var seen = isRevealed(humanSide(), id);
      var mapped = !seen && isMapped(humanSide(), id);
      var fog = !seen && !mapped;
      var cls, inner, aria;
      if (fog) {
        cls = "tile fog";
        inner = '<span class="coord">' + id + '</span>';
        aria = id + " \u2014 unrevealed";
      } else {
        cls = "tile";
        if (mapped) cls += " mapped";
        // 0299: name plains explicitly so its illustrated texture has a hook.
        if (t.terrain === "plains") cls += " plains";
        if (t.terrain === "hills") cls += " hills";
        if (t.terrain === "forest") cls += " forest";
        if (t.terrain === "town") cls += " town";
        if (t.terrain === "capital") cls += t.capitalSide === "nord" ? " cap-nord" : " cap-ember";
        if (t.owner) cls += " owned-" + t.owner;
        if (t.treasure) cls += " treasure";
        // 0310: a barbarian camp tile carries the camp painting.
        if (t.camp) cls += " camp";
        // 0367 Part C8: a soft glow on the enemy capital when this side has a stack
        // adjacent with a legal assault. dramaEnabled() gates the class itself, so a
        // drama-off board carries nothing; capitalPressureTarget() reuses the move gate.
        if (capPressure === id) cls += " cap-pressure";
        if (ui.sel === id) cls += " selected";
        if (reach[id]) cls += " reachable";
        // 0374 Part D: on a REVEALED treasure tile the chest piece replaces the flat
        // chest glyph; a Cartography-mapped (not scouted) tile keeps the glyph, because
        // Part D may not add an information surface -- a mapped tile shows treasure
        // presence only, exactly as it did at 283d03d4. Collecting the treasure clears
        // t.treasure, so the chest leaves with the glyph.
        // 0403: a capital's face is its own miniature -- a painted 3/4 ISO keep that
        // no stack can be mistaken for. It is a piece, so the diamond billboards it,
        // and it is drawn before the stack's piece so knights stand in front of it.
        var capFace = (t.terrain === "capital" && CAPITAL_ART[t.capitalSide])
          ? '<img class="cap-face" src="' + CAPITAL_ART[t.capitalSide] +
            '" alt="" aria-hidden="true" draggable="false">' : "";
        var glyph = t.treasure
          ? (seen ? '<img class="unit-piece chest-piece" src="' + PIECE.chest + '" alt="" aria-hidden="true" draggable="false">'
                  : '<span class="glyph treasure-glyph">' + treasureGlyph(t) + "</span>")
          : t.terrain === "plains" ? ""
          : t.terrain === "capital" ? capFace
          : TERRAIN_ICON[t.terrain]
            ? '<img class="terrain-icon" src="' + TERRAIN_ICON[t.terrain] + '" alt="" aria-hidden="true" draggable="false">'
            : '<span class="glyph">' + GLYPH[t.terrain] + "</span>";
        // A capital flies its court's sigil, drawn as inline SVG like the rest.
        var sigil = t.capitalSide
          ? '<span class="sigil" data-emblem="' + FACTION[t.capitalSide].emblem + '" aria-hidden="true"></span>' : "";
        // 0403: and a crown in the court's colour, in a layer above the stacks and
        // their badges, so a pile of knights can never read as the capital. The sigil
        // stays (it names the seat); the crown is the mark that must survive a pile-up.
        var capMark = t.capitalSide
          ? '<span class="cap-mark" aria-hidden="true">' + CROWN_SVG + '</span>' : "";
        // The captured capital flares for as long as its fall is being announced.
        if (S.winner && t.capitalSide && t.owner === S.winner &&
            ui.fallKey === (S.winner + "|" + S.ply) &&
            $("fallOverlay") && !$("fallOverlay").classList.contains("hidden")) cls += " fallflare";
        // A town always shows its militia: it is the town's own garrison and the
        // number the growth rule moves. The army badge is only drawn when it says
        // something different (a stack held at the town).
        var militia = (seen && t.terrain === "town" && t.militia > 0)
          ? '<span class="militia' + chipCls(t.militia) + '" title="town militia: it defends before the stack">\u2694' + t.militia + "</span>" : "";
        // 0372 Part D: the stack chit carries a rank of figures AND its count, so a
        // stack reads as units rather than a bare numbered circle. Same markup for
        // both courts and for barbarians; only the court colour differs.
        // 0374 Part C: row depth -- 0 on the back/top row, rows-1 on the front/bottom.
        // Flat boards stack tiles by it (z-index). On the diamond the preserve-3d
        // context paints the board in this same row-major DOM order, so the front
        // row's tile and piece already cover the row behind them.
        var rowIdx = r - 1;
        var aTxt = chipTxt(t.armies);
        var hasArmies = seen && t.armies > 0 && !(t.terrain === "town" && t.militia === t.armies);
        // 0374 Part C: one piece per stack, whatever its size -- the badge carries
        // the count. The img is decorative (alt="") and never takes a pointer
        // event: geometric hit-testing (0373) stays authoritative.
        // 0393: barbarians now have their own piece (Stephen-approved art). It is
        // gated by the SAME `seen` the chip is, so a stack on an unrevealed tile
        // draws nothing, and .tile.fog/.mapped hide it again in CSS.
        var piece = (hasArmies && PIECE[t.owner])
          ? '<img class="unit-piece p-' + t.owner + '" src="' + PIECE[t.owner] +
            '" alt="" aria-hidden="true" draggable="false">' : "";
        // 0393: the barbarian stack's own piece. Drawn before its chip, so the
        // count badge sits on the figure exactly as a stack's does.
        var barbPiece = (seen && t.barbarians > 0)
          ? '<img class="unit-piece p-barb' + (t.camp ? " camp-piece" : "") + '" src="' +
            PIECE.barb + '" alt="" aria-hidden="true" draggable="false">' : "";
        // 0374 Part E: number only -- the piece is the unit figure now, so the troops
        // pictogram is gone from the faction chip (and the triangle from the barb chip).
        var armies = hasArmies
          ? '<span class="armies ' + t.owner + (militia ? " stacked" : "") + '">' +
            '<span class="ucount' + chipCls(aTxt) + '"' +
              (aTxt === String(t.armies) ? "" : ' title="' + t.armies + ' armies"') + '>' + aTxt + "</span></span>" : "";
        // 0374 Part A: the diamond projects a cell to roughly a 23 x 13 px upright box,
        // which holds exactly one chip. A garrisoned town therefore prints militia and
        // stack in that one chip ("3+2" = stack 3, militia 2 -- the militia defends
        // first) rather than two chips, the second of which would paint on a neighbour.
        // Flat boards keep the two separate chips.
        if (dramaEnabled() && militia && armies) {
          var joined = aTxt + "+" + t.militia;
          armies = armies.replace('<span class="ucount' + chipCls(aTxt) + '"', '<span class="ucount' + chipCls(joined) + '"');
          armies = armies.replace(">" + aTxt + "</span>", ' title="stack ' + t.armies + " + militia " + t.militia + '">' + joined + "</span>");
          militia = "";
        }
        var barb = (seen && t.barbarians > 0)
          ? '<span class="barb' + (t.camp ? " camp" : "") + '" title="barbarians: they attack after your turn">' +
            '<span class="blwrap' + chipCls("b" + chipTxt(t.barbarians)) + '">b' + chipTxt(t.barbarians) + (t.camp ? '<span class="bl"> camp</span>' : "") + "</span></span>" : "";
        // 0374 Part C: the aria-label stays the accessible source of truth -- tile,
        // owner and count -- because the piece art and the badge are decorative.
        aria = label(id) +
          (seen && t.owner && t.armies > 0 ? " \u2014 " + SIDE_NAME[t.owner] + ", " + t.armies + (t.armies === 1 ? " army" : " armies") : "") +
          (t.treasure ? " \u2014 " + treasureDesc(t) : "") + (seen && t.barbarians > 0 ? " \u2014 " + t.barbarians + " barbarians" : "") + (seen ? "" : " \u2014 mapped, unscouted");
        inner = '<span class="coord">' + id + "</span>" + glyph + sigil + capMark +
          '<span class="tname">' + (t.name || treasureLabel(t)) + "</span>" + piece + barbPiece + armies + militia + barb;
      }
      // Part A: the ready marker is NOT part of the tile any more; it lives in the
      // ready layer above the effects. Nothing here can cover it.
      var node = RCACHE.tiles[id];
      if (!node) {
        node = document.createElement("button");
        node.type = "button";
        node.setAttribute("data-tile", id);
        node.addEventListener("click", onTileClick);
        RCACHE.tiles[id] = node;
        boardEl.appendChild(node);
        node.__sig = null;
      }
      // Split the two writes: a selection or highlight only changes the class, and
      // re-writing innerHTML for it would reparse (and repaint) an unchanged
      // subtree. The class write is a single attribute mutation.
      if (node.__row !== rowIdx) { node.style.setProperty("--row", String(rowIdx)); node.__row = rowIdx; }
      if (node.__cls !== cls) { node.className = cls; node.__cls = cls; }
      if (node.__inner !== inner) {
        var wasFog = node.__fog === true;
        node.innerHTML = inner + ((!fog && wasFog) ? '<span class="fogveil" aria-hidden="true"></span>' : "");
        if (sigil) fillEmblems(node);
        if (!fog && wasFog) fadeVeil(node);
        node.__inner = inner;
        node.__fog = fog;
      }
      if (node.__aria !== aria) { node.setAttribute("aria-label", aria); node.__aria = aria; }
      order.push(id);
    }
  }
  // drop buttons left over from a larger board (shape changes are the only path
  // that can leave any, but a stale node would sit invisibly in the grid).
  Object.keys(RCACHE.tiles).forEach(function (tid) {
    if (order.indexOf(tid) < 0) {
      var n = RCACHE.tiles[tid];
      if (n && n.parentNode) n.parentNode.removeChild(n);
      delete RCACHE.tiles[tid];
    }
  });
  RCACHE.order = order;
}
