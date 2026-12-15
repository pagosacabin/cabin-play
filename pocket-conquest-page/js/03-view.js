
"use strict";
/* ============ 0369 Part A: board-only zoom and pan ============
   The board is the only thing that scales. #boardZoom wraps the board and nothing
   else, so the header, the legend, the controls and the rest of the screen stay
   put. The wrapper composes with the 0368 diamond transform instead of replacing
   it, so the same handlers zoom the diamond and the flat board, and zoom works
   with drama off (it is usability, not show).

   Rules:
     - 1x to 2.5x. The transform is translate3d(...) scale(z) with origin 0 0, so a
       pan is a plain screen-space translation and a zoom can be anchored on a point.
     - Pan is clamped to the wrapper's own box, so the board cannot be dragged off
       the screen: x is kept in [W(1-z), 0], y in [H(1-z), 0].
     - A tap is a tap: panning only starts past TAP_SLOP, and once a gesture has
       moved, the click that follows is swallowed in the capture phase so the tile
       under the finger is not selected by accident.
     - Zoom resets on a new game.
   State lives in ZOOM (a plain global) so the proof harness can read and drive it. */
var ZOOM = {
  z: 1, x: 0, y: 0, min: 1, max: 2.5, step: 0.5,
  pointers: {}, mode: null, d0: 0, z0: 1, mx0: 0, my0: 0, px: 0, py: 0,
  moved: false, suppress: false, tapHandledAt: 0
};
var TAP_SLOP = 6; // px a finger may travel before it is a drag, not a tap
/* 0383: the selection auto-pan. A separate, additive screen-space offset so the
   gesture clamp (and its proof) keeps its exact existing semantics; AUTO-PAN only
   ever moves the plate within the free band, and `dy` is what the shell writes. */
var AUTOPAN = { dy: 0 };

function zoomWrap() { return $("boardZoom"); }
function zoomApply() {
  var w = zoomWrap();
  if (!w) return;
  /* 0383: the selection auto-pan is additive; translate3d then scale, so a dy in
     screen pixels is a plain pan at every zoom level. */
  var ty = ZOOM.y + AUTOPAN.dy;
  w.style.transform = (ZOOM.z === 1 && ZOOM.x === 0 && ty === 0)
    ? "" : "translate3d(" + ZOOM.x + "px," + ty + "px,0) scale(" + ZOOM.z + ")";
  // At 1x the page may still be scrolled by a one-finger vertical drag that starts
  // on the board; zoomed in, the board owns the gesture completely.
  w.style.touchAction = ZOOM.z > 1.001 ? "none" : "pan-y";
  // 0372 Part B: the zoomed flag belongs to the frame (the clip box's parent);
  // the wrapper's direct parent is now the untransformed viewport.
  var f = w.closest ? w.closest(".board-frame") : w.parentNode;
  if (f && f.classList) f.classList.toggle("zoomed", ZOOM.z > 1.001);
  var lbl = $("zoomResetBtn");
  if (lbl) lbl.textContent = (Math.round(ZOOM.z * 100) / 100) + "\u00d7";
  var out = $("zoomOutBtn");
  if (out) out.disabled = ZOOM.z <= ZOOM.min + 1e-6;
  var inn = $("zoomInBtn");
  if (inn) inn.disabled = ZOOM.z >= ZOOM.max - 1e-6;
  w.setAttribute("data-zoom", String(Math.round(ZOOM.z * 100) / 100));
  // 0372 Part A: the markers are screen-space (the layer is outside the scale), so
  // a zoom or pan moves every anchor. Re-measure now, on the gesture path, where a
  // layout read is already the cost of the transform itself.
  readyDirty();
  renderReady(true);
}
function zoomClampPan() {
  var w = zoomWrap();
  if (!w) return;
  var W = w.offsetWidth, H = w.offsetHeight;
  var minX = W - W * ZOOM.z, minY = H - H * ZOOM.z;
  ZOOM.x = Math.min(0, Math.max(minX, ZOOM.x));
  if (!isFinite(ZOOM.x)) ZOOM.x = 0;
  /* 0386: the pan window is held on the EFFECTIVE offset (ZOOM.y + the 0383
     auto-pan dy), not on ZOOM.y alone. Clamping ZOOM.y while AUTO-PAN adds dy
     outside the clamp slides the whole window by dy: one direction's range
     collapses to nothing (the finger moves and the board does not) while the
     other lets the plate leave the frame, leaving an empty band under it. Both
     are unreachable now: ty is clamped to the same visible bounds 0369 proved
     ([H(1-z), 0] on the plate's own box) and ZOOM.y is back-solved from it, so
     the full range is available in both directions at every dy. At and below 1x
     there is no gesture pan at all: ZOOM.y is left alone so a folded auto-pan
     offset (see syncSel) still renders, and one zoom-in clamps it back into the
     window like any other pan. */
  if (ZOOM.z > 1.001) {
    var ty = ZOOM.y + AUTOPAN.dy;
    if (!isFinite(ty)) ty = 0;
    ty = Math.min(0, Math.max(minY, ty));
    ZOOM.y = ty - AUTOPAN.dy;
  }
  if (!isFinite(ZOOM.y)) ZOOM.y = 0;
}
// Zoom to z, keeping the content point under (cx, cy) fixed. cx/cy are SCREEN
// offsets from the element's own transformed top-left, i.e. already z*p: the
// transform is translate(x) then scale(z), so the element's rect.left moves with x
// and (clientX - rect.left) is the scaled distance, not the raw one. Dividing by z
// (never by z and then subtracting x again) is what keeps the point under the
// cursor actually still. No point given -> zoom about the frame's centre.
function zoomTo(z, cx, cy) {
  var w = zoomWrap();
  if (!w) return ZOOM.z;
  var nz = Math.min(ZOOM.max, Math.max(ZOOM.min, z));
  if (cx == null) { cx = w.offsetWidth / 2; cy = w.offsetHeight / 2; }
  // 0369 (Nova review finding 2): keep the content point under (cx, cy) fixed *through
  // the pan already applied*. cx/cy are offsets from the transformed rect's own left/top,
  // so they are already z*p -- but the old translation `cx - p*nz` assumed x was 0 and
  // dropped the existing pan, which slid a panned board sideways on every wheel zoom.
  // translate is additive, so the new offset is the old one plus the anchor's move.
  var px = cx / ZOOM.z, py = cy / ZOOM.z;
  ZOOM.z = nz;
  ZOOM.x = ZOOM.x + cx - px * nz;
  ZOOM.y = ZOOM.y + cy - py * nz;
  if (nz <= 1.0001) { ZOOM.z = 1; ZOOM.x = 0; ZOOM.y = 0; }
  zoomClampPan();
  zoomApply();
  return ZOOM.z;
}
function zoomReset() {
  ZOOM.z = 1; ZOOM.x = 0; ZOOM.y = 0; AUTOPAN.dy = 0;
  ZOOM.mode = null; ZOOM.pointers = {}; ZOOM.moved = false; ZOOM.suppress = false;
  zoomApply();
}
function zoomStep(dir) {
  // Whole steps from 1x: 1, 1.5, 2, 2.5 -- predictable on a phone, and every stop
  // is one the reset label can name exactly.
  var next = dir > 0 ? Math.floor(ZOOM.z / ZOOM.step + 1.0001) * ZOOM.step
                     : Math.ceil(ZOOM.z / ZOOM.step - 1.0001) * ZOOM.step;
  zoomTo(next);
}
function zoomPointerCount() { return Object.keys(ZOOM.pointers).length; }
function zoomPair() {
  var ids = Object.keys(ZOOM.pointers);
  return ids.length >= 2 ? [ZOOM.pointers[ids[0]], ZOOM.pointers[ids[1]]] : null;
}
function zoomScreenPoint(e) {
  var w = zoomWrap(), r = w.getBoundingClientRect();
  return { x: e.clientX - r.left, y: e.clientY - r.top };
}
function zoomOnDown(e) {
  var w = zoomWrap();
  if (!w || e.target.closest(".zoomctl")) return;
  // A new gesture is a new gesture: clear the click-suppression flag a previous pan
  // left behind, so a quick tap right after a pan still selects.
  if (!zoomPointerCount()) ZOOM.suppress = false;
  // A NEW primary pointer is a new gesture: any record still in the map belongs to
  // a gesture that ended without us seeing its pointerup (a drag that left the
  // element, a cancelled touch). Left in place it would turn the next one-finger
  // tap into a phantom two-finger pinch, and the tap would silently do nothing.
  if (e.isPrimary) { ZOOM.pointers = {}; ZOOM.mode = null; }
  var now = Date.now();
  Object.keys(ZOOM.pointers).forEach(function (id) {
    if (now - (ZOOM.pointers[id].t || 0) > 1500) delete ZOOM.pointers[id];
  });
  ZOOM.pointers[e.pointerId] = { x: e.clientX, y: e.clientY, t: now };
  var pair = zoomPair();
  if (pair) {
    ZOOM.mode = "pinch";
    ZOOM.d0 = Math.hypot(pair[0].x - pair[1].x, pair[0].y - pair[1].y) || 1;
    ZOOM.z0 = ZOOM.z;
    ZOOM.mx0 = (pair[0].x + pair[1].x) / 2;
    ZOOM.my0 = (pair[0].y + pair[1].y) / 2;
    ZOOM.moved = true; // two fingers is never a tap
    if (w.setPointerCapture) { try { w.setPointerCapture(e.pointerId); } catch (err) {} }
  } else {
    ZOOM.mode = "drag";
    ZOOM.px = e.clientX; ZOOM.py = e.clientY;
    // the tap is the point the finger went DOWN on, not the one it lifted on: a
    // finger that slid with the page must not select whatever it stopped over.
    ZOOM.downX = e.clientX; ZOOM.downY = e.clientY;
    ZOOM.moved = false;
  }
}
function zoomOnMove(e) {
  if (!ZOOM.pointers[e.pointerId]) return;
  ZOOM.pointers[e.pointerId] = { x: e.clientX, y: e.clientY, t: Date.now() };
  var w = zoomWrap();
  if (ZOOM.mode === "pinch") {
    var pair = zoomPair();
    if (!pair) return;
    var d = Math.hypot(pair[0].x - pair[1].x, pair[0].y - pair[1].y) || 1;
    var mx = (pair[0].x + pair[1].x) / 2, my = (pair[0].y + pair[1].y) / 2;
    var r = w.getBoundingClientRect();
    zoomTo(ZOOM.z0 * (d / ZOOM.d0), mx - r.left, my - r.top);
    // a two-finger drag pans as well, so a pinch does not have to be centred
    ZOOM.x += mx - ZOOM.mx0; ZOOM.y += my - ZOOM.my0;
    ZOOM.mx0 = mx; ZOOM.my0 = my;
    zoomClampPan(); zoomApply();
    if (e.cancelable) e.preventDefault();
    return;
  }
  if (ZOOM.mode !== "drag") return;
  var dx = e.clientX - ZOOM.px, dy = e.clientY - ZOOM.py;
  // 0369 (Nova review finding 1): the movement test runs at EVERY zoom level. At 1x
  // there is nothing to pan, but a finger that slid is still a slide -- returning
  // before setting `moved` let a page scroll over the board end as a tap on whatever
  // the finger happened to lift over, selecting or moving a stack by accident.
  if (!ZOOM.moved) {
    if (Math.hypot(e.clientX - ZOOM.downX, e.clientY - ZOOM.downY) < TAP_SLOP) return;
    ZOOM.moved = true;
  }
  if (ZOOM.z <= 1.001) return;
  ZOOM.x += dx; ZOOM.y += dy;
  ZOOM.px = e.clientX; ZOOM.py = e.clientY;
  zoomClampPan(); zoomApply();
  if (e.cancelable) e.preventDefault();
}
// A tap is dispatched by us, not by the browser. Chromium stops synthesising a
// click for the first tap after a long drag sequence (seen repeatably through CDP
// touch events), so a pan followed by a tap silently selected nothing. Handling
// the tap here makes selection independent of the platform's click synthesis; the
// click the browser may still send is swallowed by the capture handler below, so
// onTileTap runs exactly once and the tile is not toggled twice.
function zoomTapAt(x, y) {
  // 0373 Part A: geometric picking first. elementFromPoint stays as the fallback
  // for anything the projection cannot resolve (a tap in a gutter, a re-render
  // between the finger going down and up, a page where the board is not laid out
  // yet). See boardPickTile().
  var name = boardPickTile(x, y);
  if (name) {
    ZOOM.tapHandledAt = Date.now();
    onTileTap(name);
    return true;
  }
  var el = document.elementFromPoint(x, y);
  var tile = el && el.closest ? el.closest("#board [data-tile]") : null;
  if (!tile) return false;
  ZOOM.tapHandledAt = Date.now();
  onTileTap(tile.getAttribute("data-tile"));
  return true;
}

