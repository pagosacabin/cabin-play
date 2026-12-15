"use strict";
/* ============ Engine: tech tree ============ */
function hasTech(side, tech) { return !!(S.techs && S.techs[side] && S.techs[side].indexOf(tech) >= 0); }
function techsOf(side) {
  return (S.techs && S.techs[side]) ? S.techs[side].slice() : [];
}
// Research (0297): allowed at any point in your own turn, before you end it --
// moving or building first no longer locks it out. Still at most one per turn,
// still paid at once, still only on your own turn and never after the game ends.
function canResearch(side, tech) {
  if (!S || S.winner || S.turn !== side) return false;
  if (!TECHS[tech] || hasTech(side, tech)) return false;
  // 0335: Cartography is a capital-fog tech. With fog off the capitals are
  // face-up, so there is no map to buy and the card is not offered.
  if (tech === "cartography" && !capsFogInPlay()) return false;
  if (S.researchedPly[side] === S.ply) return false;
  return S.gold[side] >= TECHS[tech].cost;
}
function researchBlockedReason(side) {
  if (!S || S.winner) return "game over";
  if (S.turn !== side) return "not your turn";
  if (S.researchedPly[side] === S.ply) return "one tech per turn";
  return "";
}
function doResearch(side, tech) {
  if (!canResearch(side, tech)) return false;
  var cost = TECHS[tech].cost;
  S.gold[side] -= cost;
  S.techs[side].push(tech);
  S.researchedPly[side] = S.ply;
  // 0335: the map's effect is immediate and permanent -- the reveal sets are
  // what every reader already consults, so the bought knowledge survives every
  // later revealFor pass (which keeps the union).
  if (tech === "cartography") revealFixedFor(side);
  logLine("tech", SIDE_NAME[side] + " researches " + TECHS[tech].name + " (−" + cost + " gold) — " + TECHS[tech].blurb + ".");
  flavorLine("tech", side);
  return true;
}
function canBuildAt(t, side) {
  if (!t || t.owner !== side) return false;
  if (t.terrain !== "capital" && t.terrain !== "town") return false;
  if (t.acquiredPly >= S.ply) return false; // captured this turn
  return true;
}
function buildSites(side) {
  var out = [];
  for (var id in S.tiles) if (canBuildAt(S.tiles[id], side)) out.push(id);
  return out.sort();
}

function logLine(kind, text) {
  S.log.unshift({ ply: S.ply, side: S.turn, kind: kind, text: text });
  if (S.log.length > 140) S.log.length = 140;
}

/* ============ Engine: build ============ */
function doBuild(side, id, count) {
  var t = S.tiles[id];
  if (!canBuildAt(t, side)) return 0;
  var n = Math.min(count, Math.floor(S.gold[side] / ARMY_COST));
  if (n <= 0) return 0;
  S.gold[side] -= n * ARMY_COST;
  t.armies += n; t.immobile += n; // newly built can't move this turn
  logLine("build", SIDE_NAME[side] + " builds " + n + (n === 1 ? " army" : " armies") + " at " + label(id) + " (−" + (n * ARMY_COST) + " gold).");
  return n;
}

/* ============ Engine: move / attack ============ */
function label(id) {
  var t = S.tiles[id];
  return t.name ? id + " " + t.name : id;
}
function emptyTileOwnership(t) {
  // Sticky territory: once a tile is taken it stays yours — even with no
  // armies on it — until an enemy moves in and takes it. Emptying a tile
  // (moving off it, or a stack being wiped out) never clears its owner.
  if (t.armies <= 0) t.immobile = 0;
}

/* ============ Engine: assaults (combat in rounds) ============ */
// Each round: attacker rolls combined armies + 1d6, defender rolls
// armies + 1d6 (+1 on hills). Higher total wins the round, ties hold for
// the defender. The loser loses 1 army plus 1 more per 3 points of
// margin; the winner loses nothing. Rounds repeat until the defenders
// are wiped out or the attacker breaks off. The assault is the stack's
// one action for the turn — every stack that fights is spent.
function assaultLoss(margin) { return 1 + Math.floor(margin / 3); }

