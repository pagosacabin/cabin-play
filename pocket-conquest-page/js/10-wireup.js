"use strict";
/* ============ Wire-up ============ */
function resetGame() {
  if (ui.junoPollTimer) { clearInterval(ui.junoPollTimer); ui.junoPollTimer = null; }
  // 0340: a new game ends any online session with the old one.
  stopOnlinePolling();
  ui.online = null;
  storageRemove(ONLINE_KEY);
  if ($("onlineCreated")) $("onlineCreated").classList.add("hidden");
  if ($("onlineLink")) $("onlineLink").value = "";
  onlineStatus("");
  // 0314: a start-again that replaces a finished game must also take the fall
  // announcement with it, or the finished board's banner floats over the new one.
  if (ui.fallTimer) { clearTimeout(ui.fallTimer); ui.fallTimer = null; }
  ui.fallKey = null;
  var fallEl = $("fallOverlay");
  if (fallEl) fallEl.classList.add("hidden");
  S = newState();
  zoomReset(); // 0369 Part A: zoom resets on a new game
  undoReset(); // 0354: a new game has no history from the old one
  ui.sel = null; ui.pendingAttack = null; ui.assault = null; ui.supportPicked = []; ui.busy = false; ui.locked = false; ui.junoGameId = null;
  // 0352: a new game has no pinned friend side yet.
  ui.localSide = null;
  storageRemove(LOCAL_SIDE_KEY);
  // 0353: a new game starts a NEW slot; the parked games (and their rows) stay
  // exactly as they are. saveGame() mints the id on the first render.
  ui.activeId = null;
  logLine("note", "New game. Nordhold starts with 3 armies, the Ember Court with 4, and 10 gold each. Nordhold moves first; Emberhold's extra army is the second player's compensation.");
  $("friendOut").value = "";
  $("friendStatus").textContent = "";
  setJunoStatus("");
  render();
}
$("endTurnBtn").addEventListener("click", onEndTurn);
$("undoBtn").addEventListener("click", function () { doUndo(); });
$("newGameBtn").addEventListener("click", function () {
  if (!ui.newGameArmed) {
    ui.newGameArmed = true;
    $("newGameHint").textContent = "Tap New game again to throw away this game and start fresh.";
    setTimeout(function () { ui.newGameArmed = false; $("newGameHint").textContent = ""; }, 4000);
    return;
  }
  ui.newGameArmed = false; $("newGameHint").textContent = "";
  resetGame();
});
/* 0353: entering an opponent. The live game is saved to its slot first; then
   that opponent's most recent parked game is resumed, or a fresh one is dealt.
   It NEVER reuses the live board for a different opponent -- that is how a
   friend game's position used to be handed to the computer, and how one save
   slot overwrote the parked game. A finished or untouched board is not "live"
   and is simply replaced. */