/* 0373 Part A — geometric tap hit-testing.
   The board is drawn under a real 3D chain: the zoom wrapper's translate/scale,
   then .board-3d's rotateX(55) rotateZ(45) scale(.66), then the frame's
   perspective. A plane under a perspective projection is a homography, so the tap
   point can be carried back into the board's own grid coordinates exactly instead
   of being resolved by paint order. The four corners of the tile lattice are
   projected by throwing four zero-size probes into #board and reading their
   client rects (the browser's own transform chain does the work, so a change to
   the angles, the scale or the perspective needs no matching edit here), the
   homography between lattice and screen is fitted from those four points, and its
   inverse maps the tap into (column, row). A point outside the lattice - a tap on
   the frame, the legend, or the visible gap between tiles - returns null and the
   caller falls back to elementFromPoint.
   Measured: tapping E7's centre at 1.5x selected D7 before this change (the
   reviewer's case) and selects E7 after it, at every zoom stop, panned or not, in
   both the diamond and the flat presentation. */
var BOARD_PICK = { key: "", inv: null, cols: 0, rows: 0, l0: 0, l1: 0 };
// One hidden, ZERO-SIZE probe is created on first use and then only moved. It must
// not be created and removed per tap: #board is observed by the incremental-render
// proof (0372 case C1), and a tap that adds and removes a node inside the board reads
// as a whole-board rewrite.
function boardPickProject(board, cx, cy) {
  var d = BOARD_PICK.probe;
  if (!d || d.parentNode !== board) {
    d = document.createElement("div");
    d.setAttribute("data-pick-probe", "1");
    d.style.cssText = "position:absolute;width:0;height:0;pointer-events:none;visibility:hidden";
    board.appendChild(d);
    BOARD_PICK.probe = d;
  }
  d.style.left = cx + "px";
  d.style.top = cy + "px";
  var r = d.getBoundingClientRect();
  return [r.left, r.top];
}
// Unit square -> quad (Heckbert), returned as the 8 projective coefficients.
function boardPickHomography(q) {
  var q0 = q[0], q1 = q[1], q2 = q[2], q3 = q[3];
  var dx1 = q1[0] - q2[0], dx2 = q3[0] - q2[0];
  var dx3 = q0[0] - q1[0] + q2[0] - q3[0];
  var dy1 = q1[1] - q2[1], dy2 = q3[1] - q2[1];
  var dy3 = q0[1] - q1[1] + q2[1] - q3[1];
  var g = 0, h = 0;
  if (Math.abs(dx3) > 1e-9 || Math.abs(dy3) > 1e-9) {
    var den = dx1 * dy2 - dx2 * dy1;
    if (!den) return null;
    g = (dx3 * dy2 - dx2 * dy3) / den;
    h = (dx1 * dy3 - dx3 * dy1) / den;
  }
  return [q1[0] - q0[0] + g * q1[0], q3[0] - q0[0] + h * q3[0], q0[0],
          q1[1] - q0[1] + g * q1[1], q3[1] - q0[1] + h * q3[1], q0[1], g, h];
}
// Inverse of the 3x3 form of an 8-coefficient homography, as 9 row-major entries.
function boardPickInvert(H) {
  var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5],
      g = H[6], h = H[7], i = 1;
  var A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  var D = -(b * i - c * h), E = a * i - c * g, F = -(a * h - b * g);
  var G = b * f - c * e, Hh = -(a * f - c * d), I = a * e - b * d;
  var det = a * A + b * B + c * C;
  if (!det) return null;
  return [A / det, D / det, G / det,
          B / det, E / det, Hh / det,
          C / det, F / det, I / det];
}
function boardPickFit(board) {
  var tiles = board.querySelectorAll("[data-tile]");
  var n = tiles.length;
  var cols = parseInt(getComputedStyle(board).getPropertyValue("--cols"), 10);
  if (!n || !cols || n % cols) return null;
  var r = board.getBoundingClientRect();
  var key = [ZOOM.z, ZOOM.x, ZOOM.y, r.left, r.top, r.width, r.height, cols, n,
             document.body.classList.contains("drama-on") ? 1 : 0].join(",");
  if (BOARD_PICK.key === key) return BOARD_PICK;
  var first = tiles[0], last = tiles[n - 1];
  function ol(t) { return [t.offsetLeft + t.offsetWidth / 2, t.offsetTop + t.offsetHeight / 2]; }
  var q = [boardPickProject(board, ol(first)[0], ol(first)[1]),
           boardPickProject(board, ol(tiles[cols - 1])[0], ol(tiles[cols - 1])[1]),
           boardPickProject(board, ol(last)[0], ol(last)[1]),
           boardPickProject(board, ol(tiles[n - cols])[0], ol(tiles[n - cols])[1])];
  var H = boardPickHomography(q);
  var inv = H ? boardPickInvert(H) : null;
  if (!inv) { BOARD_PICK = { key: key, inv: null, cols: 0 }; return BOARD_PICK; }
  BOARD_PICK = { key: key, inv: inv, cols: cols, rows: n / cols, l0: 0.5, l1: cols - 0.5,
                 r0: 0.5, r1: n / cols - 0.5 };
  return BOARD_PICK;
}
function boardPickTile(x, y) {
  var board = $("board");
  if (!board) return null;
  var p;
  try { p = boardPickFit(board); } catch (err) { return null; }
  if (!p || !p.inv) return null;
  var M = p.inv;
  var w = M[6] * x + M[7] * y + M[8];
  if (!w) return null;
  var U = (M[0] * x + M[1] * y + M[2]) / w;
  var V = (M[3] * x + M[4] * y + M[5]) / w;
  var col = Math.floor(p.l0 + U * (p.l1 - p.l0));
  var row = Math.floor(p.r0 + V * (p.r1 - p.r0));
  if (!(col >= 0 && col < p.cols && row >= 0 && row < p.rows)) return null;
  var tiles = board.querySelectorAll("[data-tile]");
  var t = tiles[row * p.cols + col];
  return t ? t.getAttribute("data-tile") : null;
}
function zoomOnUp(e) {
  if (!ZOOM.pointers[e.pointerId]) return;
  var up = ZOOM.pointers[e.pointerId];
  delete ZOOM.pointers[e.pointerId];
  if (ZOOM.mode === "pinch" && zoomPointerCount() >= 1) {
    // one finger left down: continue as a drag from where it is, not as a pinch
    var only = ZOOM.pointers[Object.keys(ZOOM.pointers)[0]];
    ZOOM.mode = only ? "drag" : null;
    if (only) { ZOOM.px = only.x; ZOOM.py = only.y; }
  }
  if (!zoomPointerCount()) {
    if (ZOOM.moved) {
      ZOOM.suppress = true;
      // if no click follows (a pinch produces none) do not leave the flag armed
      setTimeout(function () { ZOOM.suppress = false; }, 400);
    } else if (ZOOM.mode === "drag" && up) {
      zoomTapAt(ZOOM.downX, ZOOM.downY);
    }
    ZOOM.mode = null;
  }
}
// 0369 (Nova review finding 1): a cancelled pointer (the browser took the gesture to
// scroll the page, or the system stole it) is not a tap. Ending it as one selected a
// tile the player never pressed.
function zoomOnCancel(e) {
  if (!ZOOM.pointers[e.pointerId]) return;
  ZOOM.moved = true;
  zoomOnUp(e);
}
function zoomWire() {
  var w = zoomWrap();
  if (!w || w.getAttribute("data-zoom-wired")) return;
  w.setAttribute("data-zoom-wired", "1");
  w.addEventListener("pointerdown", zoomOnDown);
  w.addEventListener("pointermove", zoomOnMove, { passive: false });
  w.addEventListener("pointerup", zoomOnUp);
  w.addEventListener("pointercancel", zoomOnCancel);
  // Belt and braces: a pointerup delivered outside the wrapper still ends the
  // gesture, so no record can outlive the finger it described.
  window.addEventListener("pointerup", function (e) { if (ZOOM.pointers[e.pointerId]) zoomOnUp(e); });
  // 0369 (Nova re-review): a cancel delivered OUTSIDE the wrapper must take the same
  // road as one inside it -- routing it to zoomOnUp turned a stolen gesture into a tap.
  window.addEventListener("pointercancel", function (e) { if (ZOOM.pointers[e.pointerId]) zoomOnCancel(e); });
  // Swallow the click a drag would otherwise turn into, before the tile handlers
  // (attached on the buttons themselves) ever see it.
  w.addEventListener("click", function (e) {
    // a click from a gesture we handled as a tap, or from a pan, is a duplicate
    if (ZOOM.suppress || (ZOOM.tapHandledAt && Date.now() - ZOOM.tapHandledAt < 700)) {
      ZOOM.suppress = false;
      e.stopPropagation();
      e.preventDefault();
    }
  }, true);
  w.addEventListener("wheel", function (e) {
    e.preventDefault();
    var p = zoomScreenPoint(e);
    zoomTo(ZOOM.z * (e.deltaY < 0 ? 1.12 : 1 / 1.12), p.x, p.y);
  }, { passive: false });
  // Safari's own gesture events would page-zoom on top of ours.
  w.addEventListener("gesturestart", function (e) { e.preventDefault(); });
  zoomApply();
}
function renderBoardSizeControl() {
  var cur = preferredSize();
  Array.prototype.forEach.call(document.querySelectorAll(".sizebtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-size") === cur ? "true" : "false");
  });
  var blurb = $("boardSizeBlurb");
  if (blurb) {
    var live = !!(S && S.tiles && ui.started && !S.winner && boardTouched());
    blurb.textContent = "The next new game will be " + cur.replace("x", "\u00d7") + "." +
      (live ? " The game in play stays on its own board." : "");
  }
}
function chooseBoardSize(key) {
  if (!BOARD_SIZES[key]) return;
  setBoardSize(key);
  // An untouched board is a deal, not a game: re-deal it at the new size so the
  // choice is immediate. A game in progress is never replaced by a size change.
  if (S && S.tiles && !S.winner && !boardTouched()) { S = newState(); zoomReset(); }
  render();
}

/* ============ Rendering ============ */
var $ = function (id) { return document.getElementById(id); };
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
  forest: "art/forest-icon.01086979aa.webp",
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

/* Flavour lines (0299). Short, sassy, round-robin per event kind. They are
   colour only: no line states a rule, a number or a modifier, so nothing here
   can contradict rules.md or change how the game plays. {side} is the side the
   line is about. */
var FLAVOR = {
  turn: [
    "The drums pick up — {side} takes the field.",
    "A crow crosses the board and settles on {side}'s banner.",
    "{side} counts the day's takings and sharpens what needs sharpening.",
    "Dust on the road: {side} is on the move again."
  ],
  combatWin: [
    "The line breaks, and somewhere a cook drops a ladle.",
    "Shields up, shields down — the field belongs to {side}.",
    "A short, ugly scuffle. Then the banner goes up."
  ],
  combatHold: [
    "The defenders dig in and the assault falters.",
    "Not today: the wall holds, and the attackers bleed for it.",
    "A grim round. The attackers pull back to count their living."
  ],
  treasure: [
    "Buried coin, still cold from the ground.",
    "The chest creaks open. Somebody whistles.",
    "Old loot, new owner — the board notices."
  ],
  tech: [
    "The smiths have been busy in the night.",
    "New tricks for the same old war.",
    "Research pays off, one grudging innovation at a time."
  ],
  barbarianReveal: [
    "Smoke on the ridge: barbarians, and they have seen you.",
    "The camp stops being a rumour.",
    "War paint, bad tempers, and a very old grudge."
  ]
};
var flavorTurn = {};
function flavorLine(kind, side) {
  var list = (typeof FLAVOR !== "undefined" && FLAVOR[kind]) || null;
  if (!list || !list.length) return "";
  var i = flavorTurn[kind] || 0;
  flavorTurn[kind] = (i + 1) % list.length;
  var who = SIDE_NAME[side || (S ? S.turn : "nord")] || "";
  var text = list[i].replace(/\{side\}/g, who);
  logLine("flavor", text);
  return text;
}

/* 0372 Part E: every treasure draws the SAME chest, on a gilt ring with a
   "treasure" caption, so a revealed treasure is identifiable at a glance without
   clicking. The kind is carried by the chest's tint (gold / green / blue / violet),
   and the title/aria text still names it exactly. */
