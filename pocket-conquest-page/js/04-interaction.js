"use strict";
/* ============ Interaction ============ */
function afterAssault(a, captured) {
  if (S.tiles[a.from].owner === a.side && S.tiles[a.from].armies > 0) ui.sel = a.from;
  else if (captured) ui.sel = a.to;
  else ui.sel = null;
  ui.moveCount = 1;
}
function beginAssault(fromId, toId, count, supportIds) {
  var a = makeAssault(S.turn, fromId, toId, count, supportIds);
  if (!a) { render(); return; }
  var res = assaultRound(a);
  if (res === "ongoing") {
    ui.assault = a;
  } else {
    finishAssault(a, res === "captured");
    afterAssault(a, res === "captured");
  }
  render();
  if (ui.assault) $("attackPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function continueAssault() {
  var a = ui.assault;
  if (!a) return;
  var res = assaultRound(a);
  if (res !== "ongoing") {
    ui.assault = null;
    finishAssault(a, res === "captured");
    afterAssault(a, res === "captured");
  }
  render();
}
function stopAssault() {
  var a = ui.assault;
  if (!a) return;
  ui.assault = null;
  logLine("battle", SIDE_NAME[a.side] + " breaks off the assault on " + label(a.to) + " — " + S.tiles[a.to].armies + " defenders still hold it.");
  finishAssault(a, false);
  afterAssault(a, false);
  render();
}

function onTileTap(id) {
  if (ui.assault) return; // an assault in progress is decided in its panel
  if (!isHumanTurn()) return;
  ui.newGameArmed = false; $("newGameHint").textContent = "";
  var t = S.tiles[id];
  // 0401: a tile this side has not revealed can never be inspected or selected --
  // not as a first tap, and not while another stack/town is selected ("order mode").
  // It can still be a destination (moving onto a face-down tile flips it), so the
  // gate that matters here is on SELECTION, below; this early return only saves the
  // work when nothing is selected.
  var revealed = isRevealed(humanSide(), id);
  if (!ui.sel && !revealed) return;
  // Destination tap? The reachable set comes from moveDestinationsHuman(), the same
  // function renderBoard() highlights from: range 1, or range 2 with Logistics, as
  // THIS side sees it (0401 review MAJOR 2 -- the true-state moveDestinations() would
  // let a hidden defender on the intermediate or end tile be inferred from the
  // absence of a highlight), and a two-tile destination only when its whole path is
  // revealed for this side (Stephen's rule, 2026-12-14 -- a highlight the engine's
  // doMove then refuses is a dead tap and an oracle). A one-tile tap onto a face-down
  // neighbour stays a plain move: the engine resolves whatever is hiding there.
  var selTile = ui.sel && S.tiles[ui.sel];
  var dests = (selTile && selTile.owner === S.turn && movable(selTile) > 0)
    ? moveDestinationsHuman(ui.sel, S.turn) : null;
  if (dests && ui.sel !== id && dests[id]) {
    var count = Math.min(ui.moveCount, movable(S.tiles[ui.sel]));
    // 0401: an assault prompt names the defender's garrison, so it may only open on
    // a tile this side has actually revealed. Against a face-down neighbour the tap
    // stays a plain MOVE -- the engine resolves whatever is hiding there, exactly as
    // the rules intend, and nothing about the hidden garrison reaches the screen.
    if (dests[id] === 1 && t.armies > 0 && t.owner !== S.turn && revealed) {
      var supports = neighbors(id).filter(function (n) {
        return n !== ui.sel && S.tiles[n].owner === S.turn && movable(S.tiles[n]) > 0;
      });
      ui.pendingAttack = { from: ui.sel, to: id, count: count, supports: supports };
      ui.supportPicked = supports.length ? [supports[0]] : [];
      render();
      $("attackPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    var fromId = ui.sel;
    // 0378: a merge is a friendly destination that already holds armies, read
    // BEFORE the move resolves; a town with only its militia (armies 0) is a
    // plain move and keeps today's selection behaviour.
    var mergeMove = isMergeDestination(t);
    // 0354: snapshot BEFORE the move; a refused move discards its snapshot.
    // 0378: a merge snapshot carries the source so Undo restores its highlight.
    undoSnapshot(mergeMove ? fromId : null);
    var moved = doMove(S.turn, fromId, id, count, null);
    if (!moved) {
      // 0378: a move that did not happen never moves the selection -- it stays on
      // the source stack in both modes, not by assignment order but on purpose.
      ui.undoStack.pop();
      ui.sel = fromId;
      ui.pendingAttack = null;
      render();
      return;
    }
    if (mergeMove && !mergeKeepSelectedPref()) {
      // Default after a merge: the state the player's second tap produces today --
      // no selected stack, no destination highlights, selection sheet closed.
      ui.sel = null;
      ui.pendingAttack = null;
      ui.moveCount = 1;
      render();
      return;
    }
    ui.sel = S.tiles[id].owner === S.turn ? id : fromId;
    if (S.tiles[ui.sel] && movable(S.tiles[ui.sel]) === 0) {
      // Keep selection on the source if it still has ready armies, else the destination.
      if (S.tiles[fromId].owner === S.turn && movable(S.tiles[fromId]) > 0) ui.sel = fromId;
    }
    ui.pendingAttack = null;
    render();
    return;
  }
  ui.pendingAttack = null;
  // 0401: the fog gate. Selecting a tile opens the inspector (terrain, owner,
  // garrison, treasure) and is how a stack is picked to give orders, so a face-down
  // tile must never reach it -- in any selection mode. Tapping it with something
  // already selected therefore leaves the current selection untouched.
  if (!revealed) return;
  ui.sel = ui.sel === id ? null : id;
  var st = S.tiles[ui.sel];
  ui.moveCount = st && st.owner === S.turn ? Math.max(1, movable(st)) : 1;
  render();
}