function enterMode(mode) {
  mode = mode || "computer";
  undoReset(); // 0354: a mode switch never carries history across
  if (S && S.tiles && ui.started && !S.winner) saveGame();
  if (ui.assault) { finishAssault(ui.assault, false); ui.assault = null; }
  ui.sel = null; ui.pendingAttack = null; ui.supportPicked = []; ui.busy = false;
  var rec = shelfRead();
  // Same opponent, same game: stay in it (a re-tap must not shuffle the board,
  // and a game resumed from its own save is already "this opponent's game").
  if (ui.mode === mode && S && S.tiles && !S.winner && ui.started && (ui.online || boardTouched())) {
    ui.locked = ui.online ? S.turn !== ui.online.side : false;
    if (ui.online) startOnlinePolling(); else stopOnlinePolling();
    render();
    return;
  }
  var target = mode === "friend"
    ? (rec.games.filter(function (g) { return g.kind === "online"; })[0] || null)
    : (rec.games.filter(function (g) { return g.kind === "local" && g.mode === mode; })[0] || null);
  if (target && shelfResume(target.id)) return;
  // Nothing parked for this opponent: deal a new game in this mode.
  resetGame();
  ui.mode = mode;
  var sel = $("modeSel");
  if (sel) sel.value = mode;
  markModePanes();
  if (mode === "friend") {
    stopOnlinePolling();
    if (!ui.localSide && S.ply <= 1) setLocalSide(S.turn);
    logLine("note", "Friend mode: whoever's turn it is plays on this phone, then sends the code on. Each player uses their own device.");
  } else { stopOnlinePolling(); }
  render();
  // If it's Ember's turn and a machine opponent was just picked, let it play.
  if ((mode === "computer" || mode === "agent") && S.turn === "ember" && !S.winner) {
    if (mode === "computer") runComputerTurn(); else runAgentTurn();
  }
}
$("modeSel").addEventListener("change", function () { enterMode(this.value); });
$("junoStartBtn").addEventListener("click", junoStart);
$("junoFallbackBtn").addEventListener("click", function () {
  if (ui.junoPollTimer) { clearInterval(ui.junoPollTimer); ui.junoPollTimer = null; }
  $("junoFallbackBtn").classList.add("hidden");
  ui.locked = false; ui.busy = true;
  aiTakeTurn();
  if (!S.winner) endPly();
  ui.busy = false;
  setJunoStatus("Computer played Ember's turn. Your move.");
  render();
});
$("friendLoadBtn").addEventListener("click", function () {
  var code = $("friendIn").value;
  if (!code.trim()) { $("friendStatus").textContent = "Paste a code first."; $("friendStatus").className = "statusline err"; return; }
  try {
    S = decodeState(code, { adopt: true });
    undoReset(); // 0354: a code load is a state adoption
    ui.sel = null; ui.pendingAttack = null; ui.assault = null; ui.locked = false; ui.busy = false;
    // 0352: the side to move after a load IS this device's side -- pin the view
    // to it, so the board never renders the opponent's fog from here on.
    setLocalSide(S.turn);
    $("friendStatus").textContent = "Loaded. " + SIDE_NAME[S.turn] + " to move — that's you on this phone.";
    $("friendStatus").className = "statusline ok";
    $("friendOut").value = "";
    render();
  } catch (err) {
    $("friendStatus").textContent = err.message;
    $("friendStatus").className = "statusline err";
  }
});
$("friendCopyBtn").addEventListener("click", function () {
  var ta = $("friendOut");
  if (!ta.value) { $("friendStatus").textContent = "Nothing to copy yet — end your turn first."; $("friendStatus").className = "statusline err"; return; }
  ta.select();
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(ta.value).then(function () {
      $("friendStatus").textContent = "Copied — send it to your opponent.";
      $("friendStatus").className = "statusline ok";
    }, function () { document.execCommand("copy"); });
  } else { document.execCommand("copy"); }
});


/* ============ Screens (0303): hash routing ============
   Navigation and layout only. The game state lives in S and ui exactly as
   before, so hiding a screen cannot lose it: a Juno game awaiting a reply, a
   friend game with a loaded code, and the settings fields all survive a trip
   to the menu, settings or docs and back. */
/* 0315: the flat #/menu screen is retired. The MENU is the title screen
   (#/intro); "#/menu" stays a working link that lands there, so old URLs and
   any in-page reference keep resolving. */