function treasureGlyph(t) {
  if (!t.treasure) return "";
  var kind = t.treasure.kind === "gold" ? "tg"
    : t.treasure.kind === "armies" ? "ta"
    : (t.treasure.bonus === "attack" ? "tka" : "tkd");
  return '<span class="chest ' + kind + '">' + GLYPH.treasureGold + "</span>";
}
function treasureLabel(t) {
  if (!t.treasure) return "";
  if (t.treasure.kind === "gold") return "Gold +10";
  if (t.treasure.kind === "armies") return "+3 armies";
  return t.treasure.bonus === "attack" ? "Relic Atk +2" : "Relic Def +2";
}
function treasureDesc(t) {
  if (!t.treasure) return "";
  if (t.treasure.kind === "gold") return "Treasure — gold cache: move a stack onto this tile to claim +10 gold.";
  if (t.treasure.kind === "armies") return "Treasure — reinforcements: move a stack onto this tile and 3 armies join it.";
  var held = t.owner ? " Held by " + SIDE_NAME[t.owner] + "." : " Unclaimed.";
  if (t.treasure.bonus === "attack") return "Treasure — attack relic (+2)." + held + " Stacks assaulting from this tile get +2 on their rolls while the holder owns it. Lose the tile, lose the bonus.";
  return "Treasure — defense relic (+2)." + held + " Defenders of this tile get +2 on their rolls while the holder owns it. Lose the tile, lose the bonus.";
}

/* ============ 0308: the capital-fall moment, and the local save ============
   The announcement is driven from render(), not from the assault code, so it
   fires on every path that can end a game — the player's own move, the
   computer's, a Juno reply and a friend's share code all end in render().
   The sound is WebAudio, synthesised in-page: no audio files, and nothing is
   created before a real user gesture (autoplay policy). */
var SAVE_KEY = "pc-save-v1";
var MUTE_KEY = "pc-muted";
// 0320 difficulty: vs Computer only. Persisted like the mute flag; read at the
// start of every bot turn, so a mid-game change lands on the bot's next move.
var DIFF_KEY = "pc-difficulty";
var DIFF_LEVELS = ["noob", "normal", "advanced"];
var DIFF_NAME = { noob: "Noob", normal: "Normal", advanced: "Advanced" };
var DIFF_BLURB = {
  noob: "Noob: builds at a random stronghold, demands a clear margin before attacking, and wanders half the time.",
  normal: "Normal: the commander as it has always played — closest stronghold, attacks when stronger, funnels for the enemy capital.",
  advanced: "Advanced: a phased commander that builds before it researches, seeks towns off the direct line, and defends them. It draws a strategy each game — Economist, Explorer, Conqueror, or Balanced — which the end-of-game banner names."
};
function botDifficulty() {
  var v = storageGet(DIFF_KEY);
  return DIFF_LEVELS.indexOf(v) >= 0 ? v : "normal";
}
function setDifficulty(level) {
  if (DIFF_LEVELS.indexOf(level) < 0) return;
  storageSet(DIFF_KEY, level);
  renderDifficulty();
}
function renderDifficulty() {
  var lv = botDifficulty();
  Array.prototype.forEach.call(document.querySelectorAll(".diffbtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-diff") === lv ? "true" : "false");
  });
  var blurb = $("diffBlurb");
  if (blurb) blurb.textContent = DIFF_BLURB[lv];
  var line = $("cpuDiffLine");
  if (line) line.textContent = "Difficulty: " + DIFF_NAME[lv];
  renderModeBadge();
}
// 0325: the play screen names the game it is showing. vs Computer also names
// the live difficulty, and this is called from renderDifficulty() so a change
// made in Settings mid-game moves the badge on the same tap that stores it --
// the bot's next turn already reads the new level, and the badge must agree.
var MODE_LABEL = { computer: "Computer", juno: "Juno", agent: "Agent", friend: "Friend" };
function renderModeBadge() {
  var el = $("modeBadge");
  if (!el) return;
  var mode = (typeof ui !== "undefined" && ui.mode) || null;
  if (!mode || !S) { el.textContent = ""; return; }
  // 0340: an online friend game says so, right on the badge.
  el.textContent = mode === "computer"
    ? "vs Computer \u00b7 " + DIFF_NAME[botDifficulty()]
    : (mode === "friend" && ui.online)
      ? "vs Friend \u00b7 online"
      : "vs " + (MODE_LABEL[mode] || mode);
  el.setAttribute("data-mode", mode);
}
var AUDIO = { ctx: null };

function storageGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
function storageSet(k, v) { try { window.localStorage.setItem(k, v); return true; } catch (e) { return false; } }
function storageRemove(k) { try { window.localStorage.removeItem(k); return true; } catch (e) { return false; } }

/* ============ 0331: the fog of war switch ============
   Three pieces of state, kept deliberately separate so a game can be flipped
   mid-play without losing what either side had already seen:
     S.fogOn   the per-game flag (default On; travels in saves and share codes)
     S.fog     the reveal sets, exactly as before -- null means "no fog", which
               every existing reader already treats as everything revealed
     S.fogSnap the reveal sets parked while the switch is off, so Off -> On can
               put them back and then add whatever the stacks see by now
   The rule book's fairness clause is untouched: with fog off BOTH sides' sets
   are irrelevant, because isRevealed answers true for every tile, and the bot
   reads the same isRevealed. */
var FOG_KEY = "pc-fog";
function fogOnPref() {
  return storageGet(FOG_KEY) !== "off";
}
function fogTilesInPlay(list) {
  return (list || []).filter(function (id) { return S && S.tiles && S.tiles[id]; });
}
function renderFogControl() {
  // 0331 review pass: the control shows the GAME's setting whenever a 7x7 game
  // is in play -- a save or share code can carry fog off onto a device whose
  // preference is on, and an "On" that disagrees with the face-up board is a
  // lie. Before a game (and on the 6x5 board, which has no fog) it shows the
  // preference a new game will take.
  var inGame = !!(S && S.tiles && ui.started);
  var seven = inGame && rulesV11(boardShape());
  var on = seven ? (S.fogOn !== false) : fogOnPref();
  Array.prototype.forEach.call(document.querySelectorAll(".fogbtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-fog") === (on ? "on" : "off") ? "true" : "false");
  });
  var blurb = $("fogBlurb");
  if (blurb) {
    blurb.textContent = !inGame
      ? (on ? "Fog of war is on for a new " + shapeLabel(preferredShape()) + " game."
            : "Fog of war is off: a new " + shapeLabel(preferredShape()) + " game starts face-up.")
      : (!rulesV11(boardShape())
          ? "This 6\u00d75 game is always the open board \u2014 the switch has no effect on it."
          : (S.fogOn === false
              ? "Fog is off in this game: the whole field is face-up for both sides."
              : "Fog is on in this game: face-down tiles stay hidden until a stack comes near."));
  }
}
// 0331 mid-game flip. Off -> On: restore the parked sets if the game began with
// fog on, otherwise compute a fresh setup reveal (capitals + rings) because a
// fog-off game never had one; either way then add what the stacks see now, so
// no side is handed knowledge it could not have had a turn earlier.
function applyFogSwitch(on) {
  if (!S || !S.tiles || !rulesV11(boardShape())) return;
  if (on) {
    if (S.fogOn === false) {
      if (S.fogSnap && S.fogSnap.nord && S.fogSnap.ember) {
        S.fog = { nord: fogTilesInPlay(S.fogSnap.nord), ember: fogTilesInPlay(S.fogSnap.ember) };
      } else {
        S.fog = { nord: [], ember: [] };
        setupReveal(S);
      }
      S.fogSnap = null;
      revealFor("nord");
      revealFor("ember");
    }
    S.fogOn = true;
  } else {
    if (S.fogOn !== false && S.fog && !S.fogSnap) {
      S.fogSnap = { nord: S.fog.nord.slice(), ember: S.fog.ember.slice() };
    }
    S.fogOn = false;
    S.fog = null;
  }
}
function setFog(on) {
  on = !!on;
  storageSet(FOG_KEY, on ? "on" : "off");
  if (S && S.tiles && ui.started) {
    applyFogSwitch(on);
    logLine("note", on
      ? "Fog of war on \u2014 face-down tiles are hidden again; each side sees what it had revealed, plus what its stacks see now."
      : "Fog of war off \u2014 the whole field is face-up for both sides (the face-up paper variant).");
    saveGame();
  }
  renderFogControl();
  render();
}



/* ============ 0378: selection after a merge ============
   A move onto a friendly stack that holds armies is a MERGE; onto a town's militia
   only (armies 0) it is a plain move. The default clears the selection after a
   merge, so a new player is not left holding a highlight they did not ask for;
   the Settings switch restores the old keep-selected behaviour for fast play.
   Presentation only: selection is local UI state, nothing in the rules reads it,
   and it carries no hidden information. */
var MERGE_KEEP_KEY = "pc-merge-keep";
function mergeKeepSelectedPref() { return storageGet(MERGE_KEEP_KEY) === "on"; }
// Read BEFORE doMove runs: a friendly destination holding armies is a merge, a
// town holding only its militia (armies 0) is a plain move.
function isMergeDestination(tile) {
  return !!(tile && S && S.tiles && tile.owner === S.turn && tile.armies > 0);
}
function renderMergeKeepControl() {
  var on = mergeKeepSelectedPref();
  Array.prototype.forEach.call(document.querySelectorAll(".mergekeepbtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-mergekeep") === (on ? "on" : "off") ? "true" : "false");
  });
  var blurb = $("mergeKeepBlurb");
  if (blurb) blurb.textContent = on
    ? "Merges keep the stack selected, as the board behaved before this switch."
    : "A merge clears the selection; the next stack is one tap away.";
}
function setMergeKeep(on) {
  storageSet(MERGE_KEEP_KEY, on ? "on" : "off");
  renderMergeKeepControl();
}

/* ============ 0367: board drama (Part C) + its settings switch (Part D) ============
   The seam between rules and show. Three rules hold it together:
     1. Decoration only. Each effect is fired from the engine event that has already
        happened and reads S without writing it. Nothing here can change what is
        legal, what is visible, or when a move resolves.
     2. One gate. dramaEnabled() is the only switch: Settings On/Off, persisted in
        localStorage the same way the fog and difficulty switches persist, with
        prefers-reduced-motion as the default for a player who has never chosen.
     3. Off means off. With drama off, fx() drops the event at the door: no queue, no
        nodes, no timers, no classes -- the board renders as 0364 did.
   FX is a plain global so the proof harness can count what fired and what was
   suppressed against the page's own gate, not a re-implementation of it. */
var DRAMA_KEY = "pc-drama";
var FX = { queue: [], fired: [], counts: {}, suppressed: 0, fogged: 0, live: [], timers: [] };