function makeAssault(side, fromId, toId, count, supportIds) {
  var from = S.tiles[fromId];
  if (!from || from.owner !== side) return null;
  var main = Math.min(count, movable(from));
  if (main <= 0) return null;
  var parts = [{ id: fromId, sent: main, left: main }];
  (supportIds || []).forEach(function (sid) {
    if (sid === fromId) return;
    var st = S.tiles[sid];
    if (st && st.owner === side && neighbors(sid).indexOf(toId) >= 0) {
      var c = movable(st);
      if (c > 0) parts.push({ id: sid, sent: c, left: c });
    }
  });
  return { side: side, from: fromId, to: toId, parts: parts, round: 0 };
}
function assaultAtk(a) {
  var n = 0;
  a.parts.forEach(function (p) { n += p.left; });
  return n;
}
function assaultRound(a) {
  var to = S.tiles[a.to];
  var atkArmies = assaultAtk(a);
  var defArmies = defenseOf(to);
  var aRoll = d6(), dRoll = d6();
  var hillBonus = to.terrain === "hills" ? 1 : 0;
  var forestBonus = to.terrain === "forest" ? 1 : 0;
  // Relic bonuses: +2 to the attacker if any stack in the assault fights
  // from a tile holding an attack relic; +2 to the defender if the target
  // tile holds a defense relic. Holding is ownership — lose the tile,
  // lose the bonus.
  var atkBonus = 0;
  a.parts.forEach(function (p) {
    var pt = S.tiles[p.id];
    if (pt && pt.treasure && pt.treasure.kind === "relic" && pt.treasure.bonus === "attack" && pt.owner === a.side) atkBonus = 2;
  });
  var defBonus = (to.treasure && to.treasure.kind === "relic" && to.treasure.bonus === "defense" && to.owner && to.owner !== a.side) ? 2 : 0;
  // Tech bonuses (v1.1): Smithing +1 to the attacker, Fortification +1 to the
  // defender. They add to relic bonuses -- relic +2 and Smithing +1 is +3.
  var atkTech = hasTech(a.side, "smithing") ? 1 : 0;
  var defTech = (to.owner && to.owner !== a.side && to.owner !== "neutral" && hasTech(to.owner, "fortification")) ? 1 : 0;
  var atkSiege = siegeBonus(a.side, to);
  var atkTotal = atkArmies + aRoll + atkBonus + atkTech + atkSiege;
  var defTotal = defArmies + dRoll + hillBonus + forestBonus + defBonus + defTech;
  var defName = to.barbarians > 0 ? "the barbarians" : to.owner === "neutral" ? "the militia" : SIDE_NAME[to.owner];
  var supIds = a.parts.slice(1).map(function (p) { return p.id; });
  a.round += 1;
  var head = SIDE_NAME[a.side] + " assaults " + label(a.to) + " (" + defName + ", " + defArmies + ") from " + a.from +
    (supIds.length ? " with support from " + supIds.join(", ") : "") +
    " — round " + a.round + ": " + atkArmies + " + " + dieFace(aRoll) + (atkBonus ? " + 2 relic" : "") + (atkTech ? " + 1 tech" : "") + (atkSiege ? " + 2 siege" : "") + " = " + atkTotal + " vs " + defArmies + " + " + dieFace(dRoll) +
    (hillBonus ? " + 1 hills" : "") + (forestBonus ? " + 1 cover" : "") + (defBonus ? " + 2 relic" : "") + (defTech ? " + 1 tech" : "") + " = " + defTotal + ".";
  if (atkTotal > defTotal) {
    var margin = atkTotal - defTotal;
    var defLoss = Math.min(defArmies, assaultLoss(margin));
    applyDefenseLoss(to, defLoss);
    var defLeft = defenseOf(to);
    if (defLeft <= 0) {
      logLine("battle", head + " Won by " + margin + " — " + defName + " loses " + defLoss + " and is wiped out!");
      return "captured";
    }
    logLine("battle", head + " Won by " + margin + " — " + defName + " loses " + defLoss + " but holds " + a.to + " with " + defLeft + " left.");
    return "ongoing";
  }
  // Defender holds (ties included). Losses come off the main stack
  // first, then the supporting stacks.
  var margin2 = defTotal - atkTotal;
  var atkLoss = Math.min(atkArmies, assaultLoss(margin2));
  var rem = atkLoss;
  a.parts.forEach(function (p) {
    if (rem <= 0) return;
    var take = Math.min(p.left, rem);
    p.left -= take; rem -= take;
    S.tiles[p.id].armies -= take;
  });
  if (assaultAtk(a) <= 0) {
    logLine("battle", head + " Held — the assault force loses " + atkLoss + " and is destroyed.");
    return "wiped";
  }
  logLine("battle", head + " Held — attacker loses " + atkLoss + (atkLoss === 1 ? " army" : " armies") + ".");
  return "ongoing";
}
function finishAssault(a, captured) {
  var to = S.tiles[a.to];
  if (captured) {
    // Only the main stack advances — unless it was wiped out on the way
    // in, in which case the surviving support armies take the tile.
    var main = a.parts[0];
    var adv = main.left > 0 ? main.left : assaultAtk(a);
    var need = adv;
    var sources = main.left > 0 ? [main] : a.parts;
    sources.forEach(function (p) {
      if (need <= 0) return;
      var take = Math.min(p.left, need);
      if (take <= 0) return;
      var t = S.tiles[p.id];
      t.armies -= take;
      clampStack(t); // 0344: the loss can take this stack under its spent count
      emptyTileOwnership(t);
      p.left -= take; need -= take;
    });
    a.parts.forEach(function (p) {
      // 0433: only the portion that actually attacked is spent. `sent` was the
      // slice that marched; the armies left on the origin tile never fought and
      // keep their move (Stephen, Dec 15: split-attack 6 from 20 -> the 6 are
      // spent, the 14 can still move or split-move this turn).
      var left = p.left; p.left = 0;
      var t = S.tiles[p.id];
      if (left > 0) spendPortion(t, left);
      clampStack(t);
      emptyTileOwnership(t);
    });
    var wasCamp = !!to.camp;
    // The armies that took the tile have just moved, so they arrive spent.
    to.owner = a.side; to.armies = adv; to.immobile = 0; to.spent = adv;
    to.acquiredPly = S.ply; to.militia = 0;
    to.barbarians = 0; to.camp = false; // a cleared camp is an ordinary plain
    if (wasCamp) logLine("barbarians", SIDE_NAME[a.side] + " clears a barbarian camp at " + a.to + " — it is an ordinary plain now.");
    logLine("battle", SIDE_NAME[a.side] + " takes " + label(a.to) + " with " + adv + (adv === 1 ? " army" : " armies") + "!");
    flavorLine("combatWin", a.side);
    claimTreasure(a.side, a.to);
    if (to.terrain === "capital" && to.capitalSide !== a.side) {
      S.winner = a.side;
      logLine("win", SIDE_NAME[a.side] + " occupies " + to.name + " and wins the game!");
      // 0340: a won online game must still reach the opponent's phone.
      if (typeof onlineAfterWin === "function") onlineAfterWin();
    }
    // 0367 Part A: the panel-driven path (beginAssault -> continueAssault -> here)
    // never refreshed the attacker's fog, so the neighbours of a tile taken through
    // the attack panel stayed face-down. The engine path already calls revealFor in
    // moveStack(); this is the choke point every assault shares, so the call lives
    // here and the engine's extra call is a harmless union.
    revealFor(a.side);
    return;
  }
  // Assault over, tile held: only the survivors of the attacking portion are
  // spent (0433 -- the unsent remainder keeps its move).
  a.parts.forEach(function (p) {
    var left = p.left; p.left = 0;
    var t = S.tiles[p.id];
    if (left > 0) spendPortion(t, left);
    clampStack(t);
    emptyTileOwnership(t);
  });
  flavorLine("combatHold", a.side);
  revealFor(a.side); // 0367 Part A: same choke point as the capture branch above.
}
// A full assault with no one to ask between rounds (computer opponent,
// agent plan): press on while the assault force still outnumbers the
// defenders, then break off rather than fight a losing assault to the
// last army.
function runFullAssault(side, fromId, toId, count, supportIds) {
  var a = makeAssault(side, fromId, toId, count, supportIds);
  if (!a) return false;
  while (true) {
    var res = assaultRound(a);
    if (res !== "ongoing") { finishAssault(a, res === "captured"); return true; }
    if (assaultAtk(a) <= defenseOf(S.tiles[toId])) {
      logLine("battle", SIDE_NAME[side] + " breaks off the assault on " + label(toId) + " — " + defenseOf(S.tiles[toId]) + " defenders still hold it.");
      finishAssault(a, false);
      return true;
    }
  }
}