var ROUTES = ["intro", "play", "games", "settings", "docs", "game"];
var LEGACY_ROUTE = { menu: "intro" };
function routeOf() {
  var h = (location.hash || "").replace(/^#\/?/, "").split("?")[0];
  if (LEGACY_ROUTE[h]) return LEGACY_ROUTE[h];
  return ROUTES.indexOf(h) >= 0 ? h : "intro";
}
function markModePanes() {
  var panes = document.querySelectorAll(".modepane");
  for (var i = 0; i < panes.length; i++) panes[i].classList.add("hidden");
  var cur = $("mode-" + ui.mode);
  if (cur) cur.classList.remove("hidden");
}
function syncChrome(name) {
  // A resumable game is a saved one, not merely a session that has started:
  // a first visit must never show a Continue that has nothing to continue.
  // 0314: and a finished game is not resumable, so its session stops offering
  // Continue the moment it ends (the live board is still on screen; only the
  // promise to resume it is withdrawn).
  var started = (!!ui.started && !(S && S.winner)) || hasSavedGame();
  $("introContinueBtn").classList.toggle("hidden", !started);
  // 0353: the shelf button only exists when there is a shelf to open.
  var shelfBtn = $("introShelfBtn");
  if (shelfBtn) shelfBtn.classList.toggle("hidden", shelfRead().games.length === 0);
  var cards = document.querySelectorAll(".opp-card");
  for (var i = 0; i < cards.length; i++) {
    cards[i].setAttribute("aria-pressed", cards[i].getAttribute("data-mode") === ui.mode ? "true" : "false");
  }
  var sel = $("modeSel");
  if (sel) sel.value = ui.mode;
  renderDifficulty();
}
/* 0315 — the splash beat. The full painted picture fades in and holds; then
   the title, tagline and menu buttons fade in over it. It plays once per
   session (this page load), on the first arrival at the menu; coming back to
   the menu shows the finished state directly. Any pointer/key input during
   the beat skips straight to the finished state, and prefers-reduced-motion
   skips the fades entirely. The beat is decorative: it never gates the game,
   and a deep link straight to a screen never sees it. */
var splashPlayed = false;
var splashTimers = [];
var splashSequencing = false;

function splashReduced() {
  try { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { return false; }
}
function splashClearTimers() {
  for (var i = 0; i < splashTimers.length; i++) clearTimeout(splashTimers[i]);
  splashTimers = [];
}
function splashStopListening() {
  splashSequencing = false;
  window.removeEventListener("pointerdown", splashSkip, true);
  window.removeEventListener("keydown", splashSkip, true);
  window.removeEventListener("touchstart", splashSkip, true);
}
function splashFinish() {
  var el = $("splash");
  if (!el) return;
  splashClearTimers();
  splashStopListening();
  el.classList.remove("seq-ui");
  el.classList.add("seq", "seq-done");
  splashPlayed = true;
}
function splashSkip() {
  if (!splashSequencing) return;
  splashFinish();
}
function runSplashSequence() {
  var el = $("splash");
  if (!el) return;
  splashClearTimers();
  el.classList.remove("seq", "seq-ui", "seq-done");
  if (splashReduced()) { splashPlayed = true; return; }
  el.classList.add("seq");
  splashSequencing = true;
  window.addEventListener("pointerdown", splashSkip, true);
  window.addEventListener("keydown", splashSkip, true);
  window.addEventListener("touchstart", splashSkip, true);
  splashTimers.push(setTimeout(function () { el.classList.add("seq-ui"); }, 1600));
  splashTimers.push(setTimeout(function () {
    el.classList.add("seq-done");
    splashStopListening();
    splashPlayed = true;
  }, 2900));
}
function showScreen(name) {
  for (var i = 0; i < ROUTES.length; i++) {
    var el = $("screen-" + ROUTES[i]);
    if (el) el.classList.toggle("hidden", ROUTES[i] !== name);
  }
  /* A legacy "#/menu" link is rewritten to the menu it now means. */
  if (location.hash === "#/menu") {
    try { history.replaceState(null, "", location.pathname + location.search + "#/intro"); }
    catch (e) { /* a file:// page may refuse; the route still resolves to intro */ }
  }
  if (name === "game") {
    ui.started = true;
    render();
  }
  // 0331: the Settings blurb depends on the game in play ("fog is off in this
  // game"), so it is refreshed each time the screen is opened, not only at boot.
  if (name === "settings") { renderFogControl(); renderDramaControl(); renderSoundControl(); renderMergeKeepControl(); }
  // 0353: the shelf is rebuilt on every arrival, and open online games get a
  // light turn-badge refresh (capped, fire-and-forget).
  if (name === "games") { renderShelf(); shelfRefreshOnline(); }
  if (name === "intro") renderShelf();
  if (name === "intro" && !splashPlayed) runSplashSequence();
  syncChrome(name);
}
function nav(name) {
  var target = "#/" + name;
  if (location.hash === target) showScreen(name);
  else location.hash = target;
}
function pickMode(mode) {
  // 0353: an opponent card enters that opponent's game -- the shelf's parked
  // one if there is one, a fresh deal otherwise. enterMode() saves the live
  // game first, so no parked game is ever handed to another opponent or
  // overwritten.
  ui.started = true;
  var sel = $("modeSel");
  if (sel) sel.value = mode;
  enterMode(mode);
  nav("game");
}
(function bindScreens() {
  var pairs = [
    ["introPlayBtn", "play"], ["introShelfBtn", "games"], ["introSettingsBtn", "settings"], ["introDocsBtn", "docs"],
    /* 0315: every back/home control lands on the menu (the title screen). */
    ["playBackBtn", "intro"], ["playShelfBtn", "games"], ["gamesBackBtn", "intro"], ["shelfNewBtn", "play"],
    ["settingsBackBtn", "intro"], ["docsBackBtn", "intro"],
    ["gameMenuBtn", "intro"]
  ];
  for (var i = 0; i < pairs.length; i++) {
    (function (btn, dest) {
      var el = $(btn);
      if (el) el.addEventListener("click", function () { nav(dest); });
    })(pairs[i][0], pairs[i][1]);
  }
  // 0353: one delegated handler for the shelf rows (resume) and their remove
  // buttons -- rows are re-rendered, so per-row listeners would leak.
  var shelfList = $("shelfList");
  if (shelfList) shelfList.addEventListener("click", function (ev) {
    var t = ev.target;
    var del = t && t.closest ? t.closest("[data-del]") : null;
    if (del) { ev.preventDefault(); shelfRemove(del.getAttribute("data-del")); return; }
    var main = t && t.closest ? t.closest("[data-slot]") : null;
    if (main) { ev.preventDefault(); shelfResume(main.getAttribute("data-slot")); }
  });
  // Finishing a game now leads somewhere useful: the shelf of everything else.
  if ($("fallShelfBtn")) $("fallShelfBtn").addEventListener("click", function () {
    if (ui.fallTimer) { clearTimeout(ui.fallTimer); ui.fallTimer = null; }
    $("fallOverlay").classList.add("hidden");
    ui.fallKey = null;
    nav("games");
  });
  // Continue resumes the saved game; when there is none it is not shown at all
  // (syncChrome), so there is never a dead control on the title screen.
  $("introContinueBtn").addEventListener("click", function () {
    if (!resumeSavedGame()) nav("play");
  });
  var cards = document.querySelectorAll(".opp-card");
  for (var j = 0; j < cards.length; j++) {
    (function (card) {
      card.addEventListener("click", function () { pickMode(card.getAttribute("data-mode")); });
    })(cards[j]);
  }
  // Starting a Juno game is a pre-game action: drop straight into the board.
  $("junoStartBtn").addEventListener("click", function () { ui.started = true; nav("game"); });
  window.addEventListener("hashchange", function () { showScreen(routeOf()); });
})();
function bootScreens() {
  // 0340: an online join link (?online=…&side=…&token=…&bridge=…) opens the
  // session directly -- no code, no paste. Checked before the share-code path.
  var onlineId = "", onlineInvite = "", onlineBridge = "";
  try {
    var q = new URLSearchParams(location.search);
    onlineId = q.get("online") || "";
    onlineInvite = q.get("invite") || "";
    onlineBridge = q.get("bridge") || "";
  } catch (e) { onlineId = ""; }
  if (onlineId) {
    // Drop the token from the URL bar so a screenshot or a shared tab does not
    // hand the opponent's side away; the session itself lives in localStorage.
    try { history.replaceState(null, "", location.pathname + "#/game"); } catch (e2) { location.hash = "#/game"; }
    if (!onlineInvite) {
      onlineStatus("That join link is missing its invite — ask for a fresh link.", "err");
      showScreen("play");
      return;
    }
    onlineJoin(onlineId, onlineInvite, onlineBridge).then(function (ok) {
      if (ok) nav("game");
      else showScreen("play");
    });
    return;
  }
  var code = "";
  try { code = new URLSearchParams(location.search).get("code") || ""; } catch (e) { code = ""; }
  if (!code) {
    var m = /(?:^|[?&#])code=([^&]+)/.exec(location.hash || "");
    if (m) { try { code = decodeURIComponent(m[1]); } catch (e) { code = m[1]; } }
  }
  if (code) {
    try {
      S = decodeState(code, { adopt: true });
      undoReset(); // 0354: a share link is a state adoption
      ui.mode = "friend";
      // 0352: a share link is a code load -- the side to move here is this
      // device's side, and the view pins to it.
      setLocalSide(S.turn);
      $("friendStatus").textContent = "Share link loaded. " + SIDE_NAME[S.turn] + " to move, on this phone.";
      $("friendStatus").className = "statusline ok";
      markModePanes();
      ui.started = true;
      // Drop the code from the URL so a reload does not re-import a stale game.
      try { history.replaceState(null, "", location.pathname + "#/game"); } catch (e) { location.hash = "#/game"; }
      showScreen("game");
      return;
    } catch (err) {
      $("friendStatus").textContent = err.message;
      $("friendStatus").className = "statusline err";
      // The share panel lives in the game screen, so tell the player here too.
      $("shareStatus").textContent = "That share link did not load: " + err.message;
      $("shareStatus").classList.remove("hidden");
      try { history.replaceState(null, "", location.pathname + "#/play"); } catch (e2) { location.hash = "#/play"; }
      showScreen("play");
      return;
    }
  }
  // 0308: a reload that lands on the board resumes the saved game instead of
  // starting a fresh one behind the player's back (and then overwriting the
  // save with it).
  // 0314: with nothing resumable (a first visit, or a reload after the game
  // finished and its save was retired) the board deep link lands on the title
  // rather than opening an unintended fresh board.
  if (routeOf() === "game") {
    if (hasSavedGame() && resumeSavedGame()) return;
    nav("intro");
    return;
  }
  showScreen(routeOf());
}

/* 0308: the splash's sigils, the sound toggle, and the fall overlay. */
fillEmblems(document);
setMuted(storageGet(MUTE_KEY) === "1");
$("muteBtn").addEventListener("click", function () { setMuted(!ui.muted); });
// 0320 difficulty buttons: persisted at once, read at each bot turn.
Array.prototype.forEach.call(document.querySelectorAll(".diffbtn"), function (b) {
  b.addEventListener("click", function () { setDifficulty(b.getAttribute("data-diff")); });
});
renderDifficulty();
// 0331: the fog switch. Persisted at once; a mid-game flip applies on the spot
// (setFog -> applyFogSwitch), a pre-game one is the default new games take.
Array.prototype.forEach.call(document.querySelectorAll(".fogbtn"), function (b) {
  b.addEventListener("click", function () { setFog(b.getAttribute("data-fog") === "on"); });
});
renderFogControl();
// 0367 Part D: the drama switch. Persisted at once; Off also drops any effect that
// is already queued, so the board goes still on the same tap.
Array.prototype.forEach.call(document.querySelectorAll(".dramabtn"), function (b) {
  b.addEventListener("click", function () { setDrama(b.getAttribute("data-drama") === "on"); });
});
renderDramaControl();
// 0368 Part E: the Settings Sound switch -- the same pc-muted state as the splash
// button, so the two are one control in two places.
Array.prototype.forEach.call(document.querySelectorAll(".soundbtn"), function (b) {
  b.addEventListener("click", function () { setMuted(b.getAttribute("data-sound") === "off"); });
});
renderSoundControl();
// 0378: the merge-selection switch. Persisted at once; read by the tap handler, so
// it applies to the very next merge in either direction with no reload.
Array.prototype.forEach.call(document.querySelectorAll(".mergekeepbtn"), function (b) {
  b.addEventListener("click", function () { setMergeKeep(b.getAttribute("data-mergekeep") === "on"); });
});
renderMergeKeepControl();
// 0369 Part A: board zoom. Wired once the DOM exists; the controls are plain buttons
// so a keyboard or a screen reader can drive the same state the gestures drive.
zoomWire();
$("zoomInBtn").addEventListener("click", function () { zoomStep(1); });
$("zoomOutBtn").addEventListener("click", function () { zoomStep(-1); });
$("zoomResetBtn").addEventListener("click", function () { zoomReset(); });
// 0369 Part D: the board-size picker on the Play screen.
Array.prototype.forEach.call(document.querySelectorAll(".sizebtn"), function (b) {
  b.addEventListener("click", function () { chooseBoardSize(b.getAttribute("data-size")); });
});
renderBoardSizeControl();
$("fallDismiss").addEventListener("click", function () {
  clearTimeout(ui.fallTimer);
  $("fallOverlay").classList.add("hidden");
  render(); // drop the captured capital's flare with the announcement
});
// The first real gesture unlocks WebAudio; nothing plays before it.
window.addEventListener("pointerdown", unlockAudio, true);
window.addEventListener("keydown", unlockAudio, true);
window.addEventListener("touchstart", unlockAudio, { capture: true, passive: true });

S = newState();
logLine("note", "New game. Nordhold starts with 3 armies, the Ember Court with 4, and 10 gold each. Nordhold moves first; Emberhold's extra army is the second player's compensation.");
render();
/* ============ The bridge URL is derived from the page path (0345) ============
   No deployed copy of this file is edited per install any more. The page is
   mounted at /pocket-conquest/ on live and /pocket-conquest-preview/ on the
   preview host, and bridgeBaseDefault() maps each path to its OWN ORIGIN path
   (0392: nginx proxies both to a service, so there is no Tailscale and no
   laptop in the request path):
       /pocket-conquest/bridge            (live, at 0.9 promotion)
       /pocket-conquest-preview/bridge    (preview, live today)
   Both address fields (the friend-mode Bridge address and the Juno base URL)
   and the two help lines are filled from that one derivation at boot. A stored
   pc-online-base or a value the player typed still wins over it. */

function applyJunoBaseDefault() {
  // 0345: one derived default fills both address fields. The online field also
  // honours a stored pc-online-base; a typed value is never overwritten.
  var def = bridgeBaseDefault();
  var stored = (storageGet(ONLINE_BASE_KEY) || "").trim().replace(/\/+$/, "");
  var online = $("onlineUrl");
  if (online && !online.value.trim()) online.value = stored || def;
  var input = $("junoUrl");
  if (input && !input.value.trim()) input.value = def;
  var spans = document.querySelectorAll(".juno-url");
  for (var i = 0; i < spans.length; i++) spans[i].textContent = def;
}

applyJunoBaseDefault();
applyProductVersion();
// 0353: adopt a pre-shelf save/session into the shelf before the first screen
// decides whether to offer Continue or Your games.
shelfMigrate();
renderShelf();
bootScreens();

/* ======================================================================
   0375 — full-screen game shell: sheet plumbing, the idle field-orders
   dock, and the board's fit-to-band sizing. Layout only: every render,
   rule and control stays exactly where the engine puts it; this module
   only chooses which container is visible and how wide the frame is.
   ====================================================================== */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var game = $("screen-game");
  if (!game || !$("gameBand")) return;
  if (game.getAttribute("data-shell") === "0375") return;
  game.setAttribute("data-shell", "0375");

  var band = $("gameBand");
  var frame = band.querySelector(".board-frame");
  var plate = $("boardZoom");
  var viewport = $("boardViewport");
  var dock = $("sheetSel");
  var bar = $("gameBar");
  var scrim = $("sheetScrim");
  var sheets = {
    sel: $("sheetSel"), attack: $("sheetAttack"),
    research: $("sheetResearch"), menu: $("sheetMenu")
  };
  var openSet = {};

  function barHeight() {
    if (!bar) return 0;
    var h = bar.offsetHeight;
    game.style.setProperty("--barh", h + "px");
    return h;
  }

  /* 0382: the HUD and the bar float over a full-viewport board, so the band
     reports the same height as the screen whatever is open. fitBoard() reserves
     them as padding inside the frame instead, which keeps the felt and the gilt
     edge running to every screen edge. */
  function hudHeight() {
    var hud = game.querySelector(".ghud");
    if (!hud) return 0;
    var r = hud.getBoundingClientRect();
    return Math.max(0, Math.round(r.bottom));
  }

  /* The scrim is for the two information sheets only. The selection dock and the
     attack sheet must leave the board tappable: choosing a destination tile or a
     support is part of the same gesture that opened them. */
  function refreshScrim() {
    game.classList.toggle("sheet-open", !!(openSet.research || openSet.menu));
  }

  function openSheet(name, fromAuto) {
    var el = sheets[name];
    if (!el) return;
    /* A running assault is decided in its own panel: while ui.assault is set the
       board and End Turn are blocked, so replacing the Attack sheet would make
       Press on / Break off unreachable (Nova 0375 finding 1). */
    if (ui.assault && name !== "attack") return;
    /* one sheet at a time */
    for (var k in sheets) {
      if (k === name || !sheets[k]) continue;
      sheets[k].classList.remove("open");
      openSet[k] = false;
    }
    if (!el.classList.contains("open")) el.classList.add("open");
    openSet[name] = true;
    if (fromAuto) el.setAttribute("data-auto", "1");
    refreshScrim();
    refreshSelHead();
    fitBoard();
    /* 0383: opening the sheet over a selection narrows the visible band, so the
       tile is re-checked against the new band. Closing never re-pans (no snap-back). */
    if (name === "sel") requestAnimationFrame(autoPanToSel);
  }

  function closeSheet(name) {
    var el = sheets[name];
    if (!el) return;
    /* Keep the panel that decides a running assault on screen (see openSheet). */
    if (name === "attack" && ui.assault) return;
    el.classList.remove("open");
    openSet[name] = false;
    refreshScrim();
    refreshSelHead();
    fitBoard();
  }

  function toggleSheet(name) {
    if (sheets[name] && sheets[name].classList.contains("open")) closeSheet(name);
    else openSheet(name);
  }

  /* --- wire the bar --- */
  if ($("barMenuBtn")) $("barMenuBtn").addEventListener("click", function () { toggleSheet("menu"); });
  if ($("barResearchBtn")) $("barResearchBtn").addEventListener("click", function () { toggleSheet("research"); });

  var closers = game.querySelectorAll("[data-close]");
  for (var i = 0; i < closers.length; i++) {
    closers[i].addEventListener("click", function () { closeSheet(this.getAttribute("data-close")); });
  }
  if (scrim) scrim.addEventListener("click", function () {
    for (var k in openSet) if (openSet[k]) { closeSheet(k); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") for (var k in openSet) if (openSet[k]) closeSheet(k);
  });

  /* The selection sheet doubles as the idle dock: its header expands it. */
  var selSheet = $("sheetSel");
  if (selSheet) {
    var selHead = selSheet.querySelector(".sh");
    if (selHead) selHead.addEventListener("click", function (e) {
      if (e.target && e.target.getAttribute && e.target.getAttribute("data-close")) return;
      if (selSheet.classList.contains("open")) closeSheet("sel"); else openSheet("sel");
    });
  }

  /* --- selection: auto-open on a real selection, collapse when idle --- */
  var selP = $("selPanel");
  var dismissedKey = null;
  function selKey() {
    if (!selP) return "";
    var w = selP.querySelector(".selhead .where");
    return w ? (w.textContent || "").trim() : "";
  }
  /* The dock reports the selection but does NOT expand itself: expanding it takes
     116 px off the board band, and the very next gesture after a tap is another tap
     on the board (choose a destination). The header is the affordance -- one tap
     opens it, and the board never moves under a finger mid-move. */
  /* 0380: the dock header must describe its own state. It said "tap to open" while
     the body was visibly open and scrolling, which is the confusion Stephen hit. */
  function refreshSelHead() {
    var t = $("sheetSelTitle");
    if (t) t.textContent = selHeadLabel(selKey());
  }
  function selHeadLabel(k) {
    var open = selSheet && selSheet.classList.contains("open");
    if (!k) return open ? "Field orders \u2014 tap to close" : "Field orders \u2014 tap a stack";
    return "Orders \u2014 " + k + (open ? " \u00b7 tap to close" : " \u00b7 tap to open");
  }
  /* --- 0383: auto-pan the board so the selected tile is visible above the sheet ---
     The pan is an additive screen-space dy (see AUTOPAN / zoomApply) computed from
     live rects: the visible band runs from the HUD's bottom to whichever is higher,
     the open sheet's top edge or the bar's. If the tile is already fully inside the
     band nothing moves (the player's own zoom/pan wins); otherwise the plate shifts
     by the smallest amount that brings the tile in, and when the whole plate fits
     the band it is centred on the tile. Clamped so the plate itself never leaves the
     band's own bounds. Instant, not animated: a glide under a finger reads as lag. */
  var AP = { key: null };
  function bandTop() { return hudHeight() + 2; }
  function bandBottom() {
    var b = window.innerHeight;
    if (selSheet && selSheet.classList.contains("open")) {
      var sr = selSheet.getBoundingClientRect();
      if (sr.top > 0) b = Math.min(b, sr.top);
    }
    if (bar) b = Math.min(b, bar.getBoundingClientRect().top);
    return b - 2;
  }
  function autoPanToSel() {
    if (!plate || !ui.sel) return;
    if (ui.assault) return;                       /* the assault sheet owns the board */
    if (ZOOM.mode === "drag" || ZOOM.mode === "pinch") return;
    var node = document.querySelector('#board [data-tile="' + ui.sel + '"]');
    if (!node) return;
    var top = bandTop(), bottom = bandBottom();
    if (bottom - top < 80) return;
    var tr = node.getBoundingClientRect();
    var pr = plate.getBoundingClientRect();
    var baseTop = pr.top - AUTOPAN.dy;            /* plate position with no auto offset */
    var plateH = pr.height;
    /* Absolute dy limits that keep the plate inside the band while there is room. */
    var lo = Math.min(top - baseTop, bottom - (baseTop + plateH));
    var hi = Math.max(top - baseTop, bottom - (baseTop + plateH));
    function clampDy(v) { return Math.round(Math.max(lo, Math.min(hi, v))); }
    function insideAt(dy) {
      var t0 = tr.top - AUTOPAN.dy + dy;
      return t0 >= top - 0.5 && t0 + tr.height <= bottom + 0.5;
    }
    /* Centre the tile in the band when the clamp allows it; otherwise shift by the
       smallest amount that brings it inside (a zoomed plate cannot be centred). A
       tile that is already visible is left alone when the player has zoomed or
       panned by hand: their framing is the one to keep (Nova 0383 finding 1). */
    var want = clampDy((top + bottom) / 2 - (tr.top - AUTOPAN.dy + tr.height / 2));
    var dy = want;
    if (!insideAt(dy)) {
      var need = tr.bottom > bottom ? bottom - tr.bottom : top - tr.top;
      var cand = clampDy(AUTOPAN.dy + need);
      if (insideAt(cand)) dy = cand;
    } else if (ZOOM.z > 1.001 && insideAt(AUTOPAN.dy)) {
      dy = AUTOPAN.dy;
    }
    if (dy === AUTOPAN.dy) return;
    AUTOPAN.dy = dy;
    /* 0386: the new dy is the EFFECTIVE offset's other half, so re-clamp it now.
       Without this the auto-pan can leave the plate outside the gesture window
       (an empty band above or below it), and the first drag after it would have
       to snap the board back. At 1x the clamp is a no-op and the 0383 auto-pan
       keeps its full band range. */
    if (typeof zoomClampPan === "function") zoomClampPan();
    if (typeof zoomApply === "function") zoomApply();
  }

  function syncSel() {
    var k = selKey();
    var title = $("sheetSelTitle");
    /* 0382: with nothing selected the collapsed dock is hidden outright, so the
       board is not carrying a dead strip; a selection brings the pill back. */
    if (selSheet) selSheet.classList.toggle("idle", !k);
    if (k) {
      if (title) title.textContent = selHeadLabel(k);
      /* A tile that can BUILD opens the dock by itself: the build controls are the
         whole point of that selection, and building needs no board tap. A move
         selection stays collapsed so the board cannot shift under the second tap. */
      if (selP.querySelector("#buildBtn, #buildMaxBtn") && !openSet.sel) openSheet("sel", true);
    } else {
      if (title) title.textContent = "Field orders \u2014 tap a stack";
      dismissedKey = null;
      if (openSet.sel) closeSheet("sel");
      /* 0386: a leftover auto-pan offset with no selection is a trap of its own --
         at 1x there is no gesture pan to undo it, so the board stayed displaced
         until a reload. Folding dy into ZOOM.y is a visual no-op (zoomApply draws
         ZOOM.y + dy) and hands the offset back to the gesture clamp, which is the
         only thing that can move it again once the board is zoomed. */
      if (AUTOPAN.dy) {
        ZOOM.y += AUTOPAN.dy;
        AUTOPAN.dy = 0;
        if (typeof zoomClampPan === "function") zoomClampPan();
        if (typeof zoomApply === "function") zoomApply();
      }
    }
    fitBoard();
    /* 0383: a NEW selection re-pans the board; the same selection (a stepper tap
       or a build) does not, so the board never moves under a repeating control. */
    if (k !== AP.key) {
      AP.key = k;
      if (k) requestAnimationFrame(autoPanToSel);
    }
  }
  if (selP) new MutationObserver(syncSel).observe(selP, { childList: true, subtree: true });

  /* --- attack: the panel un-hides itself when an assault is staged or running --- */
  var atkP = $("attackPanel");
  function syncAttack() {
    if (!atkP) return;
    if (atkP.classList.contains("hidden")) closeSheet("attack");
    else openSheet("attack", true);
    fitBoard();
  }
  if (atkP) new MutationObserver(syncAttack).observe(atkP, { attributes: true, attributeFilter: ["class"] });

  /* --- fit the board to the free band between HUD and bar, then re-measure --- */
  var fitting = false;
  function fitBoard() {
    if (!frame || fitting) return;
    if (game.classList.contains("hidden")) return;
    fitting = true;
    try {
      barHeight();
      /* 0382: the frame fills the viewport, so the HUD and the bar are reserved
         as padding INSIDE it: the frame's top padding keeps the column headers
         and the plate below the HUD, the viewport's bottom padding keeps them
         above the bar. Nothing shrinks the frame itself. */
      var bh = bar ? bar.offsetHeight : 0;
      var hh = hudHeight();
      var gap = 6;
      frame.style.paddingTop = (hh + gap) + "px";
      frame.style.paddingBottom = gap + "px";
      var vh = viewport ? viewport.clientHeight : (band.clientHeight - hh - bh - 2 * gap);
      var aw = band.clientWidth - 18;
      var ah = vh - bh - 2 * gap;
      if (aw < 120 || ah < 90) return;
      var w = aw, guard = 0;
      frame.style.width = w + "px";
      while (guard++ < 5) {
        var h = plate ? plate.offsetHeight : 0;
        if (!h || h <= ah || w <= 180) break;
        w = Math.max(180, Math.floor(w * (ah / h)) - 1);
        frame.style.width = w + "px";
      }
      /* The bar is the only bottom reservation now: the collapsed dock is a
         floating pill (or hidden), the open dock is a translucent-bottom sheet
         that deliberately overlaps the board rather than shrinking it. */
      if (viewport) viewport.style.paddingBottom = (bh + gap) + "px";
      /* The ready-marker layer keys its cached geometry on the window width, not
         on the frame's, so a fitted frame must invalidate it explicitly. */
      if (typeof readyDirty === "function") readyDirty();
      if (typeof renderReady === "function") renderReady(true);
    } finally { fitting = false; }
  }
  window.addEventListener("resize", function () { fitBoard(); requestAnimationFrame(autoPanToSel); });
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(function () { fitBoard(); }).observe(band);
  }
  window.addEventListener("orientationchange", function () { setTimeout(function () { fitBoard(); autoPanToSel(); }, 120); });
  new MutationObserver(function () { fitBoard(); }).observe(document.body,
    { attributes: true, attributeFilter: ["class"] });

  /* --- the page must not scroll while the shell is up --- */
  function syncShell() {
    var on = !game.classList.contains("hidden");
    document.body.classList.toggle("shell-game", on);
    if (on) { barHeight(); fitBoard(); }
  }
  new MutationObserver(syncShell).observe(game, { attributes: true, attributeFilter: ["class"] });

  var vl = $("verLine");
  if (vl) vl.title = (vl.textContent || "").replace(/\s+/g, " ").trim();

  /* first pass after the engine's own boot render */
  syncShell();
  syncSel();
  syncAttack();
  setTimeout(function () { barHeight(); fitBoard(); }, 50);
  setTimeout(function () { barHeight(); fitBoard(); }, 400);
})();

/* ============ Turn driver (0440 progress 5) ============ */
async function runComputerTurn() {
  ui.busy = true; render();
  await sleep(450);
  aiTakeTurn(S.turn);
  render();
  await sleep(350);
  if (!S.winner) endPly();
  ui.busy = false; render();
}