function dramaStoredPref() {
  var v = storageGet(DRAMA_KEY);
  return v === "on" || v === "off" ? v : null;
}
function dramaReducedMotion() {
  try {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  } catch (e) { return false; }
}
function dramaEnabled() {
  var v = dramaStoredPref();
  if (v === "on") return true;     // an explicit choice wins over the media query
  if (v === "off") return false;
  return !dramaReducedMotion();    // default On, unless the device asks for less motion
}
function renderDramaControl() {
  var on = dramaEnabled();
  Array.prototype.forEach.call(document.querySelectorAll(".dramabtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-drama") === (on ? "on" : "off") ? "true" : "false");
  });
  var blurb = $("dramaBlurb");
  if (blurb) {
    var stored = dramaStoredPref();
    blurb.textContent = "Board drama is " + (on ? "on" : "off") + " (" +
      (stored === null
        ? (dramaReducedMotion() ? "this device asks for reduced motion" : "the default for this device")
        : "chosen on this device") + ")." +
      (dramaReducedMotion() && stored !== "on"
        ? " Your device asks for reduced motion, so the board stays still."
        : "");
  }
  if (document.body) {
    document.body.classList.toggle("drama-on", on);
    // 0369 Part B: the diamond presentation is the drama-on table (0368 Part F).
    // It gets its own class so "hide the header letters and the tile coordinates"
    // is a rule about the PRESENTATION, not about the switch that happens to
    // select it today -- the two cannot drift apart because one pass sets both.
    document.body.classList.toggle("iso-board", on);
  }
}
function setDrama(on) {
  storageSet(DRAMA_KEY, on ? "on" : "off");
  if (!on) clearFx();
  renderDramaControl();
}
function clearFx() {
  FX.queue.length = 0;
  FX.timers.forEach(function (t) { clearTimeout(t); clearInterval(t); });
  FX.timers.length = 0;
  FX.live.forEach(function (n) { if (n && n.parentNode) n.parentNode.removeChild(n); });
  FX.live.length = 0;
  var layer = $("fxLayer");
  if (layer) layer.innerHTML = "";
}
function fxTimer(fn, ms, repeat) {
  var id = repeat ? setInterval(fn, ms) : setTimeout(fn, ms);
  FX.timers.push(id);
  return id;
}
// 0369 Part C: the fog gate. An effect that names a tile may only be drawn when the
// HUMAN side can see that tile. A fight, a capture or a treasure claim can resolve on
// a tile that is still face-down for the viewer -- barbarian stacks step toward the
// nearest stack from anywhere on the map, and the bot fights out of sight -- and an
// effect painted there would announce a hidden tile's contents: the same class of leak
// as the deleted movement dot, and the one the 0368 encounter flash fix closed for a
// single effect. The gate is explicit and kind-by-kind, so a new effect cannot inherit
// an "ungated" default by accident: adding a kind here is a deliberate act.
//   Gated: dice, damage, capture, treasure, encounter -- each carries data.tile.
//   Not gated, and why: fog (only fires for tiles that JUST entered the reveal set),
//   barb (same, from the same diff), income (the viewer's own gold counter).
// A gated event with no tile is dropped rather than drawn on the wrong tile.
var FX_TILE_KINDS = { dice: 1, damage: 1, capture: 1, barbTake: 1, treasure: 1, encounter: 1 };
function fxTileVisible(data) {
  if (!data || !data.tile) return false;
  if (!S || !S.tiles) return true;           // no board yet: nothing to leak
  if (!S.tiles[data.tile]) return false;
  return isRevealed(humanSide(), data.tile);
}
function fxGate(kind, data) {
  if (!FX_TILE_KINDS[kind]) return true;
  return fxTileVisible(data);
}
// The one event entry point. Off -> counted as suppressed and dropped, which is what
// the "drama off renders exactly as before" criterion rests on. Hidden -> counted as
// fogged and dropped, BEFORE any node exists and before any sound cue is picked, so a
// player cannot hear a fight they are not allowed to see either.
function fx(kind, data) {
  if (!dramaEnabled()) { FX.suppressed += 1; return false; }
  if (!fxGate(kind, data)) { FX.fogged += 1; return false; }
  FX.fired.push(kind);
  FX.counts[kind] = (FX.counts[kind] || 0) + 1;
  FX.queue.push({ kind: kind, data: data || {} });
  return true;
}
// 0368 Part D/E: an event is a rules event first and a show second. The SOUND cue
// runs outside the drama gate (a player with the animations off still hears the
// encounter), then the animation is queued behind it. Every event in dramaSync goes
// through here so a cue can never be attached to a different beat than its effect.
var CUE_FOR = { capture: "capture", treasure: "treasure", encounter: "encounter" };
function ev(kind, data) {
  // 0369 Part C: the fog gate runs before the cue, so an event on an unrevealed tile
  // is silent as well as invisible.
  if (!fxGate(kind, data)) { FX.fogged += 1; return false; }
  if (CUE_FOR[kind]) playCue(CUE_FOR[kind]);
  return fx(kind, data);
}
function fxBoxOf(id) {
  var layer = $("fxLayer");
  if (!layer) return null;
  var el = document.querySelector('#board [data-tile="' + id + '"]');
  if (!el) return null;
  // 0367.2: layout-space box. The board is tilted, and under a 3D transform the
  // tile's projected centre and the layer's projected box no longer subtract to the
  // tile's position inside the layer -- a couple of px, enough to sit a banner off
  // its tile. Walking the offset chain to the layer's own offset parent gives the
  // untransformed coordinates, which the same transform then maps identically.
  var stop = layer.offsetParent, x = 0, y = 0, n = el, guard = 0;
  while (stop && n && n !== stop && guard < 24) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; guard += 1; }
  if (stop && n === stop) return { left: x, top: y, w: el.offsetWidth, h: el.offsetHeight };
  var a = el.getBoundingClientRect(), b = layer.getBoundingClientRect();
  return { left: a.left - b.left, top: a.top - b.top, w: a.width, h: a.height };
}
function fxNode(cls, box, html) {
  var layer = $("fxLayer");
  if (!layer || !box) return null;
  var d = document.createElement("div");
  d.className = "fx " + cls;
  d.style.left = box.left + "px";
  d.style.top = box.top + "px";
  d.style.width = box.w + "px";
  d.style.height = box.h + "px";
  // 0368 Part F: the inner box is what counter-rotates on the diamond board, so a
  // banner still reads upright while the tile under it is tilted. Positions stay on
  // the outer node (layout space), which is what fxBoxOf() measures.
  d.innerHTML = '<div class="fx-in">' + (html == null ? "" : html) + "</div>";
  layer.appendChild(d);
  FX.live.push(d);
  return d;
}
function fxCenter(cls, box, html) {
  var layer = $("fxLayer");
  if (!layer || !box) return null;
  var d = document.createElement("div");
  d.className = "fx " + cls;
  d.style.left = (box.left + box.w / 2) + "px";
  d.style.top = (box.top + box.h / 2) + "px";
  d.innerHTML = '<div class="fx-in">' + (html == null ? "" : html) + "</div>";
  layer.appendChild(d);
  FX.live.push(d);
  return d;
}
function fxDrop(node) {
  if (!node) return;
  if (node.parentNode) node.parentNode.removeChild(node);
  var i = FX.live.indexOf(node);
  if (i >= 0) FX.live.splice(i, 1);
}
// render() calls this after the board is drawn, so every effect can measure its tile.
// A re-render clears the layer: effects are one-shot, never persistent state.
function dramaFlush() {
  var layer = $("fxLayer");
  if (layer) layer.innerHTML = "";
  FX.live.length = 0;
  if (!dramaEnabled()) { FX.queue.length = 0; return; }
  var q = FX.queue.splice(0, FX.queue.length);
  // A full assault can fight a dozen rounds between two renders; the show is the
  // last few beats, not a queue that keeps the player waiting.
  if (q.length > 5) q = q.slice(q.length - 5);
  q.forEach(function (e, i) {
    fxTimer(function () { fxPlay(e); }, i * 120);
  });
}
function fxPlay(e) {
  var d = e.data || {};
  if (e.kind === "dice") {
    var box = fxBoxOf(d.tile);
    if (!box) return;
    var node = fxCenter("fx-dice", box,
      '<span class="fx-die atk">' + d.aFace + "</span>" +
      '<span class="fx-total">' + d.aTotal + "</span>" +
      '<span class="fx-total vs">vs</span>' +
      '<span class="fx-total">' + d.dTotal + "</span>" +
      '<span class="fx-die def">' + d.dFace + "</span>");
    if (!node) return;
    // The faces "roll" for a beat, then settle on what the engine rolled. The random
    // faces below are display only: they never reach the state or the engine's dice.
    var step = 0, dice = node.querySelectorAll(".fx-die");
    var iv = fxTimer(function () {
      step += 1;
      if (step >= 5) { clearInterval(iv); return; }
      if (dice[0]) dice[0].textContent = String(1 + Math.floor(Math.random() * 6));
      if (dice[1]) dice[1].textContent = String(1 + Math.floor(Math.random() * 6));
    }, 90, true);
    fxTimer(function () { fxDrop(node); }, 1200);
    return;
  }
  if (e.kind === "damage") {
    var b2 = fxBoxOf(d.tile);
    var f = fxCenter("fx-float" + (d.up ? " up" : ""), b2,
      "-" + d.n + (d.n === 1 ? " army" : " armies"));
    fxTimer(function () { fxDrop(f); }, 1250);
    if (d.shake) {
      var tel = document.querySelector('#board [data-tile="' + d.tile + '"]');
      if (tel) {
        tel.classList.add("fx-shake");
        fxTimer(function () { tel.classList.remove("fx-shake"); }, 620);
      }
    }
    return;
  }
  if (e.kind === "capture") {
    var b3 = fxBoxOf(d.tile);
    var wash = fxNode("fx-wash " + d.side, b3, "");
    var banner = fxCenter("fx-banner " + d.side, b3, SIDE_NAME[d.side].toUpperCase() + " TAKES " + label(d.tile));
    fxTimer(function () { fxDrop(wash); fxDrop(banner); }, 660);
    return;
  }
  // 0393: a barbarian takeover. The tile's owner goes to null rather than to another
  // side, so the owner->owner capture rule can never see it; dramaSync raises this
  // kind instead, and it draws the same beat in crimson (wash + banner + clash ring)
  // inside the 600 ms cap. Nothing here is new information: S.tiles already holds the
  // flipped owner and the arriving stack, and the log line below the board says the
  // same thing in words.
  if (e.kind === "barbTake") {
    var bb = fxBoxOf(d.tile);
    if (!bb) return;
    var bWash = fxNode("fx-wash barb", bb, "");
    var bRing = fxNode("fx-burst barb", bb, "");
    var bBanner = fxCenter("fx-banner barb", bb, "BARBARIANS TAKE " + label(d.tile));
    fxTimer(function () { fxDrop(bWash); fxDrop(bRing); fxDrop(bBanner); }, 660);
    return;
  }
  if (e.kind === "treasure") {
    var b4 = fxBoxOf(d.tile);
    var burst = fxNode("fx-burst", b4, "");
    var tf = fxCenter("fx-float gold", b4, d.text || "treasure!");
    fxTimer(function () { fxDrop(burst); fxDrop(tf); }, 1150);
    return;
  }
  if (e.kind === "barb") {
    var b5 = fxBoxOf(d.tile);
    var pulse = fxNode("fx-pulse-barb", b5, "");
    fxTimer(function () { fxDrop(pulse); }, 1150);
    return;
  }
  if (e.kind === "fog") {
    // Ink-wash fade-in on the tile buttons themselves: renderBoard() has just drawn
    // them, and the class is dropped when the fade ends.
    (d.tiles || []).forEach(function (id) {
      var el = document.querySelector('#board [data-tile="' + id + '"]');
      if (!el) return;
      el.classList.add("fx-fog-in");
      fxTimer(function () { el.classList.remove("fx-fog-in"); }, 600);
    });
    return;
  }
  if (e.kind === "encounter") {
    // 0368 Part C: 1000 ms, two pulses. The class is the same for both defender
    // kinds; only the hue differs (red for barbarians, ember for a stack).
    var be = fxBoxOf(d.tile);
    if (!be) return;
    var flash = fxNode("fx-encounter" + (d.barb ? "" : " stack"), be, "");
    fxTimer(function () { fxDrop(flash); }, 1000);
    return;
  }
  if (e.kind === "income") {
    var el2 = document.querySelector(".side." + d.side + " .goldline b");
    if (!el2) return;
    var target = S.gold[d.side];
    var fromV = Math.max(0, target - d.amount);
    var steps = 8, i = 0;
    el2.textContent = String(fromV);
    var iv2 = fxTimer(function () {
      i += 1;
      el2.textContent = String(Math.min(target, Math.round(fromV + (d.amount * i) / steps)));
      if (i >= steps) { clearInterval(iv2); el2.textContent = String(target); }
    }, 55, true);
    var gf = document.createElement("span");
    gf.className = "fx-goldfloat";
    gf.textContent = "+" + d.amount + "/turn";
    el2.parentNode.appendChild(gf);
    fxTimer(function () { fxDrop(gf); }, 1150);
    return;
  }
}

/* --- Where the effects come from -------------------------------------------------
   No engine function is touched by this layer (the 0364 engine-identity check in
   tests/proof_0354_undo.py compares function bodies, and it stays clean apart from
   the one sanctioned finishAssault reveal). Instead render() calls dramaSync(),
   which diffs the state it is about to draw against the previous render and turns
   that diff into events -- so an effect can only describe a change that has already
   happened in the state, never anticipate one.

   The one datum a diff cannot recover is the pair of dice a round rolled, and it is
   the only thing read from outside the state: d6() is wrapped once, at this layer,
   to remember the last rolls, and the round's totals are read from the battle line
   the engine itself logged. If either is unavailable the dice beat is skipped
   rather than invented. */