function doMove(side, fromId, toId, count, supportId) {
  var from = S.tiles[fromId], to = S.tiles[toId];
  if (!from || !to || S.winner) return false;
  if (from.owner !== side) return false;
  var dests = moveDestinations(fromId, side);
  if (!dests[toId]) return false;
  if (dests[toId] > 1 && supportId) return false; // no pincer on a two-tile move
  count = Math.min(count, movable(from));
  if (count <= 0) return false;

  var support = null, supportCount = 0;
  if (supportId && supportId !== fromId) {
    var st = S.tiles[supportId];
    if (st && st.owner === side && neighbors(supportId).indexOf(toId) >= 0) {
      support = st; supportCount = movable(st);
      if (supportCount <= 0) { support = null; supportCount = 0; }
    }
  }

  var isAttack = isAttackTarget(to, side);

  if (!isAttack) {
    // Plain move: empty, own, or a stronghold with no garrison.
    from.armies -= count;
    from.immobile = Math.min(from.immobile, from.armies);
    from.spent = Math.min(from.spent || 0, from.armies); // only the movers are spent
    emptyTileOwnership(from);
    var took = to.owner !== side;
    to.owner = side; to.armies += count;
    // The arrivals are spent; the tile's earlier armies keep their own count,
    // so a merge cannot give an army a second move.
    to.spent = Math.min(to.armies, (to.spent || 0) + count);
    to.immobile = Math.min(to.immobile || 0, to.armies - to.spent);
    if (took) to.acquiredPly = S.ply;
    logLine("move", SIDE_NAME[side] + " moves " + count + " from " + fromId + " to " + label(toId) + (took ? " — claimed!" : "."));
    if (took) claimTreasure(side, toId);
    revealFor(side);
    if (to.terrain === "capital" && to.capitalSide !== side) {
      S.winner = side;
      logLine("win", SIDE_NAME[side] + " occupies " + to.name + " and wins the game!");
      // 0340: a won online game must still reach the opponent's phone.
      if (typeof onlineAfterWin === "function") onlineAfterWin();
    }
    return true;
  }

  /* --- Combat: an assault fought in rounds --- */
  // finishAssault() marks every stack that fought as spent (attacker, any
  // support that joined, and on a capture the tile the survivors took).
  var won = runFullAssault(side, fromId, toId, count, support ? [supportId] : []);
  revealFor(side);
  return won;
}

