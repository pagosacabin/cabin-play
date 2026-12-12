"use strict";
/* ============ Juno async opponent ============ */
function setJunoStatus(msg, cls) {
  var el = $("junoStatus");
  el.textContent = msg || "";
  el.className = "statusline" + (cls ? " " + cls : "");
}
async function junoStart() {
  var base = $("junoUrl").value.trim().replace(/\/+$/, "");
  if (!base) { setJunoStatus("Paste the Juno game API base URL first.", "err"); return; }
  // 0314: a Juno game started after a finished one used to be created from the
  // finished, fully-revealed state. Start from a fresh board instead.
  // 0347: and an untouched board is not a game to carry into a new one.
  if (S && (S.winner || !boardTouched())) resetGame();
  setJunoStatus("Creating game on the Juno API…");
  try {
    var res = await fetchWithTimeout(base + "/games", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game: "pocket-conquest", mode: "juno", state: statePayload("nord") })
    }, 30000);
    if (!res.ok) throw new Error("HTTP " + res.status);
    var data = await res.json();
    ui.junoGameId = data.id || data.gameId || null;
    if (!ui.junoGameId) throw new Error("no game id in reply");
    // 0392 PC-01/PC-07: the bridge hands the creator Nord's seat token exactly
    // once and the id is no longer a credential, so keep both the token and the
    // CAS revision; every later poll and move must carry them.
    ui.junoSeat = data.seatToken || "";
    ui.junoRev = (typeof data.rev === "number") ? data.rev : 0;
    setJunoStatus("Juno game created: " + ui.junoGameId + ". Play your turn, then End turn sends it.", "ok");
  } catch (err) {
    setJunoStatus("Couldn't reach the Juno game API (" + err.message + "). Nothing was sent — check the address, or play vs Computer.", "err");
  }
}
// Apply a finished Juno reply — the turn back with Nord to move —
// exactly as a polled reply is applied: adopt a full state, or apply a
// turn plan and end Ember's ply. Returns true only when the payload
// actually carries a finished state, so callers can fall back to
// polling when it does not.
// 0299: display a move comment when the bridge's reply carries one. The
// deployed bridge (v11) returns {id, move, state} and no comment, so this
// shows nothing extra for it — and it never invents a line. Keys are checked
// defensively because the comment field is the bridge's, not the page's.
function escapeText(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function findComment(data, st) {
  var keys = ["comment", "move_comment", "moveComment", "commentary"];
  var holders = [data, data.move, st, st && st.state];
  for (var h = 0; h < holders.length; h++) {
    if (!holders[h] || typeof holders[h] !== "object") continue;
    for (var k = 0; k < keys.length; k++) {
      var v = holders[h][keys[k]];
      if (typeof v === "string" && v.trim()) {
        var text = v.trim();
        if (text.length > 400) text = text.slice(0, 400) + "…";
        return text;
      }
    }
  }
  return "";
}
function noteJunoComment(data, st) {
  var text = findComment(data, st);
  if (!text) return false;
  // adoptState/endPly may have logged above this line, so scan the recent tail
  // rather than assuming the comment is at the head.
  var recent = S.log.slice(0, 4);
  for (var i = 0; i < recent.length; i++) {
    if (recent[i].kind === "comment" && recent[i].text === escapeText(text)) return true;
  }
  logLine("comment", escapeText(text));
  return true;
}
function tryApplyJunoReply(data) {
  if (!data || typeof data !== "object") return false;
  var st = data.state || data;
  if (!st || typeof st !== "object") return false;
  if (!(st.turn === "nord" || (st.state && st.state.turn === "nord"))) return false;
  // The comment only rides on a reply the page actually applies, so the log
  // never shows a remark from an ignored or malformed payload.
  if (st.state && st.state.tiles) { adoptState(st.state); noteJunoComment(data, st); return true; }
  if (data.builds || data.moves) { applyPlan("ember", data); if (!S.winner) endPly(); noteJunoComment(data, st); return true; }
  if (st.builds || st.moves) { applyPlan("ember", st); if (!S.winner) endPly(); noteJunoComment(data, st); return true; }
  if (st.tiles) { adoptState(st); noteJunoComment(data, st); return true; }
  return false;
}
async function junoSendAndPoll() {
  var base = $("junoUrl").value.trim().replace(/\/+$/, "");
  if (!base || !ui.junoGameId) {
    setJunoStatus("No live Juno game — tap “Start Juno game” first. Ember's turn was played by the computer so the game can continue.", "err");
    aiTakeTurn();
    if (!S.winner) endPly();
    ui.busy = false; ui.locked = false; render();
    return;
  }
  ui.locked = true; render();
  try {
    var res = await fetchWithTimeout(base + "/games/" + encodeURIComponent(ui.junoGameId) + "/move", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Seat-Token": ui.junoSeat || "" },
      body: JSON.stringify({ game: "pocket-conquest", state: statePayload("ember"), rev: ui.junoRev | 0 })
    }, 30000);
    if (!res.ok) throw new Error("HTTP " + res.status);
    // The bridge computes Ember's move and returns the finished game
    // state in this POST reply — apply it right away, the same as a
    // polled reply, instead of ignoring it and polling for it.
    var postData = null;
    try { postData = await res.json(); } catch (parseErr) { postData = null; }
    if (postData && typeof postData.rev === "number") ui.junoRev = postData.rev;
    if (postData && tryApplyJunoReply(postData)) {
      ui.locked = false; ui.busy = false;
      $("junoFallbackBtn").classList.add("hidden");
      setJunoStatus("Juno replied — your move.", "ok");
      render();
      return;
    }
    setJunoStatus("Turn sent. Polling for Juno's reply…");
  } catch (err) {
    setJunoStatus("Couldn't send your turn (" + err.message + "). Use the fallback button to keep playing.", "err");
    $("junoFallbackBtn").classList.remove("hidden");
    render();
    return;
  }
  var startedAt = Date.now();
  ui.junoPollTimer = setInterval(async function () {
    try {
      var r = await fetchWithTimeout(base + "/games/" + encodeURIComponent(ui.junoGameId),
        { method: "GET", headers: { "X-Seat-Token": ui.junoSeat || "" } }, 15000);
      if (!r.ok) throw new Error("HTTP " + r.status);
      var data = await r.json();
      if (data && typeof data.rev === "number") ui.junoRev = data.rev;
      if (tryApplyJunoReply(data)) {
        clearInterval(ui.junoPollTimer); ui.junoPollTimer = null;
        ui.locked = false; ui.busy = false;
        $("junoFallbackBtn").classList.add("hidden");
        setJunoStatus("Juno replied — your move.", "ok");
        render();
      } else if (Date.now() - startedAt > 10 * 60 * 1000) {
        clearInterval(ui.junoPollTimer); ui.junoPollTimer = null;
        setJunoStatus("Still no reply after 10 minutes. You can keep waiting by ending nothing — or use the fallback button.", "err");
        $("junoFallbackBtn").classList.remove("hidden");
        render();
      }
    } catch (err) { /* transient poll errors are ignored; the next tick retries */ }
  }, 4000);
  render();
}
function adoptState(remote) {
  // Trust a full state returned by the Juno API, keeping the local log
  // and the current game's board layout (terrain, names, capital sides).
  // Only the remote owner, armies, immobile, acquiredPly, treasure, gold,
  // turn, ply and winner are applied — never a fresh random board.
  try {
    if (!remote || !remote.tiles) return;
    Object.keys(S.tiles).forEach(function (id) {
      var rt = remote.tiles[id];
      if (rt) {
        // 0392: an online reply is that seat's fogged view. A hidden tile
        // carries no contents, so keep the local copy rather than overwrite
        // it with zeros (the bridge keeps the stored value for unseen tiles).
        if (rt.hidden === true) return;
        S.tiles[id].owner = rt.owner;
        S.tiles[id].armies = rt.armies | 0;
        S.tiles[id].immobile = rt.immobile | 0;
        S.tiles[id].acquiredPly = rt.acquiredPly | 0;
        // Treasure claims by Juno are resolved by the bridge; the page
        // only displays the polled state, so take the field as sent.
        if (typeof rt.treasure !== "undefined") {
          S.tiles[id].treasure = rt.treasure ? { kind: rt.treasure.kind, bonus: rt.treasure.bonus || null } : null;
        }
        if (typeof rt.barbarians !== "undefined") S.tiles[id].barbarians = rt.barbarians | 0;
        if (typeof rt.camp !== "undefined") S.tiles[id].camp = !!rt.camp;
        if (typeof rt.immobile !== "undefined") S.tiles[id].immobile = rt.immobile | 0;
        if (typeof rt.spent !== "undefined") S.tiles[id].spent = rt.spent | 0;
        // A bridge older than 0312 sends only the boolean: a moved stack there
        // was a fully spent one.
        else if (typeof rt.moved !== "undefined") S.tiles[id].spent = rt.moved ? (rt.armies | 0) : 0;
      }
    });
    if (remote.gold) S.gold = { nord: remote.gold.nord | 0, ember: remote.gold.ember | 0 };
    // 0309: research is part of the game state the bridge plays from, so take the
    // techs it hands back; without this the page forgets Juno's research on every
    // poll while the bridge's copy remembers it.
    if (remote.techs && remote.techs.nord && remote.techs.ember) {
      S.techs = { nord: remote.techs.nord.slice(), ember: remote.techs.ember.slice() };
    }
    S.turn = remote.turn === "ember" ? "ember" : "nord";
    S.ply = remote.ply | 0 || S.ply;
    S.winner = remote.winner || null;
    // A turn handed back is fresh for the side to move -- the same clear
    // endPly() does locally (0306). Without it a page tile spent before the
    // turn was sent would stay blocked after the bridge answered.
    for (var tid in S.tiles) {
      if (S.tiles[tid].owner === S.turn) S.tiles[tid].spent = 0;
    }
    if (remote.fog && remote.fog.nord && remote.fog.ember) {
      S.fog = { nord: remote.fog.nord.slice(), ember: remote.fog.ember.slice() };
    }
    logLine("note", "Juno's reply applied from the game API.");
  } catch (err) { /* malformed state: keep local game */ }
}