var DRAMA_SNAP = null;
var DRAMA_ROLLS = [];
(function wrapDiceProbe() {
  if (typeof d6 !== "function") return;
  var real = d6;
  d6 = function () {
    var v = real();
    DRAMA_ROLLS.push(v);
    if (DRAMA_ROLLS.length > 8) DRAMA_ROLLS.shift();
    return v;
  };
})();
function capitalsKey() {
  var out = [];
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.terrain === "capital" && t.capitalSide) out.push(t.capitalSide + "@" + id);
  }
  return out.sort().join(",");
}
function dramaSnapshot() {
  var tiles = {}, id;
  for (id in S.tiles) {
    var t = S.tiles[id];
    tiles[id] = {
      owner: t.owner || null, terrain: t.terrain, armies: t.armies || 0,
      militia: t.militia || 0, barbarians: t.barbarians || 0, camp: !!t.camp,
      treasure: t.treasure ? { kind: t.treasure.kind, bonus: t.treasure.bonus } : null
    };
  }
  return {
    tiles: tiles,
    gold: { nord: S.gold.nord, ember: S.gold.ember },
    income: { nord: incomeFor("nord"), ember: incomeFor("ember") },
    caps: capitalsKey(),
    turn: S.turn, ply: S.ply, logLen: S.log.length,
    fog: S.fog && S.fog[humanSide()] ? S.fog[humanSide()].slice() : null
  };
}
function dramaTreasureText(kind, bonus) {
  if (kind === "gold") return "+10 gold";
  if (kind === "armies") return "+3 armies";
  return bonus === "attack" ? "+2 attack relic" : "+2 defense relic";
}
function dramaSync() {
  if (!S || !S.tiles || !ui.started) { DRAMA_SNAP = null; return; }
  var now = dramaSnapshot();
  var prev = DRAMA_SNAP;
  DRAMA_SNAP = now;
  // A different board (new game, a decoded code, a resume) is not a set of events:
  // reseed and draw nothing, or the first render of a fresh board would report every
  // treasure it does not have as claimed.
  if (!prev || prev.caps !== now.caps || prev.ply > now.ply) return;
  var id, a, b;

  // Dice + damage: one battle line per resolved round is the whole trigger.
  var newLog = S.log.slice(prev.logLen);
  var battle = null;
  newLog.forEach(function (e) {
    if (e.kind !== "battle") return;
    if (/assaults .* round \d+/.test(e.text)) {
      battle = e;
      // 0368 Part C: the encounter beat is the FIRST round of a fight, so it fires
      // once per assault however the rounds are split across renders. The engine's
      // own line names the tile and the defender, so this can only describe a fight
      // that already resolved -- never anticipate one.
      if (/round 1:/.test(e.text)) {
        // One flash per fight, not per render: the same round-1 line can be seen by
        // more than one render inside a single assault, so a short per-tile cooldown
        // is what makes "once per encounter" true rather than aspirational.
        var encTile = (e.text.match(/assaults ([A-H]\d)/) || [])[1] || null;
        var encNow = Date.now();
        if (!FX.lastEnc) FX.lastEnc = {};
        // 0368: fog integrity (Nova review finding 1). A fight can resolve on a tile the
        // human has not revealed -- barbarian stacks step toward the nearest stack from
        // anywhere on the map -- and an effect painted there would announce the hidden
        // tile, exactly the leak the deleted movement dot caused. Only flash a tile the
        // human side can actually see.
        var encSeen = encTile && isRevealed(humanSide(), encTile);
        if (encTile && encSeen && (!FX.lastEnc[encTile] || encNow - FX.lastEnc[encTile] > 1500)) {
          FX.lastEnc[encTile] = encNow;
          ev("encounter", { tile: encTile, barb: /the barbarians/.test(e.text) });
        }
      }
    }
  });
  if (battle) {
    var rolls = DRAMA_ROLLS.slice(-2);
    var m = /=\s*(\d+)\s+vs\b[\s\S]*?=\s*(\d+)\./.exec(battle.text);
    if (rolls.length === 2 && m) {
      fx("dice", { tile: (battle.text.match(/assaults ([A-H]\d)/) || [])[1] || null,
                   aFace: rolls[0], dFace: rolls[1], aTotal: Number(m[1]), dTotal: Number(m[2]) });
    }
    // the loser of the round is whichever stack the round took armies from
    for (id in now.tiles) {
      a = now.tiles[id]; b = prev.tiles[id];
      if (!b) continue;
      var drop = b.armies - a.armies;
      if (drop > 0) fx("damage", { tile: id, n: drop, up: !!(a.owner === S.turn), shake: drop >= 2 });
    }
  }
  // Capture: the tile changed hands from another side.
  for (id in now.tiles) {
    a = now.tiles[id]; b = prev.tiles[id];
    if (!b) continue;
    if (a.owner && b.owner && a.owner !== b.owner) ev("capture", { tile: id, side: a.owner });
  }
  // 0393: a barbarian takeover is a capture too. The rules wipe the defenders and the
  // tile stops paying anyone, but the owner goes to null instead of to another side --
  // which is why the loop above drew nothing and Stephen watched the tile flip in
  // silence. The diff's own shape is the trigger: a stack arrived on a tile that had
  // an owner and now has none.
  for (id in now.tiles) {
    a = now.tiles[id]; b = prev.tiles[id];
    if (!b || !b.owner) continue;
    if (a.owner === null && a.barbarians > (b.barbarians || 0)) ev("barbTake", { tile: id, count: a.barbarians });
  }
  // Treasure: a tile this side owned lost its treasure this pass.
  for (id in now.tiles) {
    a = now.tiles[id]; b = prev.tiles[id];
    if (!b || !b.treasure || a.treasure) continue;
    ev("treasure", { tile: id, text: dramaTreasureText(b.treasure.kind, b.treasure.bonus) });
  }
  // 0368 Part B: the plain-move "who moved" dot is gone; a move now draws nothing
  // of its own. (The diff below used to build the blue/red ghost here.)
  // Fog and barbarians: what this render newly revealed to the human side.
  if (now.fog && prev.fog) {
    var seen = {};
    prev.fog.forEach(function (t) { seen[t] = 1; });
    var added = now.fog.filter(function (t) { return !seen[t]; });
    if (added.length) fx("fog", { side: humanSide(), tiles: added });
    added.forEach(function (t) {
      if (now.tiles[t] && now.tiles[t].barbarians > 0) fx("barb", { tile: t });
    });
  }
  // Income: the turn changed, so the side that just ended collected its tally.
  if (now.ply !== prev.ply) fx("income", { side: prev.turn, amount: prev.income[prev.turn] });
}
// Part C8: the capital glow is state-derived, not event-driven -- and it is still
// decoration, so it is built only when drama is on. It reuses moveDestinations(), the
// same gate the tap handler uses, so it can never promise an assault the panel refuses.
function capitalPressureTarget(side) {
  var cap = null, id;
  for (id in S.tiles) {
    var t = S.tiles[id];
    if (t.terrain === "capital" && t.capitalSide && t.capitalSide !== side && t.owner !== side) { cap = id; break; }
  }
  if (!cap) return null;
  var reachable = neighbors(cap).some(function (n) {
    var st = S.tiles[n];
    if (!st || st.owner !== side || movable(st) <= 0) return false;
    return moveDestinations(n, side)[cap] === 1;
  });
  return reachable ? cap : null;
}

function saveGame() {
  // Only a game the player actually entered is worth resuming: a fresh page
  // load must not leave a "Continue" pointing at a board nobody has played.
  if (!S || !S.tiles || !ui.started) return false;
  // 0314: a FINISHED game is not a resumable game. Stephen won, started again and
  // landed on his conquered, fully-revealed board, because the save written at
  // game end was resumed as if playable. Persistence ends when the game does; the
  // live board, the fall overlay and "View the field" are untouched (they read S,
  // not the save).
  if (S.winner) { storageRemove(SAVE_KEY); storageRemove(LOCAL_SIDE_KEY); shelfRetireActive(); return false; }
  var ok;
  try { ok = storageSet(SAVE_KEY, encodeState(S)); } catch (e) { ok = false; }
  // 0352: the pinned view travels beside the save, never inside it (and never
  // inside a share code -- the opponent pins from their own decode).
  saveLocalSide();
  // 0353: the same save also lands in its shelf slot, so parking a game is not
  // a separate code path that can drift from the mirror above.
  shelfStoreCurrent();
  storageSet(MODE_KEY, ui.mode);
  return ok;
}

/* ============ 0354: Undo (UI layer only) ============
   Each undoable action (a move -- split, merge or pincer-free -- and a build)
   pushes a PC3 snapshot of the state BEFORE it ran. The share-code format does
   not carry `immobile` (armies built this turn) or the war log, so both travel
   beside the string: restoring a move must not hand a just-built army a second
   move, and the log must not lose the history the player just read. Attacks and
   research are COMMITTED -- committing one empties the stack -- so Undo can
   never reach back past them, and every state adoption (load, online adopt,
   shelf resume, new game, mode switch, end of turn) empties it too. */
var UNDO_MAX = 50;
function undoReset() {
  ui.undoStack = [];
  ui.researchConfirm = null;
}
function undoSnapshot(selRestore) {
  if (!S || !S.tiles || S.winner) return false;
  var snap;
  try { snap = encodeState(); } catch (e) { return false; }
  var imm = {};
  Object.keys(S.tiles).forEach(function (id) {
    if ((S.tiles[id].immobile | 0) > 0) imm[id] = S.tiles[id].immobile;
  });
  ui.undoStack.push({
    state: snap,
    imm: imm,
    log: S.log ? S.log.slice() : [],
    moveCount: ui.moveCount | 0 || 1,
    // 0378: only a MERGE snapshot carries a selection to restore; every other
    // undo keeps the pre-0378 behaviour (nothing selected after taking back).
    sel: selRestore || null
  });
  if (ui.undoStack.length > UNDO_MAX) ui.undoStack.shift();
  ui.researchConfirm = null;
  return true;
}
// Enabled only in the human's own turn, with something to take back, and never
// while the board is busy, locked, staging an assault, or an assault is running.
function undoAvailable() {
  return !!(S && S.tiles && !S.winner && ui.undoStack.length &&
    !ui.busy && !ui.locked && !ui.assault && !ui.pendingAttack && isHumanTurn());
}
function doUndo() {
  if (!undoAvailable()) return false;
  var snap = ui.undoStack.pop();
  var st;
  try { st = decodeState(snap.state, { adopt: false }); } catch (e) { return false; }
  for (var id in snap.imm) {
    if (st.tiles[id]) st.tiles[id].immobile = snap.imm[id];
  }
  if (snap.log && snap.log.length) st.log = snap.log;
  S = st;
  // 0378: restore the pre-move selection (the source stack of a merge) when it is
  // still a tile this side can hold; otherwise nothing is selected.
  ui.sel = (snap.sel && S.tiles[snap.sel] && S.tiles[snap.sel].owner === S.turn) ? snap.sel : null;
  ui.pendingAttack = null; ui.assault = null; ui.supportPicked = [];
  ui.moveCount = Math.max(1, snap.moveCount);
  ui.researchConfirm = null;
  render(); // render() -> saveGame(): the undone board is what a reload shows
  return true;
}

function hasSavedGame() {
  // 0314: a save carrying a winner counts as NO save everywhere it is consulted
  // (Continue, Resume, the #/game reload). This is the "treat-as-no-save"
  // option, chosen over clearing only at finish because older builds and any
  // path that writes a save before the winner is known would otherwise still
  // resurrect a finished board.
  var raw = storageGet(SAVE_KEY);
  if (!raw) return false;
  try { var st = decodeState(raw); return !!st.tiles && !st.winner; } catch (e) { return false; }
}
function resumeSavedGame() {
  var raw = storageGet(SAVE_KEY);
  if (!raw) return false;
  var st;
  // adopt: this is a real load, so the saved game's fog switch becomes the
  // device's setting -- hasSavedGame() validates without adopting.
  try { st = decodeState(raw, { adopt: true }); } catch (e) { return false; }
  if (st.winner) { storageRemove(SAVE_KEY); return false; }
  S = st;
  undoReset(); // 0354: a loaded game starts with nothing to take back
  ui.sel = null; ui.pendingAttack = null; ui.assault = null; ui.supportPicked = [];
  ui.busy = false; ui.locked = false; ui.junoGameId = null;
  ui.started = true;
  // 0352: restore the pinned friend view (only when it belongs to THIS game --
  // loadLocalSide checks the ply and capitals). Absent or stale -> null, and
  // humanSide falls back to the turn as a pre-0352 save did.
  ui.localSide = loadLocalSide(st);
  // 0353: Continue resumes the shelf slot this save belongs to, so the next
  // saveGame() updates that row instead of creating a duplicate.
  ui.activeId = (function () {
    var rec = shelfRead();
    var a = shelfFind(rec, rec.activeId);
    return a && a.state === raw ? a.id : null;
  })();
  // 0353: the mode the game was saved in travels in pc-mode-v1. Without it a
  // reload of a friend game came back labelled as a computer game (and the
  // Friend card then went looking for a different game).
  var savedMode = storageGet(MODE_KEY);
  if (savedMode === "computer" || savedMode === "juno" || savedMode === "agent" || savedMode === "friend") {
    ui.mode = savedMode;
  }
  // A finished game resumes on its final position without replaying the fall.
  ui.fallKey = S.winner ? S.winner + "|" + S.ply : null;
  markModePanes();
  nav("game");
  // 0340: a reload of an online game keeps its session -- resume polling and
  // lock the board when it is not this side's move.
  var online = loadOnlineSession();
  if (online) {
    ui.online = online;
    ui.mode = "friend";
    markModePanes();
    ui.locked = S.turn !== online.side;
    onlineStatus("Online game " + online.id + " resumed. You play " + SIDE_NAME[online.side] + ".", "ok");
    startOnlinePolling();
  }
  return true;
}