/* ============ Turn flow ============ */
function endPly() {
  var side = S.turn;
  var inc = incomeFor(side);
  S.gold[side] += inc;
  logLine("income", SIDE_NAME[side] + " collects <span class='gold'>+" + inc + " gold</span> income (now " + S.gold[side] + ").");
  // Barbarians move after the player's turn ends, before the next side acts.
  barbarianPhase();
  S.turn = other(side);
  S.ply += 1;
  growTownsIfDue();
  // The incoming side's armies are all fresh.
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.owner === S.turn) { t.immobile = 0; t.spent = 0; }
  }
  revealFor(S.turn);
  flavorLine("turn", S.turn);
  ui.sel = null; ui.pendingAttack = null;
}

/* ============ Barbarians (v1.1) ============ */
// After each player's turn every REVEALED barbarian stack steps one tile
// toward the nearest player stack or town (ties to the lower tile name) and
// assaults whatever it lands on. Camps stay put in the fog until revealed.
function barbarianTargets() {
  var out = [];
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === "capital") return;
    if (t.owner && t.owner !== "neutral" && t.armies > 0) { out.push(id); return; }
    if (t.terrain === "town") out.push(id);
  });
  return out;
}
function nearestBarbarianTarget(fromId, targets) {
  var best = null, bestD = Infinity;
  targets.forEach(function (id) {
    var d = manhattan(fromId, id);
    // Nearest first; an equal distance goes to the lower tile name.
    if (d < bestD || (d === bestD && id < best)) { bestD = d; best = id; }
  });
  return best;
}
function barbarianStep(fromId, targetId) {
  var best = null, bestD = manhattan(fromId, targetId);
  neighbors(fromId).forEach(function (n) {
    var nt = S.tiles[n];
    if (!nt || nt.terrain === "capital") return;
    var d = manhattan(n, targetId);
    if (d < bestD || (d === bestD && best === null && false)) { bestD = d; best = n; }
  });
  // Tie between two equally near steps goes to the lower tile name.
  if (best) {
    var tied = neighbors(fromId).filter(function (n) {
      var nt = S.tiles[n];
      return nt && nt.terrain !== "capital" && manhattan(n, targetId) === bestD;
    }).sort();
    if (tied.length) best = tied[0];
  }
  return best;
}
function barbarianPhase() {
  // 0331: a fog-OFF 7x7 game has no fog object but still has barbarians, so the
  // v1.0 test has to be the switch, not the presence of `fog`.
  if (!S.fog && S.fogOn !== false) return; // v1.0 games have no barbarians
  var moved = 0;
  Object.keys(S.tiles).sort().forEach(function (id) {
    var t = S.tiles[id];
    if (!t || t.barbarians <= 0) return;
    if (!isRevealed("nord", id) && !isRevealed("ember", id)) return; // still hidden
    var targets = barbarianTargets();
    if (!targets.length) return;
    var goal = nearestBarbarianTarget(id, targets);
    var step = goal ? barbarianStep(id, goal) : null;
    if (!step) return;
    var dst = S.tiles[step];
    if (dst.barbarians > 0) return; // barbarian stacks do not fight each other
    if (isAttackTarget(dst, null)) {
      barbarianAssault(id, step);
      moved++;
      return;
    }
    var count = t.barbarians;
    t.barbarians = 0; t.camp = false;
    dst.barbarians = count; dst.camp = false;
    dst.owner = null; dst.armies = 0; dst.militia = 0;
    clampStack(dst); // 0344: emptied by a march, so nothing is spent there
    logLine("barbarians", "Barbarians march " + id + " → " + step + " (" + count + " armies).");
    moved++;
  });
  return moved;
}
// Barbarians as the attacker, round by round, under the normal assault rules.
function barbarianAssault(fromId, toId) {
  var src = S.tiles[fromId], to = S.tiles[toId];
  var atk = src.barbarians, def = defenseOf(to);
  var defTech = (to.owner && to.owner !== "neutral" && hasTech(to.owner, "fortification")) ? 1 : 0;
  var defBonus = (to.treasure && to.treasure.kind === "relic" && to.treasure.bonus === "defense" && to.owner && to.owner !== "neutral") ? 2 : 0;
  var hill = to.terrain === "hills" ? 1 : 0;
  var forest = to.terrain === "forest" ? 1 : 0;
  logLine("barbarians", "Barbarians assault " + label(toId) + " with " + atk + " armies (" + def + " defenders).");
  while (true) {
    var aRoll = d6(), dRoll = d6();
    var atkTotal = atk + aRoll, defTotal = def + dRoll + hill + forest + defBonus + defTech;
    if (atkTotal > defTotal) {
      var loss = Math.min(def, assaultLoss(atkTotal - defTotal));
      if (to.barbarians > 0) to.barbarians = Math.max(0, to.barbarians - loss);
      else if (to.terrain === "town" && to.militia > 0) { to.militia = Math.max(0, to.militia - loss); if (to.owner === "neutral") to.armies = to.militia; }
      else to.armies = Math.max(0, to.armies - loss);
      // 0344: this is the loss that used to leave spent > armies -- the
      // barbarian phase runs inside endPly(), after the player's stacks were
      // marked spent and after endPly() stopped resetting them.
      clampStack(to);
      def = defenseOf(to);
      if (def <= 0) break;
    } else {
      atk = Math.max(0, atk - assaultLoss(defTotal - atkTotal));
      if (atk <= 0) break;
    }
    if (atk <= def) break;
  }
  src.barbarians = atk;
  if (atk === 0) src.camp = false;
  if (def <= 0 && atk > 0) {
    to.owner = null; to.armies = 0; to.militia = 0;
    clampStack(to); // 0344: no stack is left to be spent or immobile
    to.barbarians = atk; to.camp = false;
    src.barbarians = 0; src.camp = false;
    logLine("barbarians", "Barbarians take " + label(toId) + " with " + atk + " armies" + (to.terrain === "town" ? " — the town pays no income until it is retaken." : "."));
  } else {
    logLine("barbarians", "The defenders hold " + label(toId) + " — " + atk + " barbarians left.");
  }
}

