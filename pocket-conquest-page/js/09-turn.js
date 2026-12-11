"use strict";
/* ============ End turn dispatch ============ */
async function onEndTurn() {
  if (!isHumanTurn()) return;
  if (ui.assault) return; // press on or break off first
  ui.pendingAttack = null;
  undoReset(); // 0354: the stack never crosses a turn boundary
  var mode = ui.mode;
  endPly(); // income for the side that just played; turn flips
  if (S.winner) { render(); return; }
  if (mode === "friend") {
    // 0340: an online game posts the board to the bridge instead of a code.
    if (ui.online) { await onlineSendTurn(); return; }
    // 0352: the turn flips here, but ui.localSide does NOT move -- the view
    // stays this device's own (that is the whole bug this task fixes).
    ui.locked = true;
    $("friendOut").value = encodeState();
    $("friendStatus").textContent = "Code ready — send it to your opponent. The board unlocks when you load the code they send back.";
    $("friendStatus").className = "statusline ok";
    render();
    $("friendOut").scrollIntoView({ behavior: "smooth", block: "nearest" });
    return;
  }
  if (mode === "computer") { render(); await runComputerTurn(); return; }
  if (mode === "agent") { render(); await runAgentTurn(); return; }
  if (mode === "juno") { ui.busy = true; render(); await junoSendAndPoll(); return; }
}