function audioReady() {
  if (ui.muted || !ui.audioUnlocked) return false;
  var C = window.AudioContext || window.webkitAudioContext;
  if (!C) return false;
  if (!AUDIO.ctx) { try { AUDIO.ctx = new C(); } catch (e) { return false; } }
  if (AUDIO.ctx.state === "suspended") { try { AUDIO.ctx.resume(); } catch (e) {} }
  return AUDIO.ctx;
}
function tone(ctx, freq, at, dur, type, peak) {
  var o = ctx.createOscillator(), g = ctx.createGain();
  o.type = type || "triangle";
  o.frequency.setValueAtTime(freq, at);
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(peak || 0.14, at + 0.03);
  g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
  o.connect(g); g.connect(ctx.destination);
  o.start(at); o.stop(at + dur + 0.05);
}
function drum(ctx, at, peak) {
  var o = ctx.createOscillator(), g = ctx.createGain();
  o.type = "sine";
  o.frequency.setValueAtTime(124, at);
  o.frequency.exponentialRampToValueAtTime(46, at + 0.26);
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(peak || 0.26, at + 0.012);
  g.gain.exponentialRampToValueAtTime(0.0001, at + 0.34);
  o.connect(g); g.connect(ctx.destination); o.start(at); o.stop(at + 0.4);
}
// A horn figure answered by drums when your own banner goes up; the same
// figure a fifth lower, slower, when your capital is the one that fell.
function playFallCue(won) {
  return playCue(won ? "victory" : "defeat");
}
/* 0368 Part D: ONE seam for every short cue. Recorded or sampled sounds can be
   dropped in here later -- playCue() is the only entry point the game calls, so
   swapping the synthesis for an <audio> element is a change to this one function.
   Each cue is a short oscillating recipe, no external files (the page stays a
   single file). The Sound switch gates them (audioReady), and they do NOT consult
   dramaEnabled(): a player who turns the animations off still hears the events. */
function playCue(name) {
  var ctx = audioReady();
  if (!ctx) return false;
  var t = ctx.currentTime + 0.02;
  if (name === "victory") {
    [[196, 0, .34], [261.6, .18, .34], [392, .36, .66]].forEach(function (n) {
      tone(ctx, n[0], t + n[1], n[2], "sawtooth", .09);
      tone(ctx, n[0] * 2, t + n[1], n[2], "triangle", .045);
    });
    drum(ctx, t + 0.30, .28); drum(ctx, t + 0.64, .2);
  } else if (name === "defeat") {
    [[196, 0, .44], [155.6, .26, .72], [110, .56, .95]].forEach(function (n) {
      tone(ctx, n[0], t + n[1], n[2], "sine", .12);
    });
    drum(ctx, t + 0.10, .32); drum(ctx, t + 0.54, .28);
  } else if (name === "encounter") {
    // A low two-beat war-drum threat: the barbarians are on you. Falls fast.
    tone(ctx, 98, t, .16, "square", .10);
    tone(ctx, 73.4, t + 0.15, .24, "square", .09);
    drum(ctx, t + 0.02, .30); drum(ctx, t + 0.20, .26);
  } else if (name === "capture") {
    // A short rising triad under a single drum: the tile changed hands.
    [[261.6, 0, .16], [329.6, .10, .16], [392, .20, .30]].forEach(function (n) {
      tone(ctx, n[0], t + n[1], n[2], "triangle", .10);
    });
    drum(ctx, t + 0.03, .22);
  } else if (name === "treasure") {
    // A bright three-note arpeggio: gold, armies or a relic claimed.
    [[523.3, 0, .12], [659.3, .08, .12], [784, .16, .26]].forEach(function (n) {
      tone(ctx, n[0], t + n[1], n[2], "triangle", .09);
      tone(ctx, n[0] * 2, t + n[1], n[2], "sine", .03);
    });
  } else {
    return false;
  }
  ui.soundLog.push(name);
  return true;
}
function setMuted(m) {
  ui.muted = !!m;
  storageSet(MUTE_KEY, m ? "1" : "0");
  var b = $("muteBtn");
  if (b) {
    b.setAttribute("aria-pressed", m ? "true" : "false");
    b.textContent = m ? "Sound off" : "Sound on";
  }
  renderSoundControl();
}
// 0368 Part E: the Settings panel's Sound switch. It is the SAME state as the title
// screen's Sound button (pc-muted, default on), so the two controls can never
// disagree and there is no second preference to drift.
function renderSoundControl() {
  var on = !ui.muted;
  Array.prototype.forEach.call(document.querySelectorAll(".soundbtn"), function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-sound") === (on ? "on" : "off") ? "true" : "false");
  });
  var blurb = $("soundBlurb");
  if (blurb) {
    blurb.textContent = "Sound is " + (on ? "on" : "off") + " (" + (storageGet(MUTE_KEY) === null
      ? "the default" : "chosen on this device") + ")." +
      (on && !ui.audioUnlocked ? " The first tap or press unlocks audio; browsers do not allow sound before one." : "");
  }
}
function unlockAudio() {
  if (ui.audioUnlocked) return;
  ui.audioUnlocked = true;
  var ctx = audioReady(); // create/resume on the gesture itself
  if (ctx && ctx.state === "suspended") { try { ctx.resume(); } catch (e) {} }
}
function announceFall() {
  if (!S || !S.winner) return;
  var key = S.winner + "|" + S.ply;
  if (ui.fallKey === key) return;
  ui.fallKey = key;
  var el = $("fallOverlay");
  if (!el) return;
  var loser = S.winner === "nord" ? "ember" : "nord"; // the capital that fell
  // 0352: dress the fall from the LOCAL seat's view (win/lose styling and the
  // sound cue), not from the turn. null when the side is unknown -> neutral.
  var won = localSeatWon();
  el.className = "fall side-" + S.winner + (won === null ? "" : won ? " won" : " lost");
  // 0310: the fall overlay shows the capital that fell, in its own painted art.
  el.setAttribute("data-capital", CAPITAL_NAMES[loser].toLowerCase());
  $("fallTitle").textContent = "THE FALL OF " + CAPITAL_NAMES[loser].toUpperCase();
  $("fallVictor").textContent = SIDE_NAME[S.winner] + " triumphs";
  $("fallSeal").innerHTML = EMBLEM[FACTION[S.winner].emblem];
  el.classList.remove("hidden");
  clearTimeout(ui.fallTimer);
  ui.fallTimer = setTimeout(function () { el.classList.add("settled"); }, 3400);
  playFallCue(won !== false);
}

function render() {
  dramaSync(); // 0367: turn this pass's state change into effects (UI layer only)
  // First: if a capital just fell, raise the announcement before the board is
  // drawn, so the captured capital carries its flare in this same pass.
  announceFall();
  renderVerLine();
  renderScore();
  renderModeBadge();
  renderTech();
  renderBoard();
  renderReady(); // 0372 Part A: markers above every effect, in their own layer
  renderSel();
  renderAttack();
  renderBanner();
  renderLog();
  dramaFlush(); // 0367: draw the effects this pass's events asked for
  $("endTurnBtn").disabled = !isHumanTurn() || !!ui.assault;
  $("endTurnBtn").textContent = S.winner ? "Game over" :
    ui.busy ? "Opponent is playing…" :
    ui.locked ? "Waiting…" :
    "End turn — " + SIDE_NAME[S.turn];
  var ub = $("undoBtn");
  if (ub) {
    ub.disabled = !undoAvailable();
    ub.title = ui.undoStack.length
      ? "Take back the last move or build (" + ui.undoStack.length + " to take back)"
      : "Nothing to undo";
  }
  saveGame();
}

// 0327: the header under the title names the board actually in play. The 6x5
// board is the original field, loaded from an older share code; the 7x7 board is
// the one with town growth, the tech tree, fog of war and barbarians. A fixed
// label here would call a resumed 6x5 game a 7x7 one.
function renderVerLine() {
  var el = $("verLine");
  if (!el) return;
  var sh = boardShape();
  // 0369 Part D: the line names the board actually in play, including 8x8.
  // 0372 Part C: written only when the board size it names actually changed.
  setCachedHtml(el, "ver", (sh.cols === 6 && sh.rows === 5)
    ? '<b>6&times;5 game</b> &mdash; the original board: three towns, an open field, no fog of war'
    : (sh.cols >= 8
      ? '<b>8&times;8 game</b> &mdash; five towns with militia growth &middot; 4-5 plain tiles carry a treasure &middot; four barbarian camps &middot; a 6-tech tree &middot; fog of war'
      : '<b>7&times;7 game</b> &mdash; four towns with militia growth &middot; 3-4 plain tiles carry a treasure &middot; a 6-tech tree &middot; fog of war and barbarian camps'));
}

function renderScore() {
  var n = sideStats("nord"), e = sideStats("ember");
  function sideHtml(side, st) {
    var active = S.turn === side && !S.winner;
    return '<div class="side ' + side + (active ? " active" : "") + '">' +
      '<div class="fhead"><span class="crest" data-emblem="' + FACTION[side].emblem + '" aria-hidden="true"></span>' +
      '<h2>' + (side === "nord" ? "Nordhold" : "Ember Court") + '</h2></div>' +
      '<div class="capname">' + FACTION[side].capital + '</div><div class="nums">' +
      // 0367 Part B: the standing income tally. Computed from incomeFor() on every
      // render, so a town changing hands or Banking landing moves it on the same pass.
      '<span class="goldline">🪙 <b>' + S.gold[side] + '</b><i class="inc" data-income="' +
      incomeFor(side) + '">+' + incomeFor(side) + '/turn</i></span>' +
      '<span>tiles <b>' + st.tiles + '</b></span>' +
      '<span>armies <b>' + st.armies + '</b></span></div></div>';
  }
  var sh = sideHtml("nord", n) +
    '<div class="turnbox"><span class="tlabel">Turn</span><span class="tnum">' +
    Math.ceil(S.ply / 2) + '</span><span class="twho" style="color:var(--' +
    (S.turn === "nord" ? "nord-dark" : "ember-dark") + ')">' +
    (S.winner ? "Finished" : S.turn === "nord" ? "Nordhold" : "Ember") + '</span></div>' +
    sideHtml("ember", e);
  // 0372 Part C: the scoreboard is rewritten only when a number on it moved.
  if (setCachedHtml($("scoreboard"), "score", sh)) fillEmblems($("scoreboard"));
}

