"use strict";
/* ============ Agent endpoint opponent ============ */
function legalSummary(side, view) {
  var builds = buildSites(side).map(function (id) {
    return { tile: id, max: Math.floor(S.gold[side] / ARMY_COST) };
  });
  var moves = [];
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.owner !== side || movable(t) <= 0) return;
    var dests = view ? moveDestinationsView(id, side) : moveDestinations(id, side);
    Object.keys(dests).forEach(function (n) {
      // 0319: in view mode only a revealed tile may advertise a fight.
      var attack = view ? (isRevealed(side, n) && isAttackTarget(S.tiles[n], side)) : isAttackTarget(S.tiles[n], side);
      moves.push({ from: id, to: n, distance: dests[n], maxArmies: movable(t), attack: attack });
    });
  });
  var research = TECH_ORDER.filter(function (tech) { return canResearch(side, tech); }).map(function (tech) {
    return { tech: tech, cost: TECHS[tech].cost };
  });
  return { builds: builds, moves: moves, research: research };
}
// 0319 fog honesty: `mask` builds the tile as ONE SIDE sees it -- what the map
// draws for that side. A tile the side has not revealed keeps its face-up facts
// (terrain and name) but carries no hidden contents (treasure, camp, barbarians)
// and no enemy stack or army numbers; every tile the side owns, and every
// revealed tile, travels complete. Without `mask` this is byte-for-byte the
// payload the Juno bridge has always received: the bridge is the referee, needs
// the true state to adjudicate, and masks server-side (proof_bridge_fog).
function viewTile(side, id, t) {
  // 0344: a masked view must obey the same invariants as the true payload.
  clampStack(t);
  var full = { terrain: t.terrain, name: t.name, owner: t.owner, armies: t.armies, militia: t.militia || 0, immobile: t.immobile || 0, spent: t.spent || 0, defenders: defenseOf(t), ready: movable(t), treasure: t.treasure ? { kind: t.treasure.kind, bonus: t.treasure.bonus } : null, camp: !!t.camp, barbarians: t.barbarians || 0 };
  if (t.owner === side || isRevealed(side, id)) return full;
  // 0335: a Cartography map shows the FIXED feature and nothing that moves --
  // no stack, no militia, no barbarian count. A map, not spies.
  if (isMapped(side, id)) {
    return { terrain: t.terrain, name: t.name, owner: t.terrain === "capital" ? t.owner : null, armies: 0, militia: 0, immobile: 0, spent: 0, defenders: 0, ready: 0, treasure: t.treasure ? { kind: t.treasure.kind, bonus: t.treasure.bonus } : null, camp: !!t.camp, barbarians: 0, mapped: true };
  }
  return { terrain: t.terrain, name: t.name, owner: null, armies: 0, militia: 0, immobile: 0, spent: 0, defenders: 0, ready: 0, treasure: null, camp: false, barbarians: 0, unrevealed: true };
}
function statePayload(side, opts) {
  var mask = !!(opts && opts.mask);
  var tiles = {};
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    // 0344 belt-and-braces: every loss site clamps, and this repairs any tile
    // that reached a send without one -- the count is only ever reduced here,
    // to what the tile's armies can support, so a valid position is unchanged.
    clampStack(t);
    tiles[id] = mask ? viewTile(side, id, t) : { terrain: t.terrain, name: t.name, owner: t.owner, armies: t.armies, militia: t.militia || 0, immobile: t.immobile || 0, spent: t.spent || 0, defenders: defenseOf(t), ready: movable(t), treasure: t.treasure ? { kind: t.treasure.kind, bonus: t.treasure.bonus } : null, camp: !!t.camp, barbarians: t.barbarians || 0 };
  });
  return {
    game: "pocket-conquest",
    version: VERSION,
    you: side,
    turn: Math.ceil(S.ply / 2),
    gold: { nord: S.gold.nord, ember: S.gold.ember },
    techs: { nord: techsOf("nord"), ember: techsOf("ember") },
    fog: S.fog ? { nord: S.fog.nord.slice(), ember: S.fog.ember.slice() } : null,
    // 0331: the switch travels with the payload. With fog off the page sends
    // `fog: null`, which the bridge already reads as "no fog" (every tile
    // revealed, view_for returns the full position) -- so the bridge needs no
    // change and no new endpoint, and `fogOn` is there for anything reading the
    // payload directly.
    fogOn: S.fogOn !== false,
    board: tiles,
    legal: legalSummary(side, mask),
    rules: "Nordhold moves first; in the 7x7 game Emberhold starts with 4 armies to Nordhold's 3 as the second player's compensation. Army costs 5 gold, built at your capital or a town you own. Stacks move 1 tile orthogonally per turn (2 with the Logistics tech; a stack that moves 2 tiles cannot attack). Combat is an assault fought in rounds: attacker rolls combined armies + 1d6 (+1 Smithing; +2 Siege when the target is a town or a capital) vs defender armies + 1d6 (+1 defender on hills, +1 with the Fortification tech); higher total wins the round, ties to the defender; the loser loses 1 army plus 1 more per 3 points of margin, the winner loses none; rounds repeat until the defenders hit 0 or the attacker breaks off (an assault from a plan presses on while it outnumbers the defenders, then breaks off); a support stack joins the assault and is spent for the turn; a tile falls only at 0 defenders. Tech tree (flat, no prerequisites, at most one research per turn at any point in your turn before you end it — after moving or building is fine — cost paid at once): smithing 10g (+1 your assault rounds), fortification 10g (+1 your defense rounds), logistics 15g (move 2 tiles), banking 15g (each town you own pays 5 instead of 4), siege 10g (+2 attacking a town or capital only), cartography 10g (fog-on games only: reveal the foe capital and all fixed terrain). Tech bonuses add to relic bonuses. Treasures: 3-4 plain tiles carry a treasure (2-3 in the 6x5 game), at least 2 spaces from any capital or town, as a field {kind: gold|armies|relic, bonus: attack|defense|null}; moving onto one claims it — gold pays +10 gold, armies adds 3 armies to the claiming stack, and both then clear the field; a relic keeps its field, its owner is the holder, and it gives +2 — an attack relic to assault rolls launched from that tile, a defense relic to rolls defending that tile. Income at end of your turn: capital 5, town 4, other tile 2; with Banking each town you own pays 5 instead of 4. Fog of war (v1.1): towns, treasures and barbarian camps start face-down and capitals, hills and plains are visible; a tile flips and stays revealed when a stack of yours stands on it or moves adjacent to it, and both capitals' neighbours start revealed. The board you are given shows '?' on tiles you have not revealed, and you must not plan on their contents. If the game was created with the fog switch off, the whole field is face-up for both sides and the fog rules above do not apply. Barbarians (v1.1): three hidden camps hold 2 barbarian armies each; after each player's turn every revealed barbarian stack steps 1 tile toward the nearest player stack or town (ties to the lower tile name) and attacks it as the attacker under the assault rules if it lands there; barbarians never enter a capital; a camp whose stack is destroyed becomes an ordinary plain; barbarians that beat a town's militia occupy it and it pays no income until a stack destroys them. An occupied town has 0 militia and does not regrow until the barbarians are destroyed; if militia and barbarians are ever both present, an attacker must clear both groups to take the town. Win by occupying the enemy capital (" + capitalOf(other(side)) + "). Reply with JSON: {research:[tech], builds:[{tile,count}], moves:[{from,to,count,support?}]}."  };
}
function applyPlan(side, plan) {
  var applied = 0;
  if (!plan || typeof plan !== "object") return 0;
  (plan.research || []).forEach(function (tech) {
    if (typeof tech === "string" && doResearch(side, tech.toLowerCase())) applied++;
  });
  (plan.builds || []).forEach(function (b) {
    if (b && typeof b.tile === "string" && S.tiles[b.tile.toUpperCase()]) {
      applied += doBuild(side, b.tile.toUpperCase(), Math.max(0, parseInt(b.count, 10) || 0));
    }
  });
  (plan.moves || []).forEach(function (m) {
    if (!m || typeof m.from !== "string" || typeof m.to !== "string") return;
    var f = m.from.toUpperCase(), t = m.to.toUpperCase();
    if (!S.tiles[f] || !S.tiles[t]) return;
    var sup = typeof m.support === "string" ? m.support.toUpperCase() : null;
    if (doMove(side, f, t, Math.max(0, parseInt(m.count, 10) || 0), sup)) applied++;
  });
  return applied;
}
function fetchWithTimeout(url, opts, ms) {
  var ctl = new AbortController();
  var timer = setTimeout(function () { ctl.abort(); }, ms);
  opts = opts || {}; opts.signal = ctl.signal;
  return fetch(url, opts).finally(function () { clearTimeout(timer); });
}

async function runAgentTurn() {
  var url = $("agentUrl").value.trim();
  ui.busy = true; render();
  var applied = 0, note = "";
  if (url) {
    try {
      var res = await fetchWithTimeout(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // 0319: the direct endpoint gets Ember's fog view, not the true state.
        body: JSON.stringify(statePayload("ember", { mask: true }))
      }, 30000);
      if (!res.ok) throw new Error("HTTP " + res.status);
      var plan = await res.json();
      applied = applyPlan("ember", plan);
      if (!applied) note = "Agent endpoint replied but no legal actions — built-in computer played instead.";
    } catch (err) {
      note = "Agent endpoint unreachable (" + (err && err.name === "AbortError" ? "timed out after 30s" : "request failed") + ") — built-in computer played instead.";
    }
  } else {
    note = "No agent endpoint set — built-in computer played Ember's turn.";
  }
  if (!applied) { aiTakeTurn(); }
  if (note) logLine("note", note);
  render();
  await sleep(300);
  if (!S.winner) endPly();
  ui.busy = false; render();
}