/* ============ 0340: friend sessions over the bridge ============
   One link, no codes. The bridge stores the board and enforces whose turn it
   is; this module only creates/joins a session, posts a turn, and polls for the
   opponent's. Declared limit (trusted-friend v1): the bridge is a store with
   turn/token enforcement, not a move-legality referee, and the board travels
   unmasked -- a friend who inspects the wire can read the other side's stacks.
   The page still masks the DISPLAY by its own fog view. */
var ONLINE_KEY = "pc-online-v1";
var ONLINE_BASE_KEY = "pc-online-base";
// 0345: the page is served from two paths and each implies its own bridge, so
// neither address field ever needs pasting. A stored or typed base still wins.
// 0392: the preview bridge is now hosted next to the page on nordtronics.io
// (nginx proxies /pocket-conquest-preview/bridge/ to the VPS service), so the
// preview default is SAME-ORIGIN -- no Tailscale, no laptop, nothing to paste.
// The live 0.8 install is untouched until 0.9 promotion.
function bridgeBaseDefault() {
  var path = (location && location.pathname) || "";
  if (path.indexOf("pocket-conquest-preview") > -1) {
    return location.origin + "/pocket-conquest-preview/bridge";
  }
  // 0392: no tailnet host anywhere. The live mount gets its own same-origin path
  // at 0.9 promotion; until that mount exists a stored or typed base still wins,
  // and live 0.8 keeps serving its own older file untouched.
  return location.origin + "/pocket-conquest/bridge";
}
function onlineBase() {
  var el = $("onlineUrl");
  var v = ((el && el.value) || "").trim().replace(/\/+$/, "");
  var def = bridgeBaseDefault();
  if (v) {
    // Only a value that differs from the derived default is remembered: a
    // preview visit must not pin the preview bridge into live storage.
    if (v !== def) storageSet(ONLINE_BASE_KEY, v);
    return v;
  }
  var stored = (storageGet(ONLINE_BASE_KEY) || "").trim().replace(/\/+$/, "");
  // 0392: a base saved before the move off the laptop pins a host that no longer
  // serves the bridge, so drop it instead of leaving a tester stuck on a dead
  // address. Only the pre-0392 bridge host label is tested; any other stored or
  // typed base still wins, as before.
  if (stored && stored.indexOf("home.tail2bff3f") > -1) {
    storageRemove(ONLINE_BASE_KEY);
    stored = "";
  }
  return stored || def;
}
function onlineStatus(msg, cls) {
  var el = $("onlineStatus");
  if (!el) return;
  el.textContent = msg || "";
  el.className = "statusline" + (cls ? " " + cls : "");
}
function saveOnlineSession() {
  var s = ui.online;
  if (!s) { storageRemove(ONLINE_KEY); return; }
  storageSet(ONLINE_KEY, JSON.stringify({ base: s.base, id: s.id, token: s.token, side: s.side, ply: s.ply }));
}
function loadOnlineSession() {
  var raw = storageGet(ONLINE_KEY);
  if (!raw) return null;
  try {
    var s = JSON.parse(raw);
    if (!s || !s.base || !s.id || !s.token || (s.side !== "nord" && s.side !== "ember")) return null;
    s.ply = Math.max(1, s.ply | 0 || 1);
    return s;
  } catch (e) { return null; }
}
// The link carries a single-use INVITE, never the opponent's play token: the
// token is issued to whoever opens the link first, on POST /friends/{id}/join.
function onlineJoinLink(s, invite) {
  var where = location.origin + location.pathname;
  return where + "?online=" + encodeURIComponent(s.id) +
    "&invite=" + encodeURIComponent(invite || "") +
    "&bridge=" + encodeURIComponent(s.base);
}
// Build the board the bridge's state describes. A joining phone never saw the
// creator's random layout, so terrain, names and capitals come from the state.
function onlineLayout(remote) {
  var shape = shapeFromTiles(remote.tiles || {});
  if (!shape.cols || !shape.rows) shape = V11_SHAPE;
  var layout = { shape: shape, capitals: {}, towns: {} };
  Object.keys(remote.tiles || {}).forEach(function (id) {
    var t = remote.tiles[id];
    if (!t) return;
    if (t.terrain === "capital" && (t.owner === "nord" || t.owner === "ember") && !layout.capitals[t.owner]) layout.capitals[t.owner] = id;
    if (t.terrain === "town") layout.towns[id] = { name: t.name || "Town", militia: Math.max(1, (t.armies | 0) || 1) };
  });
  // 0392: an online seat view hides the foe capital (capital fog), so the join
  // reply carries the creation-time capital map — the joiner needs both capitals
  // to build the board it will play on.
  if (remote.capitals) {
    if (!layout.capitals.nord && remote.capitals.nord) layout.capitals.nord = remote.capitals.nord;
    if (!layout.capitals.ember && remote.capitals.ember) layout.capitals.ember = remote.capitals.ember;
  }
  if (!layout.capitals.nord || !layout.capitals.ember) return null;
  return layout;
}
function applyOnlineState(remote) {
  if (!remote || !remote.tiles) return false;
  var layout = onlineLayout(remote);
  if (!layout) return false;
  S = newState(layout);
  Object.keys(remote.tiles).forEach(function (id) {
    var t = S.tiles[id], rt = remote.tiles[id];
    if (!t || !rt) return;
    if (rt.terrain && rt.terrain !== "capital") t.terrain = rt.terrain;
    if (rt.name) t.name = rt.name;
  });
  // The bridge carries the fog sets only when the game has fog. No set means the
  // game was created fog-off, so it must not come back with a fresh fog layout.
  if (!remote.fog) { S.fog = null; S.fogOn = false; S.fogSnap = null; }
  adoptState(remote);
  S.log = [{ ply: S.ply, side: S.turn, kind: "note", text: "Online game loaded from the bridge. " + SIDE_NAME[S.turn] + " to move." }];
  return true;
}
function adoptOnline(remote) {
  if (!remote || !remote.tiles) return false;
  undoReset(); // 0354: adopting the bridge's board is a state adoption
  var same = !!S && !!S.tiles &&
    Object.keys(remote.tiles).length === Object.keys(S.tiles).length &&
    Object.keys(remote.tiles).every(function (id) { return !!S.tiles[id]; });
  return same ? (adoptState(remote), true) : applyOnlineState(remote);
}
async function onlineStart() {
  var base = onlineBase();
  if (!base) { onlineStatus("Paste the bridge address first.", "err"); return; }
  // Like a Juno game: never create the next game out of a finished board.
  // 0347: nor out of an untouched one — only a live game is adopted.
  if (S && (S.winner || !boardTouched())) resetGame();
  onlineStatus("Creating the game on the bridge…");
  try {
    var res = await fetchWithTimeout(base + "/friends", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game: "pocket-conquest", mode: "friend", state: statePayload("nord") })
    }, 30000);
    if (!res.ok) throw new Error("HTTP " + res.status);
    var data = await res.json();
    if (!data || !data.id || !data.tokens || !data.tokens.nord) throw new Error("no game id in the reply");
    if (!data.invite) throw new Error("no invite in the reply");
    // 0353: a new online game is a new shelf slot -- never an edit of whichever
    // game happened to be live (that is how one session used to overwrite the
    // other). The live board's own slot, if any, stays parked.
    ui.activeId = null;
    ui.online = { base: base, id: data.id, token: data.tokens.nord, side: "nord", ply: data.ply || 1 };
    saveOnlineSession();
    $("onlineLink").value = onlineJoinLink(ui.online, data.invite);
    $("onlineCreated").classList.remove("hidden");
    ui.locked = false;
    ui.started = true;
    onlineStatus("Game " + data.id + " created. Send the link. Play Nord's turn, then End turn.", "ok");
    saveGame();
    startOnlinePolling();
    render();
  } catch (err) {
    onlineStatus("Couldn't reach the bridge (" + err.message + "). Nothing was sent — the share-code flow below still works.", "err");
  }
}
async function onlineJoin(id, invite, base) {
  base = (base || "").trim().replace(/\/+$/, "");
  if (!base) { onlineStatus("That join link is missing its bridge address.", "err"); return false; }
  onlineStatus("Joining the online game…");
  try {
    // The invite is exchanged for this player's own token, once.
    var res = await fetchWithTimeout(base + "/friends/" + encodeURIComponent(id) + "/join", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ invite: invite })
    }, 20000);
    var data = null;
    try { data = await res.json(); } catch (parseErr) { data = null; }
    if (!res.ok) throw new Error((data && data.error) || ("HTTP " + res.status));
    if (!data.token) throw new Error("no player token in the reply");
    // 0392: the join reply's fogged state needs the creation-time capital map to
    // build the board (capital fog hides the foe capital from this seat).
    if (data.capitals && data.state && !data.state.capitals) data.state.capitals = data.capitals;
    if (!applyOnlineState(data.state || data)) throw new Error("the bridge sent no usable board");
    var side = data.side === "nord" ? "nord" : "ember";
    ui.mode = "friend";
    // 0353: a joined game is a new shelf slot of its own.
    ui.activeId = null;
    ui.online = { base: base, id: id, token: data.token, side: side, ply: (data.ply | 0) || 1 };
    saveOnlineSession();
    ui.sel = null; ui.pendingAttack = null; ui.assault = null; ui.supportPicked = [];
    ui.locked = S.turn !== side;
    ui.busy = false;
    ui.started = true;
    markModePanes();
    onlineStatus("Online game " + id + " loaded. You play " + SIDE_NAME[side] + ".", "ok");
    saveGame();
    startOnlinePolling();
    render();
    return true;
  } catch (err) {
    onlineStatus("Couldn't open that online game (" + err.message + ").", "err");
    return false;
  }
}
function stopOnlinePolling() {
  if (ui.onlineTimer) { clearInterval(ui.onlineTimer); ui.onlineTimer = null; }
}
function startOnlinePolling() {
  stopOnlinePolling();
  if (!ui.online) return;
  ui.onlineTimer = setInterval(function () { onlinePollOnce(); }, 5000);
}
async function onlinePollOnce() {
  var s = ui.online;
  if (!s) return;
  if (typeof document !== "undefined" && document.hidden) return;
  // A won game whose final publish failed retries it on the poll tick.
  if (S && S.winner && S.winner === s.side && !s.finalSent) { onlinePublishFinal(); return; }
  try {
    var res = await fetchWithTimeout(s.base + "/friends/" + encodeURIComponent(s.id), { method: "GET", headers: { "X-Seat-Token": s.token } }, 12000);
    if (!res.ok) return;
    var data = await res.json();
    if (!data || !data.ply || data.ply <= (s.ply || 1)) return;
    if (!adoptOnline(data.state || data)) return;
    s.ply = data.ply;
    saveOnlineSession();
    ui.locked = S.turn !== s.side;
    if (S.winner) {
      stopOnlinePolling();
      onlineStatus("Game over — " + SIDE_NAME[S.winner] + " wins.", "ok");
      storageRemove(ONLINE_KEY);
    } else {
      onlineStatus("Your opponent moved. Your turn.", "ok");
      saveGame();
    }
    render();
  } catch (e) { /* transient poll errors are ignored; the next tick retries */ }
}
async function onlineSendTurn() {
  var s = ui.online;
  if (!s) {
    aiTakeTurn();
    if (!S.winner) endPly();
    ui.busy = false; ui.locked = false; render();
    return;
  }
  ui.locked = true; ui.busy = true; render();
  var next = (s.ply || 1) + 1;
  try {
    var res = await fetchWithTimeout(s.base + "/friends/" + encodeURIComponent(s.id) + "/move", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game: "pocket-conquest", token: s.token, ply: next, state: statePayload(s.side) })
    }, 30000);
    var data = null;
    try { data = await res.json(); } catch (parseErr) { data = null; }
    if (!res.ok) throw new Error((data && data.error) || ("HTTP " + res.status));
    s.ply = (data && data.ply) || next;
    saveOnlineSession();
    onlineStatus("Turn sent. Waiting for " + SIDE_NAME[s.side === "nord" ? "ember" : "nord"] + "…", "ok");
    startOnlinePolling();
  } catch (err) {
    // The turn was not stored: unlock the board so the same position can be sent
    // again (an out-of-turn or stale-ply refusal leaves the opponent's game as is).
    ui.locked = false;
    onlineStatus("Couldn't send your turn (" + err.message + "). Your move is still here — press End turn again.", "err");
  }
  ui.busy = false;
  render();
}
// A won game is not "sent" by End turn (the button becomes "Game over"), so the
// winner publishes the final board once, the moment the capital falls.
function onlineAfterWin() {
  if (!ui.online || !S || S.winner !== ui.online.side) return;
  setTimeout(function () { onlinePublishFinal(); }, 0);
}
async function onlinePublishFinal() {
  var s = ui.online;
  if (!s || !S || !S.winner || S.winner !== s.side || s.finalSent) return;
  s.finalSent = true;
  try {
    var res = await fetchWithTimeout(s.base + "/friends/" + encodeURIComponent(s.id) + "/move", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game: "pocket-conquest", token: s.token, ply: (s.ply || 1) + 1, state: statePayload(s.side) })
    }, 20000);
    if (!res.ok) throw new Error("HTTP " + res.status);
    var data = null;
    try { data = await res.json(); } catch (parseErr) { data = null; }
    s.ply = (data && data.ply) || (s.ply || 1) + 1;
    s.finalSent = false;
    saveOnlineSession();
    stopOnlinePolling();
    onlineStatus("Game over — " + SIDE_NAME[s.side] + " wins. The final board was sent to your opponent.", "ok");
    storageRemove(ONLINE_KEY);
    render();
  } catch (err) {
    // Keep the session: the next poll retries the final publish.
    s.finalSent = false;
    onlineStatus("Game over — " + SIDE_NAME[s.side] + " wins. (Sending the final board failed: " + err.message + ".)", "ok");
  }
}
$("onlineStartBtn").addEventListener("click", onlineStart);
$("onlineCopyBtn").addEventListener("click", function () {
  var el = $("onlineLink");
  if (!el || !el.value) return;
  var done = function () { onlineStatus("Join link copied — send it to your opponent.", "ok"); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(el.value).then(done, function () { el.select(); });
  } else { el.select(); try { document.execCommand("copy"); done(); } catch (e) { /* select only */ } }
});