function renderTech() {
  var el = $("techBar");
  if (!el || !S) return;
  var html = "";
  // Owned techs: a display list only. Rendered as static markers (span.techown),
  // never as buttons or pills, so a tap on one cannot be read as a research.
  ["nord", "ember"].forEach(function (side) {
    var list = techsOf(side);
    html += '<div class="tside ' + side + '"><span class="tname">' + SIDE_NAME[side] + ' techs</span>' +
      (list.length
        ? list.map(function (t) {
          return '<span class="techown" aria-label="researched tech: ' + TECHS[t].name +
            '"><span class="tick" aria-hidden="true">\u2713</span>' + TECHS[t].name + '</span>';
        }).join("")
        : '<span class="techown none">none</span>') + '</div>';
  });
  var side = humanSide();
  var human = isHumanTurn() && !ui.assault;
  // 0335: a tech is offered only when its rule is live in this game. Cartography
  // exists only under capital fog; with fog off the capitals are already face-up.
  var offered = TECH_ORDER.filter(function (tech) {
    return tech !== "cartography" || capsFogInPlay();
  });
  if (human) {
    // Only still-researchable techs become buttons; an owned tech is never a
    // button, and every button carries its gold cost.
    var open = offered.filter(function (tech) { return !hasTech(side, tech); });
    // Why research is blocked right now. "" (the function's own sentinel, see
    // researchBlockedReason) means the only remaining obstacle is gold.
    var why = researchBlockedReason(side) || "";
    var goldBlocked = why === "";
    var btns = open.map(function (tech) {
      var ok = canResearch(side, tech);
      var afford = S.gold[side] >= TECHS[tech].cost;
      return '<button type="button" class="techbtn" data-tech="' + tech + '"' +
        (ok ? "" : " disabled") + ' title="Research ' + TECHS[tech].name + ' for ' +
        TECHS[tech].cost + ' gold">' + TECHS[tech].name +
        '<span class="cost">' + TECHS[tech].cost + 'g</span>' +
        (goldBlocked && !afford ? '<span class="short">\u2014 short</span>' : '') +
        '</button>';
    }).join("");
    // The reason line: a real block wins; otherwise gold is the only obstacle.
    if (goldBlocked && open.length) {
      var cheapest = Math.min.apply(null, open.map(function (t) { return TECHS[t].cost; }));
      why = (S.gold[side] < cheapest) ? "not enough gold" : "";
    }
    // 0422: the description line follows the armed (tapped) tech — name + own
    // blurb from TECHS; no tech falls back to another tech's text. Before any
    // tap, Cartography keeps 0335's static line (effect text beside the card,
    // not in a tooltip only); once a tech is tapped, its own line replaces it.
    var descLine = "";
    if (ui.researchConfirm && open.indexOf(ui.researchConfirm) >= 0) {
      var dt = TECHS[ui.researchConfirm];
      descLine = '<span class="why">' + dt.name + ' \u2014 ' + dt.blurb + '.</span>';
    } else if (open.indexOf("cartography") >= 0) {
      descLine = '<span class="why">Cartography \u2014 reveal the foe capital and all fixed terrain.</span>';
    }
    // 0354: a tap ARMS a confirmation; it never researches on its own. The
    // question, the Research button and Cancel sit beside the tech buttons, so a
    // tap on a different tech re-arms for that tech. Research is committed: the
    // stack is emptied the moment doResearch actually runs.
    var confirmHtml = "";
    if (ui.researchConfirm && open.indexOf(ui.researchConfirm) >= 0) {
      var ct = TECHS[ui.researchConfirm];
      confirmHtml = '<span class="tconfirm" id="researchConfirm">' +
        '<span class="why">Research ' + ct.name + ' for ' + ct.cost +
        ' gold? Research can\u2019t be undone.</span>' +
        '<button type="button" class="btn" id="researchGo" data-tech="' + ui.researchConfirm + '">Research ' +
        ct.name + ' \u2212' + ct.cost + 'g</button>' +
        '<button type="button" class="btn" id="researchCancel">Cancel</button></span>';
    }
    html += '<div class="tresearch"><span class="tlabel"><span class="tmark" aria-hidden="true">\u2726</span>Research ' +
      SIDE_NAME[side] + '</span>' +
      (btns || '<span class="why">all ' + offered.length + ' techs researched</span>') + descLine + confirmHtml +
      (why ? '<span class="why">' + why + '</span>'
        : (open.length ? '<span class="why">any time in your turn</span>' : '')) + '</div>';
  }
  // 0372 Part C: skip the rebuild (and its listener rebind) when nothing changed.
  if (!setCachedHtml(el, "tech", html)) return;
  Array.prototype.forEach.call(el.querySelectorAll("button.techbtn"), function (b) {
    b.addEventListener("click", function () {
      if (ui.busy || ui.locked || !isHumanTurn() || ui.assault) return;
      // 0354: arming is all a tech tap does now; the confirm executes it.
      ui.researchConfirm = b.getAttribute("data-tech");
      render();
    });
  });
  var goBtn = $("researchGo");
  if (goBtn) goBtn.addEventListener("click", function () {
    var tech = ui.researchConfirm;
    if (!tech) return;
    if (ui.busy || ui.locked || !isHumanTurn() || ui.assault) return;
    ui.researchConfirm = null;
    if (doResearch(side, tech)) {
      undoReset(); // research is final: nothing before it can be taken back
      ui.sel = null;
    }
    render();
  });
  var cancelBtn = $("researchCancel");
  if (cancelBtn) cancelBtn.addEventListener("click", function () {
    ui.researchConfirm = null;
    render();
  });
}

/* 0372 Part C: incremental rendering. render() used to rebuild every panel and
   all 64 tile buttons on every tap; at 2.5x that is a full parse of 64 button
   subtrees plus the tech bar, which is the visible lag Stephen reported ("every
   tap re-renders the whole page"). Each region now keeps the last string it
   rendered and only writes DOM when that string changed, and the board keeps one
   button per tile, updating only the tiles whose signature changed. The click
   listener is attached once at creation, so there is no listener churn either. */
var RCACHE = { tiles: {}, order: [], shapeKey: "", html: {} };