/* 0352: friend play is one player per device -- there is no pass-and-play and no
   swap-the-phone step, so the rendered view is pinned to the side THIS device
   plays. Following S.turn (as this did) mirrored the opponent's world after End
   turn: their fog, their revealed tiles, their capital. Everything visual --
   fog (renderBoard), the tech bar (renderTech), tap inspection (onTileTap) --
   routes through here, so pinning it here fixes them all at once. Input gating
   is separate (isHumanTurn) and was already correct. */
var LOCAL_SIDE_KEY = "pc-localside-v1";
function humanSide() {
  if (ui.mode !== "friend") return "nord";
  // Online: the session records which side this device plays.
  if (ui.online && (ui.online.side === "nord" || ui.online.side === "ember")) return ui.online.side;
  if (ui.localSide === "nord" || ui.localSide === "ember") return ui.localSide;
  // A save from before 0352 carries no pinned side: keep its old behaviour
  // (view follows the turn) until the next code load pins it.
  return S.turn;
}
function setLocalSide(side) {
  ui.localSide = side === "ember" ? "ember" : "nord";
  saveLocalSide();
}
// The pinned side is saved beside the game, never inside the share code: the
// opponent's phone must pin from its own decode, not from ours.
function saveLocalSide() {
  if (!S) return false;
  if (!ui.localSide) { storageRemove(LOCAL_SIDE_KEY); return true; }
  // ply + the capitals pair identify the game the side belongs to, so a stale
  // record from an earlier game cannot pin a new one.
  var cap = (S.layout && S.layout.capitals) ? S.layout.capitals : null;
  return storageSet(LOCAL_SIDE_KEY, JSON.stringify({ side: ui.localSide, ply: S.ply | 0, cap: cap }));
}
function loadLocalSide(st) {
  var rec;
  try { rec = JSON.parse(storageGet(LOCAL_SIDE_KEY) || "null"); } catch (e) { return null; }
  if (!rec || (rec.side !== "nord" && rec.side !== "ember")) return null;
  if (!st || (rec.ply | 0) !== (st.ply | 0)) return null;
  var cap = (st.layout && st.layout.capitals) ? st.layout.capitals : null;
  if (JSON.stringify(rec.cap || null) !== JSON.stringify(cap || null)) return null;
  return rec.side;
}
// The local seat's win/lose, or null when the side is not known (a legacy save,
// or a friend game before a code is loaded). Endgame copy keys off this only for
// the win/lose dressing; the banner always names the actual winner.
function localSeatWon() {
  if (ui.mode !== "friend") return S.winner === "nord";
  var side = (ui.online && ui.online.side) || ui.localSide || null;
  return side ? S.winner === side : null;
}
function isHumanTurn() {
  if (S.winner) return false;
  // 0340: an online friend game has one human per side, so the board is only
  // live for the side to move -- the code flow keeps its old swap-the-code rule.
  if (ui.mode === "friend") return !ui.locked && (!ui.online || S.turn === ui.online.side);
  return S.turn === "nord" && !ui.busy && !ui.locked;
}