/* ============ 0353: the games shelf ============
   Stephen's standard: a game is a tidy package you can put down and pick back
   up. Every game in progress is a slot in one list (localStorage
   pc-shelf-v1); the engine still plays one board at a time, so resuming a slot
   swaps that game's save into S -- slots are save files, not parallel boards.
   The active game's encoded state is mirrored into pc-save-v1 exactly as
   before, which keeps Continue, the #/game reload and every pre-0353 path
   working unchanged. A finished game leaves the shelf (0314: persistence ends
   when the game does); a parked one stays until the player removes it.

   A slot: { id, kind:"local"|"online", mode, side, diff, label, ply, turn,
   updated, state (encoded PC3 string), junoGameId, online }. Local saves are
   self-contained in `state`. An online slot also carries its bridge session;
   `state` is the last board the bridge gave us, so the shelf row is honest
   offline and the resume path re-fetches before play. */
var SHELF_KEY = "pc-shelf-v1";
var MODE_KEY = "pc-mode-v1";
var SHELF_MAX = 12;

function shelfEsc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function shelfRead() {
  var rec = null;
  try { rec = JSON.parse(storageGet(SHELF_KEY) || "null"); } catch (e) { rec = null; }
  if (!rec || typeof rec !== "object") rec = {};
  if (!Array.isArray(rec.games)) rec.games = [];
  rec.games = rec.games.filter(function (g) {
    return g && g.id && (g.state || (g.online && g.online.id));
  });
  if (rec.activeId && !rec.games.some(function (g) { return g.id === rec.activeId; })) rec.activeId = null;
  return rec;
}
function shelfWrite(rec) { return storageSet(SHELF_KEY, JSON.stringify(rec)); }
function shelfFind(rec, id) {
  if (!id) return null;
  for (var i = 0; i < rec.games.length; i++) if (rec.games[i].id === id) return rec.games[i];
  return null;
}
function shelfNewId() { return "g" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
function shelfLabelFor(g) {
  if (g.label) return g.label;
  if (g.kind === "online") return "vs Friend \u2014 online";
  if (g.mode === "computer") return "vs Computer" + (g.diff && DIFF_NAME[g.diff] ? " \u2014 " + DIFF_NAME[g.diff] : "");
  if (g.mode === "juno") return "vs Juno";
  if (g.mode === "agent") return "vs Agent";
  return "vs Friend \u2014 code";
}
function shelfWhen(ts) {
  var t = Number(ts) || 0;
  if (!t) return "not played yet";
  var d = Date.now() - t;
  if (d < 60000) return "just now";
  if (d < 3600000) return Math.max(1, Math.round(d / 60000)) + " min ago";
  if (d < 86400000) return Math.round(d / 3600000) + " h ago";
  if (d < 172800000) return "yesterday";
  try { return new Date(t).toLocaleDateString(); } catch (e) { return ""; }
}
function shelfYourTurn(g) {
  if (!g.turn) return true;
  if (g.kind === "online" || g.mode === "friend") return g.turn === (g.side || "nord");
  return g.turn === "nord";
}
function shelfRowHtml(g, activeId) {
  var who = shelfYourTurn(g) ? "Your turn" : "Waiting";
  var side = SIDE_NAME[g.side || "nord"] || "Nordhold";
  var sub = "You play " + side + " \u00b7 ply " + (g.ply | 0) + " \u00b7 " + who + " \u00b7 " + shelfWhen(g.updated);
  var label = shelfLabelFor(g);
  return '<div class="shelf-row">' +
    '<button type="button" class="shelf-main" data-slot="' + shelfEsc(g.id) + '"' +
      (g.id === activeId ? ' aria-current="true"' : "") + '>' +
      '<b>' + shelfEsc(label) + '</b><span>' + shelfEsc(sub) + '</span></button>' +
    '<button type="button" class="shelf-del" data-del="' + shelfEsc(g.id) +
      '" aria-label="Remove ' + shelfEsc(label) + '">\u00d7</button>' +
    '</div>';
}
function renderShelf() {
  var rec = shelfRead();
  var list = $("shelfList");
  if (list) {
    list.innerHTML = rec.games.length
      ? rec.games.map(function (g) { return shelfRowHtml(g, rec.activeId); }).join("")
      : '<p class="shelf-empty">No parked games yet. Start one from Play and it waits here when you leave it.</p>';
  }
  var btn = $("introShelfBtn");
  if (btn) btn.classList.toggle("hidden", rec.games.length === 0);
  return rec;
}
// The live board -> its slot. Called from saveGame(), so every path that
// already persisted the game (render, End turn, a fog flip, a bg turn) keeps
// the shelf current with no second call site to forget.
function shelfStoreCurrent() {
  if (!S || !S.tiles || !ui.started) return false;
  var rec = shelfRead();
  if (S.winner) { shelfRetireActive(); return false; }
  // 0353: an untouched fresh board is not a game yet -- otherwise every mode
  // switch and every New game would mint a ply-1 row nobody played. An online
  // session is real from the moment the bridge mints it, so it always gets a row.
  if (!ui.activeId && !ui.online && !boardTouched()) return false;
  var id = ui.activeId || shelfNewId();
  var g = shelfFind(rec, id) || { id: id, updated: 0 };
  g.kind = ui.online ? "online" : "local";
  g.mode = ui.mode || "computer";
  g.diff = g.mode === "computer" ? botDifficulty() : null;
  g.side = (ui.online && ui.online.side) || (g.mode === "friend" ? (ui.localSide || S.turn) : "nord");
  g.ply = S.ply | 0;
  g.turn = S.turn;
  g.junoGameId = ui.junoGameId || null;
  g.online = ui.online ? {
    base: ui.online.base, id: ui.online.id, token: ui.online.token,
    side: ui.online.side, ply: ui.online.ply | 0
  } : null;
  g.state = encodeState();
  g.label = g.kind === "online" && g.online && g.online.label ? g.online.label : null;
  g.updated = Date.now();
  ui.activeId = id;
  rec.activeId = id;
  rec.games = rec.games.filter(function (x) { return x.id !== id; });
  rec.games.unshift(g);
  if (rec.games.length > SHELF_MAX) {
    var drop = rec.games.slice(SHELF_MAX);
    rec.games = rec.games.slice(0, SHELF_MAX);
    if (drop.some(function (x) { return x.id === rec.activeId; })) rec.activeId = rec.games[0].id;
  }
  shelfWrite(rec);
  return true;
}
function shelfRetireActive() {
  var rec = shelfRead();
  var id = ui.activeId || rec.activeId;
  if (id) {
    rec.games = rec.games.filter(function (g) { return g.id !== id; });
    if (rec.activeId === id) rec.activeId = rec.games.length ? rec.games[0].id : null;
    shelfWrite(rec);
  }
  ui.activeId = null;
}
function shelfRemove(id) {
  var rec = shelfRead();
  rec.games = rec.games.filter(function (g) { return g.id !== id; });
  if (rec.activeId === id) rec.activeId = rec.games.length ? rec.games[0].id : null;
  shelfWrite(rec);
  if (ui.activeId === id) ui.activeId = null;
  renderShelf();
}
// Move a parked game back into the engine. `state` is decoded exactly like a
// share code (adopt:true), so a saved fog switch becomes this device's again.
function shelfResume(id) {
  var rec = shelfRead(), g = shelfFind(rec, id);
  if (!g) return false;
  var st = null;
  if (g.state) {
    try { st = decodeState(g.state, { adopt: true }); } catch (e) { st = null; }
  }
  if (!st && !(g.kind === "online" && g.online)) { shelfRemove(id); return false; }
  var noBoard = !st;
  // An online slot with no saved board (a pre-0353 session adopted into the
  // shelf) has nothing to put in S yet; a placeholder keeps the screen
  // renderable for the one round-trip, and the fetch replaces it wholesale.
  if (noBoard) S = newState();
  stopOnlinePolling();
  if (ui.junoPollTimer) { clearInterval(ui.junoPollTimer); ui.junoPollTimer = null; }
  if (ui.fallTimer) { clearTimeout(ui.fallTimer); ui.fallTimer = null; }
  ui.fallKey = null;
  if ($("fallOverlay")) $("fallOverlay").classList.add("hidden");
  if (st) S = st;
  ui.mode = g.mode || "computer";
  ui.online = (g.kind === "online" && g.online)
    ? { base: g.online.base, id: g.online.id, token: g.online.token, side: g.online.side, ply: g.online.ply | 0 }
    : null;
  ui.localSide = (ui.mode === "friend" && (g.side === "nord" || g.side === "ember")) ? g.side : null;
  ui.junoGameId = g.junoGameId || null;
  ui.activeId = g.id;
  rec.activeId = g.id;
  shelfWrite(rec);
  undoReset(); // 0354: a resumed game starts with nothing to take back
  ui.sel = null; ui.pendingAttack = null; ui.assault = null; ui.supportPicked = [];
  ui.busy = false; ui.locked = false; ui.started = true;
  ui.fallKey = (S && S.winner) ? S.winner + "|" + S.ply : null;
  var sel = $("modeSel"); if (sel) sel.value = ui.mode;
  markModePanes();
  if (ui.online) {
    ui.locked = !!S && S.turn !== ui.online.side;
    saveOnlineSession();
    onlineStatus("Online game " + ui.online.id + ". You play " + SIDE_NAME[ui.online.side] + ".", "ok");
    nav("game");
    // 0353: re-fetch straight away, not only when the opponent's ply advances
    // -- the board on screen must be the friend game's, never a leftover local
    // one (the hazard this task exists to remove).
    onlineRefreshNow(noBoard);
    startOnlinePolling();
    return true;
  }
  onlineStatus("");
  if (ui.mode === "friend" && !ui.localSide) ui.localSide = loadLocalSide(S);
  nav("game");
  if (!S && !ui.online) return false;
  if ((ui.mode === "computer" || ui.mode === "agent") && S.turn === "ember" && !S.winner) {
    if (ui.mode === "computer") runComputerTurn(); else runAgentTurn();
  }
  return true;
}
// 0353: the immediate online re-fetch a resume does. Deliberately ignores the
// ply comparison the 5 s poll uses: on a resume we adopt whatever the bridge
// holds, including the same ply, because the local copy may be a stale board.
async function onlineRefreshNow(force) {
  var s = ui.online;
  if (!s) return false;
  try {
    var res = await fetchWithTimeout(s.base + "/friends/" + encodeURIComponent(s.id), { method: "GET", headers: { "X-Seat-Token": s.token } }, 12000);
    if (!res.ok) {
      onlineStatus("Showing the last known board \u2014 the bridge answered HTTP " + res.status + ".", "err");
      return false;
    }
    var data = await res.json();
    if (!data) return false;
    // `force` is for a slot with no saved board (a pre-0353 session adopted into
    // the shelf): there is nothing to "adopt into", so the bridge's board is
    // built fresh rather than merged onto a placeholder.
    var ok = force ? applyOnlineState(data.state || data) : adoptOnline(data.state || data);
    if (!ok) return false;
    if (data.ply) s.ply = data.ply;
    saveOnlineSession();
    ui.locked = S.turn !== s.side;
    ui.activeId = ui.activeId || null;
    shelfStoreCurrent();
    render();
    onlineStatus("Online game " + s.id + " \u2014 you play " + SIDE_NAME[s.side] + ".", "ok");
    return true;
  } catch (e) {
    onlineStatus("Showing the last known board \u2014 couldn't reach the bridge.", "err");
    return false;
  }
}
// Turn badges on parked online games go stale while they sit. Refresh them when
// the shelf is opened, capped and fire-and-forget: no background polling storm,
// and a bridge that is down just leaves its last known badge in place.
function shelfRefreshOnline() {
  var rec = shelfRead();
  var parked = rec.games.filter(function (g) { return g.kind === "online" && g.online; }).slice(0, 4);
  parked.forEach(function (g) {
    var url = g.online.base + "/friends/" + encodeURIComponent(g.online.id);
    fetchWithTimeout(url, { method: "GET", headers: { "X-Seat-Token": g.online.token || "" } }, 8000).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      if (!data) return;
      var r2 = shelfRead(), g2 = shelfFind(r2, g.id);
      if (!g2 || !g2.online) return;
      var changed = false;
      if (data.ply && (data.ply | 0) !== (g2.ply | 0)) { g2.ply = data.ply | 0; g2.online.ply = data.ply | 0; changed = true; }
      var turn = (data.state && data.state.turn) || data.side_to_move;
      if ((turn === "nord" || turn === "ember") && turn !== g2.turn) { g2.turn = turn; changed = true; }
      if (changed) { shelfWrite(r2); renderShelf(); }
    }).catch(function () { /* keep the last known badge */ });
  });
}
// First load after 0353: the one save and the one online session today become
// shelf entries. Nothing in progress is lost; a legacy save's mode was never
// recorded, so it is labelled honestly as a saved game.
function shelfMigrate() {
  var rec = shelfRead();
  if (rec.games.length) return false;
  var made = false;
  var raw = storageGet(SAVE_KEY);
  var st = null;
  if (raw) { try { st = decodeState(raw); } catch (e) { st = null; } }
  if (st && st.tiles && !st.winner) {
    rec.games.push({
      id: shelfNewId(), kind: "local", mode: storageGet(MODE_KEY) || "computer",
      side: "nord", diff: botDifficulty(), ply: st.ply | 0, turn: st.turn,
      updated: Date.now(), state: raw, junoGameId: null, online: null,
      label: storageGet(MODE_KEY) ? null : "Saved game"
    });
    made = true;
  }
  var onl = loadOnlineSession();
  if (onl) {
    rec.games.push({
      id: shelfNewId(), kind: "online", mode: "friend", side: onl.side,
      ply: (onl.ply | 0) || 1, turn: (st && st.tiles) ? st.turn : onl.side,
      updated: Date.now() + 1, state: (st && st.tiles && !st.winner) ? raw : null,
      junoGameId: null,
      online: { base: onl.base, id: onl.id, token: onl.token, side: onl.side, ply: (onl.ply | 0) || 1 }
    });
    made = true;
  }
  if (made) shelfWrite(rec);
  return made;
}