function setCachedHtml(el, key, html, after) {
  if (!el) return false;
  if (RCACHE.html[key] === html) return false;
  el.innerHTML = html;
  RCACHE.html[key] = html;
  if (after) after();
  return true;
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

/* 0372 Part A: draw the ready-to-move markers in their own layer. The layer is a
   child of the untransformed .board-viewport (not of the 3D wrapper), so its
   markers are positioned in screen space and are painted above the tiles, their
   badges and the effects layer by ordinary z-order.

   Nothing on the tap path may read layout: a forced synchronous reflow after the
   board's DOM writes was measured at ~50 ms per tap at 4x CPU throttle -- more than
   the entire rest of the render. So:

   * positions are measured only for the ready tiles (<= a handful of rects), and
     only when the ready SET changed, the board re-laid out, or the zoom/pan moved
     -- never on a plain selection tap;
   * a tap that does not change which stacks are ready writes nothing at all;
   * markers are persistent nodes reused by id, so a changed set costs one style
     write per marker rather than a parse of the layer's HTML.

   The viewport width comes from a resize-maintained counter: reading
   `window.innerWidth` here after the board writes is itself a reflow. */
var RVW = { w: (typeof window !== "undefined" && window.innerWidth) || 0 };
if (typeof window !== "undefined") {
  window.addEventListener("resize", function () { RVW.w = window.innerWidth || 0; readyDirty(); }, { passive: true });
}
function readyGeo() {
  var game = typeof $ === "function" && $("screen-game");
  var hidden = !!(game && game.classList && game.classList.contains("hidden"));
  return (hidden ? "hidden" : "shown") + "|" + RCACHE.shapeKey + "|" + RVW.w + "|" + ZOOM.z + "|" + ZOOM.x + "|" + ZOOM.y + "|" + AUTOPAN.dy;
}
/* Invalidate the measured geometry: the next renderReady re-measures the ready
   tiles' rects. Called on zoom, pan, resize and board rebuild. */
function readyDirty() {
  var layer = $("readyLayer");
  if (!layer) return;
  layer.__geo = "";
  layer.__key = "";
}
/* Screen-space position of a tile's marker anchor, relative to the layer. */
function readyPos(layer, node) {
  var lr = layer.getBoundingClientRect(), tr = node.getBoundingClientRect();
  return [tr.left - lr.left + tr.width * 0.22, tr.top - lr.top + tr.height * 0.26];
}
function renderReady(force) {
  var layer = $("readyLayer");
  if (!layer) return;
  var geo = readyGeo();
  if (geo.indexOf("hidden") === 0) { layer.__key = ""; return; }
  // Stale means "the measured geometry no longer describes this board". Positions
  // are read live from each ready tile's rect below (only for the ready tiles), so
  // the guard is the geo key alone -- there is no stored position map to test, and
  // testing a field that is never assigned would make every render look stale.
  var stale = layer.__geo !== geo;
  if (stale && !force) {
    // Measure after this task's DOM writes, so the layout the browser has to do
    // for the frame is not done twice and the tap handler returns immediately.
    if (!layer.__raf) {
      layer.__raf = requestAnimationFrame(function () {
        layer.__raf = 0;
        if (layer.offsetWidth) renderReady(true);
      });
    }
    return;
  }
  var human = isHumanTurn();
  var ready = [];
  if (human) {
    Object.keys(S.tiles).forEach(function (id) {
      var t = S.tiles[id];
      if (t.owner !== S.turn || movable(t) <= 0) return;
      if (!isRevealed(humanSide(), id)) return;
      ready.push(id);
    });
  }
  var key = geo + "|" + ready.join(",");
  if (!stale && layer.__key === key) return;
  layer.__geo = geo;
  layer.__key = key;
  var marks = layer.__marks || (layer.__marks = {});
  var keep = {};
  for (var i = 0; i < ready.length; i++) {
    var id = ready[i], node = RCACHE.tiles[id];
    if (!node) continue;
    var xy = readyPos(layer, node);
    var el = marks[id];
    if (!el) {
      el = document.createElement("span");
      el.className = "rmark";
      el.setAttribute("data-ready", id);
      layer.appendChild(el);
      marks[id] = el;
    }
    el.style.left = xy[0].toFixed(1) + "px";
    el.style.top = xy[1].toFixed(1) + "px";
    keep[id] = 1;
  }
  Object.keys(marks).forEach(function (id) {
    if (keep[id]) return;
    if (marks[id].parentNode) marks[id].parentNode.removeChild(marks[id]);
    delete marks[id];
  });
}

function renderSel() {
  var p = $("selPanel");
  var side = S.turn;
  if (!ui.sel) {
    var hint = isHumanTurn()
      ? "Tap one of your stacks (green dot = ready to move), then tap a highlighted neighbour to move or attack. Tap your capital or a town you own to build there."
      : S.winner ? "The game is over. Start a new game below."
      : ui.mode === "friend" && ui.locked ? "Your turn is done — send the code below to your opponent, then load the code they send back."
      : "Waiting for " + SIDE_NAME[side] + ".";
    if (setCachedHtml(p, "sel", "<h3>Field orders</h3><p>" + hint + "</p>" + strongholdChips(side))) bindChips();
    return;
  }
  // 0401: defence in depth. Selection is gated at the tap (04-interaction.js), but a
  // stale selection can survive a resume or a share code, so the inspector refuses to
  // describe a tile this side has not revealed -- no terrain, owner, garrison or
  // treasure. The sheet still names the square, exactly as the board does under fog.
  if (!isRevealed(humanSide(), ui.sel)) {
    var fsheet = $("sheetSel");
    if (fsheet) fsheet.setAttribute("data-faction", "none");
    if (setCachedHtml(p, "sel", "<h3>Field orders</h3><p><span class=\"where\">" + ui.sel +
        "</span> is under fog — move a stack onto it to reveal what is there.</p>")) bindChips();
    return;
  }
  var t = S.tiles[ui.sel];
  /* 0383: the open sheet is tinted by the selected tile's faction, matching the
     HUD cards -- the "which side is this" cue the paper tag used to carry. */
  var sheet = $("sheetSel");
  if (sheet) sheet.setAttribute("data-faction", t.owner || "none");
  var kind = t.terrain === "capital" ? "Capital" : t.terrain === "town" ? "Town" :
    t.terrain === "hills" ? "Hills (+1 def)" : t.terrain === "forest" ? "Forest (+1 cover)" : "Plains";
  /* 0383: one info line -- name, kind, owner/ready, gold. The old multi-paragraph
     block was half the sheet's height and repeated what the header says. */
  var facts = '<span class="where">' + label(ui.sel) + '</span>' +
    '<i class="dot">·</i><span>' + kind + '</span>';
  if (t.owner) facts += '<i class="dot">·</i><span>' + SIDE_NAME[t.owner] + '</span>';
  if (t.owner === side) {
    facts += '<i class="dot">·</i><span><b>' + movable(t) + '</b> ready</span>' +
      '<i class="dot">·</i><span><b>' + S.gold[side] + '</b> gold</span>';
  } else if (t.armies > 0) {
    facts += '<i class="dot">·</i><span><b>' + t.armies + '</b> ' + (t.armies === 1 ? "army" : "armies") + '</span>';
  }
  if (t.spent > 0) facts += '<i class="dot">·</i><span>' + t.spent + ' spent</span>';
  var html = '<div class="selhead"><span class="summary">' + facts + '</span></div>';
  /* 0383: stepper and both build buttons share ONE row; the cost moved into the
     info line so the buttons can stay short enough to fit a 360 px phone. */
  var canBuild = isHumanTurn() && canBuildAt(t, side);
  var acts = "";
  if (isHumanTurn() && t.owner === side && movable(t) > 0) {
    ui.moveCount = Math.max(1, Math.min(ui.moveCount, movable(t)));
    acts += '<span class="stepper"><button type="button" id="mcMinus" aria-label="Fewer armies">−</button>' +
      '<span class="val" id="mcVal">' + ui.moveCount + '</span>' +
      '<button type="button" id="mcPlus" aria-label="More armies">+</button></span>';
  }
  if (canBuild) {
    /* 0384 iteration 3 (Stephen): the count the player is about to spend is on the
       button. N is floor(gold / ARMY_COST) -- the same expression doBuild uses for
       Build max -- so the label can never promise a build the action refuses. */
    var afford = S.gold[side] >= ARMY_COST;
    var maxN = Math.floor(S.gold[side] / ARMY_COST);
    acts += '<button type="button" class="btn gold" id="buildBtn" data-cost="' + ARMY_COST + '"' +
      (afford ? "" : " disabled") + '>Build 1 &middot; ' + ARMY_COST + 'g</button>' +
      '<button type="button" class="btn bronze" id="buildMaxBtn" data-max="' + maxN + '" data-gold="' +
      S.gold[side] + '" data-cost="' + ARMY_COST + '"' +
      (maxN > 0 ? "" : " disabled") + '>Build max (' + maxN + ')</button>';
  }
  if (acts) html += '<div class="row actrow">' + acts + '</div>';
  /* 0383: the standing paragraph is gone. Only the one sentence that prevents a
     real mistake survives, as a one-line note: built armies cannot move this turn.
     The move prompt is the other one-liner (it tells the player the next gesture). */
  if (canBuild) html += '<p class="note">Built armies can’t move until next turn.</p>';
  else if (isHumanTurn() && t.owner === side && movable(t) > 0) html += '<p class="note">Tap a highlighted tile to move or attack.</p>';
  if (t.treasure) html += '<p class="tre"><b>' + treasureDesc(t) + '</b></p>';
  if (isHumanTurn() && t.owner === side && (t.terrain === "capital" || t.terrain === "town") && t.acquiredPly >= S.ply && !canBuild) {
    html += "<p>Just captured — this stronghold can build from next turn.</p>";
  }
  /* 0383: the "Build at" row is a chooser; with one site it is dead weight. */
  if (isHumanTurn() && buildSites(side).length > 1) html += strongholdChips(side);
  // 0372 Part C: only a changed panel is rebuilt; unchanged panels keep their DOM
  // and their already-bound listeners.
  if (!setCachedHtml(p, "sel", html)) return;
  bindChips();
  var minus = $("mcMinus"), plus = $("mcPlus");
  if (minus) minus.addEventListener("click", function () { ui.moveCount = Math.max(1, ui.moveCount - 1); render(); });
  if (plus) plus.addEventListener("click", function () { ui.moveCount = Math.min(movable(t), ui.moveCount + 1); render(); });
  var bb = $("buildBtn");
  if (bb) bb.addEventListener("click", function () {
    undoSnapshot(); // 0354: a build is undoable
    if (!doBuild(side, ui.sel, 1)) ui.undoStack.pop();
    render();
  });
  var bm = $("buildMaxBtn");
  if (bm) bm.addEventListener("click", function () {
    undoSnapshot(); // 0354: a build is undoable
    if (!doBuild(side, ui.sel, 99)) ui.undoStack.pop();
    render();
  });
}

function strongholdChips(side) {
  if (!isHumanTurn()) return "";
  var sites = buildSites(side);
  if (!sites.length) return "";
  var html = '<div class="buildat"><span class="lbl">Build at</span><span class="chips">';
  sites.forEach(function (id) {
    html += '<button type="button" class="chip' + (ui.sel === id ? " on" : "") + '" data-chip="' + id +
      '" title="' + label(id) + '" aria-label="Build at ' + label(id) + '">' + label(id) + "</button>";
  });
  return html + "</span></div>";
}
function bindChips() {
  var chips = document.querySelectorAll("[data-chip]");
  for (var i = 0; i < chips.length; i++) {
    chips[i].addEventListener("click", function () {
      ui.sel = this.getAttribute("data-chip");
      ui.moveCount = 99; ui.pendingAttack = null;
      render();
    });
  }
}

function renderAttack() {
  var p = $("attackPanel");
  /* 0384: the attack sheet's header is tinted by the attacker's faction, the way
     the orders sheet's is by the selected tile's owner. Cleared when idle so a
     later non-faction sheet state cannot inherit a stale tint. */
  var attSide = ui.assault ? ui.assault.side : (ui.pendingAttack ? S.turn : null);
  if (attSide) $("sheetAttack").setAttribute("data-faction", attSide);
  else $("sheetAttack").removeAttribute("data-faction");
  if (ui.assault) {
    var as = ui.assault;
    var defTile = S.tiles[as.to];
    var asHtml = "<h3>Assault on " + label(as.to) + " — round " + as.round + " fought</h3>" +
      '<p class="vs">Your assault force: <b>' + assaultAtk(as) + "</b> · Defenders left: <b>" + defTile.armies + "</b>. " +
      "Press on with fresh rolls, or break off. Either way the assault is this stack's action for the turn, and every stack that fought is spent.</p>" +
      '<div class="row"><button type="button" class="btn danger" id="assaultGo">Press on — round ' + (as.round + 1) + '</button>' +
      '<button type="button" class="btn" id="assaultStop">Break off</button></div>';
    p.classList.remove("hidden");
    if (!setCachedHtml(p, "attack", asHtml)) return;
    $("assaultGo").addEventListener("click", continueAssault);
    $("assaultStop").addEventListener("click", stopAssault);
    return;
  }
  if (!ui.pendingAttack) {
    p.classList.add("hidden");
    if (RCACHE.html.attack !== "") { p.innerHTML = ""; RCACHE.html.attack = ""; }
    return;
  }
  var a = ui.pendingAttack;
  var from = S.tiles[a.from], to = S.tiles[a.to];
  var total = a.count;
  ui.supportPicked.forEach(function (sid) { total += movable(S.tiles[sid]); });
  /* 0384 review of size: the support chips sit on one nowrap row, and the old
     explanatory paragraph is folded into the single rule line below. */
  var supHtml = "";
  if (a.supports.length) {
    supHtml = '<div class="sups" role="group" aria-label="Combine into the assault">';
    a.supports.forEach(function (sid) {
      var on = ui.supportPicked.indexOf(sid) >= 0;
      supHtml += '<button type="button" class="chip' + (on ? " on" : "") + '" data-sup="' + sid + '" title="' +
        sid + " joins with " + movable(S.tiles[sid]) + '">' + sid + " +" + movable(S.tiles[sid]) + "</button>";
    });
    supHtml += "</div>";
  }
  var defBonus = to.terrain === "hills" ? " +1 hills" : to.terrain === "forest" ? " +1 cover" : "";
  var relicNote = "";
  var atkRelicTiles = [a.from].concat(ui.supportPicked).filter(function (tid) {
    var tt = S.tiles[tid];
    return tt && tt.treasure && tt.treasure.kind === "relic" && tt.treasure.bonus === "attack" && tt.owner === S.turn;
  });
  if (atkRelicTiles.length) relicNote += " Your attack relic at " + atkRelicTiles[0] + " adds +2 to your rolls.";
  if (to.treasure && to.treasure.kind === "relic" && to.treasure.bonus === "defense") relicNote += " The defenders hold a defense relic here: +2 to their rolls.";
  /* 0384: content-sized, like the 0383 orders sheet. Odds on one line, one
     two-line rule sentence (round loss rule + press-on/break-off + the 0-defender
     capture rule), the support chips on one row, both actions on one row. The
     old three-sentence explainer said nothing the rule line does not. */
  var askHtml = "<h3>Assault " + label(a.to) + "?</h3>" +
    '<p class="vs">From ' + a.from + ': you <b>' + total + "</b>" + (ui.supportPicked.length ? " (combined)" : "") + " + 🎲 vs them <b>" + to.armies + "</b>" + defBonus + " + 🎲</p>" +
    '<p class="rule">Loser of a round loses 1 army + 1 per 3 points of margin; winner none. Press on or break off after each round — the tile falls at 0 defenders. Support stacks stay put; every stack that fights is spent this turn.' + relicNote + "</p>" +
    supHtml +
    '<div class="row actrow"><button type="button" class="btn gold" id="attackGo">Begin assault</button>' +
    '<button type="button" class="btn bronze" id="attackCancel">Hold position</button></div>';
  p.classList.remove("hidden");
  if (!setCachedHtml(p, "attack", askHtml)) return;
  var supBtns = p.querySelectorAll("[data-sup]");
  for (var i = 0; i < supBtns.length; i++) {
    supBtns[i].addEventListener("click", function () {
      var sid = this.getAttribute("data-sup");
      var ix = ui.supportPicked.indexOf(sid);
      if (ix >= 0) ui.supportPicked.splice(ix, 1); else ui.supportPicked.push(sid);
      render();
    });
  }
  $("attackGo").addEventListener("click", function () {
    var sups = ui.supportPicked.slice();
    ui.pendingAttack = null;
    undoReset(); // 0354: an assault is committed -- Undo cannot reach past it
    beginAssault(a.from, a.to, a.count, sups);
  });
  $("attackCancel").addEventListener("click", function () { ui.pendingAttack = null; render(); });
}

function renderBanner() {
  var b = $("banner");
  if (S.winner) {
    // 0352: win/lose styling from the local seat; the banner text always names
    // the actual winner, whichever side this device plays.
    var mine = localSeatWon();
    var fallen = S.winner === "nord" ? "ember" : "nord";
    var winHtml = '<div class="banner ' + (mine === false ? "lose" : "win") + '">' +
      '<span class="banner-emblem" data-emblem="' + FACTION[S.winner].emblem + '" aria-hidden="true"></span>' +
      SIDE_NAME[S.winner] + " wins — " + CAPITAL_NAMES[fallen] + " has fallen. " +
      (ui.mode === "friend"
        ? (ui.online ? "The final board was sent to your opponent." : "Send the final code to your opponent so they see the result.")
        : "") +
      (S.arch ? " Ember played " + (ARCH_NAMES[S.arch] || "Balanced") + "." : "") + "</div>";
    if (setCachedHtml(b, "banner", winHtml)) fillEmblems(b);
    return;
  }
  if (ui.busy) {
    setCachedHtml(b, "banner", '<div class="banner waiting"><span class="spin"></span><span>Ember Court is playing its turn…</span></div>');
    return;
  }
  if (ui.locked && ui.mode === "juno") {
    setCachedHtml(b, "banner", '<div class="banner waiting"><span class="spin"></span><span>Your turn is with Juno — polling for the reply. You can also let the computer play Ember\'s turn from the Juno panel below.</span></div>');
    return;
  }
  setCachedHtml(b, "banner", "");
}

// 0401 (decision 2026-12-14, war-log leak folded into this task): the war log is a
// view like any other, so it gets the board's fog gate. The engine's lines are written
// with the true board -- an assault names the defender's garrison and the tile, a move
// names both ends, a treasure claim names the cache's tile -- and the log panel used
// to print every one of them verbatim, so a player could read a fight on a tile they
// had never revealed. Rule: a log line whose text names a tile the viewing side has
// NOT revealed is not rendered at all (no placeholder, no count, no id). Revealed tiles
// and lines that name no tile (income, tech, notes) render exactly as before; fog off
// renders everything, because isRevealed is true for every tile with fog off.
// Nothing in the engine changes: this is a read of the engine's own text at paint time,
// so the 0364 engine-identity check stays clean.
var LOG_TILE_RE = /\b([A-H]\d{1,2})\b/g;
function logLineFogged(text) {
  if (!S || !S.tiles || S.fogOn === false) return false;
  var re = new RegExp(LOG_TILE_RE.source, "g");
  var m;
  while ((m = re.exec(text || "")) !== null) {
    if (S.tiles[m[1]] && !isRevealed(humanSide(), m[1])) return true;
  }
  return false;
}
function renderLog() {
  var html = "";
  S.log.forEach(function (e) {
    if (logLineFogged(e.text)) return;
    // 0393: a capture gets a mark in the log as well as on the board. The two capture
    // lines are the engine's own -- a player capture ("<side> takes A3 with 4 armies!")
    // and a barbarian takeover ("Barbarians take A3 with 2 armies...") -- so this is a
    // presentation read of existing text and touches no engine function (the 0364
    // engine-identity check in proof_0354_undo.py stays clean). data-kind is left as
    // the engine wrote it.
    var barbCap = e.kind === "barbarians" && /^Barbarians take /.test(e.text);
    // Nova (PR #10): key the side prefix on SIDE_NAME itself. A bare [A-Za-z]+ token
    // matched "Nordhold" but not "Ember Court", so every Ember capture fell through
    // to the plain battle styling. Using the same names the line is attributed with
    // keeps the mark correct for any future multi-word court.
    var capSide = e.kind === "battle" && [SIDE_NAME.nord, SIDE_NAME.ember, SIDE_NAME.neutral].some(function (n) {
      return e.text.indexOf(n + " takes ") === 0;
    });
    var cap = barbCap || (capSide && /^.+ takes [A-H]\d (with|—)/.test(e.text) && /!$/.test(e.text));
    var cls = barbCap ? "barbcap" : cap ? "capture" :
      e.kind === "battle" || e.kind === "win" ? "battle" :
      e.kind === "flavor" ? "flavor" :
      e.kind === "comment" ? "comment" : "";
    // Flavour and bridge comments are asides: no turn stamp, and the comment
    // already names its author, so it is not attributed to a side.
    if (e.kind === "flavor") { html += '<div class="flavor" data-kind="flavor">' + e.text + "</div>"; return; }
    if (e.kind === "comment") { html += '<div class="comment" data-kind="comment"><span class="lt">Juno</span>' + e.text + "</div>"; return; }
    html += '<div class="' + cls + '" data-kind="' + e.kind + '">' +
      '<span class="lt">' + SIDE_NAME[e.side] + " · turn " + Math.ceil(e.ply / 2) + "</span>" +
      (barbCap ? '<span class="capmark">\u2694</span>' : "") + e.text + "</div>";
  });
  setCachedHtml($("log"), "log", html || "<div>No moves yet.</div>");
}

