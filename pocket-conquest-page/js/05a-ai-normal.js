"use strict";
/* ============ Built-in computer opponent (Ember) ============ */
function sleep(ms) { return new Promise(function (res) { setTimeout(res, ms); }); }

// 0320: the difficulty a bot turn plays at. `level` is for the proof harness and
// the bot-vs-bot separation run; a live turn reads the persisted setting at the
// start of the turn, so a mid-game change lands on the bot's next move.
function aiTakeTurn(side, level, archetype) {
  side = side || "ember";
  var lv = level || botDifficulty();
  var foe = other(side);
  if (lv === "noob") return aiNoobTurn(side, foe);
  // 0326: `archetype` is the proof hook -- it forces a profile without touching
  // the draw that a live game carries on its own state.
  if (lv === "advanced") return aiAdvancedTurn(side, foe, archetype);
  return aiNormalTurn(side, foe);
}
// 0385: Normal is the DRIVEN commander; this body is the pre-0385 commander kept
// byte-for-byte as the competence benchmark's control seat. `NORMAL_LEGACY[side]`
// makes one seat play the old bot in the same build (mirror harness only; the UI
// never sets it), the same proof hook 0362/0359 use for Advanced.
var NORMAL_LEGACY = {};
function aiNormalTurn(side, foe) {
  if (NORMAL_LEGACY[side] === true) return aiNormalTurnLegacy(side, foe);
  return aiNormalDrivenTurn(side, foe);
}
// The pre-0385 commander exactly as it played before 0320 -- the regression
// baseline. Nothing in 0385 may edit this function; the drives live below it.
function aiNormalTurnLegacy(side, foe) {
  // Research first (still one per turn, now legal any time in the turn): prefer
  // the tech that pays. 0335: Cartography joins the list, but canResearch keeps
  // it un-offered with fog off, so the fog-off turn is unchanged.
  ["banking", "logistics", "smithing", "fortification", "cartography"].forEach(function (tech) {
    if (!S.winner && canResearch(side, tech) && S.tiles) doResearch(side, tech);
  });
  // 0335: the foe capital only steers this bot once it is known. `goal` is null
  // while the capital is still face-down; the bot then explores instead.
  var goal = foeCapitalKnown(side);
  // Build: spend down at the stronghold closest to the enemy capital (or closest
  // to the frontier while the capital is unknown).
  var guard = 0;
  while (S.gold[side] >= ARMY_COST && guard++ < 20 && !S.winner) {
    var sites = buildSites(side);
    if (!sites.length) break;
    sites.sort(function (a, b) {
      if (goal) return manhattan(a, goal) - manhattan(b, goal);
      var da = nearestUnseen(side, a), db = nearestUnseen(side, b);
      return (da - db) || (a < b ? -1 : a > b ? 1 : 0);
    });
    if (!doBuild(side, sites[0], 1)) break;
  }
  // Move: strongest stacks first.
  var stacks = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });

  stacks.forEach(function (id) {
    if (S.winner) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    var ns = neighbors(id);
    // Attack when stronger than an adjacent defender (with support if handy).
    var target = null, supportId = null;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (isAttackTarget(nt, side) && isRevealed(side, n)) {
        var help = 0, helpId = null;
        neighbors(n).forEach(function (m) {
          if (m !== id && S.tiles[m].owner === side && movable(S.tiles[m]) > help) { help = movable(S.tiles[m]); helpId = m; }
        });
        if (myCount + help + siegeBonus(side, nt) > defenseOf(nt) && (!target || defenseOf(nt) < defenseOf(S.tiles[target]))) { target = n; supportId = helpId; }
      }
    });
    if (target) { doMove(side, id, target, myCount, supportId); return; }
    // 0335: no known capital -> explore the fog (nearest face-down tile, and
    // prefer the step that lifts more of it). The fog-off path never gets here
    // because foeCapitalKnown returns the capital then.
    if (!goal) {
      var ex = exploreStep(side, id, ns);
      if (ex) doMove(side, id, ex, myCount, null);
      return;
    }
    // Otherwise funnel toward the enemy capital, preferring unclaimed/enemy-free tiles.
    var best = null, bestScore = Infinity;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      // 0319 fog honesty: only a REVEALED defender may be avoided. A face-down
      // neighbour is unknown, so the bot may blunder in and doMove resolves the
      // assault honestly, exactly as it would for a human who guessed wrong.
      if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
      var score = manhattan(n, goal) * 10 + (nt.owner === side ? 3 : 0) + Math.random() * 2;
      if (score < bestScore) { bestScore = score; best = n; }
    });
    if (best && manhattan(best, goal) < manhattan(id, goal) || (best && S.tiles[best].owner !== side && manhattan(best, goal) <= manhattan(id, goal))) {
      doMove(side, id, best, myCount, null);
    }
  });
}

/* ---- 0385 Normal: the four motivation drives ------------------------------
   Stephen's playtest diagnosis: the old commander expands only as a side effect
   of walking toward the enemy capital, and it puts every army it builds into the
   single stronghold nearest that capital. The snowball is the game, so nothing
   here touches income, costs or tier handicaps -- the fix is drive:

     expansion  an unclaimed TOWN is a standing target; the nearest stack walks to
                it and claims it instead of waiting for the funnel to pass by
     spend      gold above the build cost becomes armies; the only legal bank is
                one turn of income held for the next planned tech (declared)
     pressure   a revealed defender is attacked when the assault WINS, towns and
                capitals first -- the same trade rule Advanced uses
     recovery   while behind on income, towns outrank tech; a stronghold a
                revealed stack can take next turn gets an emergency build first

   Every read is fog-honest: only revealed tiles feed a target or a threat, and
   the bot never learns a hidden stack's size (the 0371/0319 line). */
var NRM = {
  expandRange: 7,      // taxicab reach at which an unowned town is worth a detour
  townValue: 9,        // score per point of income a town would add
  keepHome: 1,         // armies left behind on a town when a stack steps off it
  attackMargin: 1,     // attack only with this much more than the defence
  techReserve: true,   // hold <= one turn of income for the next planned tech
  emergency: true,     // build at a stronghold that a revealed stack could take
  behindRatio: 0.8     // income below this fraction of the foe's counts as behind
};
var NRM_TECH_ORDER = ["banking", "logistics", "smithing", "fortification", "cartography"];

// Income a tile would add if this side owned it -- the same values incomeFor uses.
function botTileIncome(t, side) {
  var bank = hasTech(side, "banking") ? 1 : 0;
  if (t.terrain === "capital") return 5;
  if (t.terrain === "town") return 4 + bank;
  return 2;
}
// Owned strongholds (the tiles that can build) with the strongest revealed enemy
// stack next to each, and how far short of holding it stands.
// What actually holds a stronghold: defenseOf() is the ASSAULT-ROUND value (a
// town's militia replaces its armies there), so a threat estimate must add the
// garrison back or a heavily held town reads as permanently threatened and eats
// the whole build budget (0385 review).
function botHold(t) {
  return (t.armies || 0) + (t.terrain === "town" ? (t.militia || 0) : 0);
}
function botThreats(side) {
  var out = [];
  buildSites(side).forEach(function (id) {
    var def = botHold(S.tiles[id]);
    var worst = 0;
    neighbors(id).forEach(function (n) {
      var t = S.tiles[n];
      if (!t || !t.owner || t.owner === side) return;
      if (!isRevealed(side, n)) return;              // fog honesty: unknown is not a threat count
      if (t.armies > worst) worst = t.armies;
    });
    if (worst > def) out.push({ id: id, need: worst - def + 1, enemy: worst });
  });
  return out.sort(function (a, b) { return b.need - a.need; });
}
// Unowned towns this side may legally see, scored by income gained against the
// walk from the nearest movable stack; a town it cannot beat is not a target.
function botExpansionTargets(side) {
  var out = [];
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain !== "town" || t.owner === side) return;
    if (!isRevealed(side, id)) return;
    var best = null, bestForce = 0, bestD = 99;
    Object.keys(S.tiles).forEach(function (sid) {
      var st = S.tiles[sid];
      if (st.owner !== side || movable(st) <= 0) return;
      var d = manhattan(sid, id);
      if (d <= NRM.expandRange && (best === null || d < bestD)) { best = sid; bestD = d; }
      if (d <= 2 && movable(st) > bestForce) bestForce = movable(st);
    });
    if (best === null) return;
    var defense = defenseOf(t);
    var winnable = bestForce + siegeBonus(side, t) >= defense + NRM.attackMargin;
    out.push({ id: id, from: best, dist: bestD, defense: defense, winnable: winnable,
               value: botTileIncome(t, side) * NRM.townValue - bestD * 2 });
  });
  return out.filter(function (x) { return x.winnable; })
            .sort(function (a, b) { return b.value - a.value; });
}
// One army at a time, at the site that matters: a threatened stronghold first
// (emergency), else the site closest to the front town/funnel the bot is heading
// for, preferring towns so the army lands where it can strike next turn.
function botBuildStep(side, foe) {
  var sites = buildSites(side);
  if (!sites.length) return false;
  var threats = botThreats(side);
  var goal = foeCapitalKnown(side);
  var targets = botExpansionTargets(side);
  sites.sort(function (a, b) {
    var ta = null, tb = null;
    threats.forEach(function (th) { if (th.id === a) ta = th; if (th.id === b) tb = th; });
    if (ta || tb) return (ta ? -ta.need : 0) - (tb ? -tb.need : 0);
    var score = function (id) {
      var s = S.tiles[id].terrain === "town" ? 0 : 3;   // towns first: a build there can strike
      var d = goal ? manhattan(id, goal) : nearestUnseen(side, id);
      if (targets.length) d = Math.min(d, manhattan(id, targets[0].id) + 1);
      return s + d;
    };
    return score(a) - score(b);
  });
  return doBuild(side, sites[0], 1) > 0;
}
function aiNormalDrivenTurn(side, foe) {
  if (S.winner) return;
  var income = incomeFor(side), foeIncome = incomeFor(foe);
  var behind = income < foeIncome * NRM.behindRatio;
  var threats = botThreats(side);

  // -- recovery, first: a stronghold a revealed stack can take next turn is
  // garrisoned before anything else is bought (declare: only the shortfall).
  if (NRM.emergency) {
    var guardE = 0;
    while (threats.length && S.gold[side] >= ARMY_COST && guardE++ < 8 && !S.winner) {
      if (!doBuild(side, threats[0].id, 1)) break;
      threats = botThreats(side);
    }
  }

  // -- spend: armies before tech, with at most one turn of income held back for
  // the next planned tech (the pre-change bot drained the bank into armies and
  // never bought Banking; Advanced's measurement found the same lesson).
  var plan = null;
  if (!threats.length) {
    NRM_TECH_ORDER.forEach(function (tech) {
      if (plan || hasTech(side, tech)) return;
      if (tech === "cartography" && !capsFogInPlay()) return;
      plan = tech;
    });
  }
  // While behind, towns and armies outrank a tech with no deadline: skip the plan.
  if (behind) plan = plan === "banking" ? plan : null;
  var reserve = 0;
  if (plan && NRM.techReserve) {
    var shortfall = Math.max(0, TECHS[plan].cost - S.gold[side]);
    if (shortfall > 0 && shortfall <= income) reserve = shortfall;
  }
  var guardB = 0;
  while (S.gold[side] - reserve >= ARMY_COST && guardB++ < 24 && !S.winner) {
    if (!botBuildStep(side, foe)) break;
  }
  // -- research with what is left: the plan, else the first affordable tech in
  // the old order (so the tech curve keeps moving when the bank overshoots).
  if (!threats.length && plan && S.gold[side] >= TECHS[plan].cost && canResearch(side, plan)) {
    doResearch(side, plan);
  }

  // -- movement: pressure, then expansion, then the funnel.
  var stacks = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });
  var expand = botExpansionTargets(side);
  var spent = {};

  stacks.forEach(function (id) {
    if (S.winner) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    // pressure drive: the winning trade, towns and capitals first.
    var target = null, supportId = null, bestScore = -1e9;
    neighbors(id).forEach(function (n) {
      var nt = S.tiles[n];
      if (!(isAttackTarget(nt, side) && isRevealed(side, n))) return;
      var help = 0, helpId = null;
      neighbors(n).forEach(function (m) {
        if (m !== id && S.tiles[m].owner === side && movable(S.tiles[m]) > help) { help = movable(S.tiles[m]); helpId = m; }
      });
      var total = myCount + help + siegeBonus(side, nt);
      if (total < defenseOf(nt) + NRM.attackMargin) return;   // never a coin-flip assault
      var score = (nt.terrain === "town" ? 6 : nt.terrain === "capital" ? 12 : 0)
                + (10 - defenseOf(nt)) - manhattan(n, foeCapitalKnown(side) || n);
      if (score > bestScore) { bestScore = score; target = n; supportId = helpId; }
    });
    if (target) { doMove(side, id, target, myCount, supportId); return; }
    // expansion drive: walk the nearest stack to the best unclaimed town, and
    // claim the plain tiles it crosses on the way (a tile held is income).
    var goal = null;
    expand.forEach(function (x) {
      if (goal || spent[x.id]) return;
      if (x.from !== id) return;
      goal = x;
    });
    if (!goal && expand.length) {
      // no stack is close enough to a town yet: bend the largest one toward it
      var near = expand[0], nd = 99, nid = null;
      Object.keys(S.tiles).forEach(function (sid) {
        if (S.tiles[sid].owner !== side || movable(S.tiles[sid]) <= 0) return;
        var d = manhattan(sid, near.id);
        if (d < nd) { nd = d; nid = sid; }
      });
      if (nid === id) goal = near;
    }
    if (goal) {
      spent[goal.id] = true;
      var gTarget = goal.id;
      if (goal.dist <= 1) {
        // adjacent: take it (assault already proven winnable above)
        doMove(side, id, gTarget, myCount, null);
        return;
      }
      var step = null, stepScore = -1e9;
      neighbors(id).forEach(function (n) {
        var nt = S.tiles[n];
        if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
        // 0385 review: ownership and terrain are fog-gated. A face-down tile is
        // scored on distance alone -- the bot may blunder into it (doMove
        // resolves that honestly) but it may not choose by what it cannot see.
        var known = isRevealed(side, n);
        var score = -manhattan(n, gTarget) * 10
                  + (known && nt.owner !== side ? 4 : 0)
                  + (known && nt.terrain === "town" ? 3 : 0) + Math.random() * 1.5;
        if (score > stepScore) { stepScore = score; step = n; }
      });
      if (step) { doMove(side, id, step, myCount, null); return; }
    }
    // funnel: the old commander's walk toward the capital, or explore while the
    // capital is unknown (0335's knowledge gate, unchanged).
    var cap = foeCapitalKnown(side);
    if (!cap) {
      var ex = exploreStep(side, id, neighbors(id));
      if (ex) doMove(side, id, ex, myCount, null);
      return;
    }
    var best = null, bestD = manhattan(id, cap), bestScore2 = -1e9;
    neighbors(id).forEach(function (n) {
      var nt = S.tiles[n];
      if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
      var known = isRevealed(side, n);
      var score = -manhattan(n, cap) * 10
                + (known && nt.owner !== side ? 6 : 0)
                + (known && nt.terrain === "town" ? 5 : 0) + Math.random() * 2;
      if (score > bestScore2) { bestScore2 = score; best = n; }
    });
    if (best && manhattan(best, cap) <= bestD) doMove(side, id, best, myCount, null);
  });
}

// 0335: distance from `id` to the nearest tile this side has not revealed (99 if
// there is nothing left to find). Used only while the foe capital is unknown.
function nearestUnseen(side, id) {
  var best = 99;
  Object.keys(S.tiles).forEach(function (tid) {
    if (isRevealed(side, tid)) return;
    var d = manhattan(id, tid);
    if (d < best) best = d;
  });
  return best;
}
// 0335: one exploring step -- outward over the map, preferring the move that
// lifts the most fog. Never steps onto a revealed defender (the fight rule is
// unchanged); a hidden tile may be blundered into, honestly.
function exploreStep(side, id, ns) {
  var best = null, bestScore = -1e9;
  ns.forEach(function (n) {
    var t = S.tiles[n];
    if (!t) return;
    if (isAttackTarget(t, side) && isRevealed(side, n)) return;
    var unseen = isRevealed(side, n) ? 0 : 1;
    neighbors(n).forEach(function (m) { if (S.tiles[m] && !isRevealed(side, m)) unseen++; });
    var score = -nearestUnseen(side, n) * 10 + unseen * 4 + Math.random() * 2;
    if (score > bestScore) { bestScore = score; best = n; }
  });
  return best;
}

/* ---- 0320 Noob: same information, weaker decisions ----------------------
   Three levers, each behavioural and tunable:
   NOOB_ATTACK_MARGIN  an attack needs this much more than the defence
   NOOB_BUILD_RANDOM   builds at a random owned stronghold, not the closest
   NOOB_WANDER         chance to take a random legal neighbour instead of funnel */
var NOOB_ATTACK_MARGIN = 2;
var NOOB_BUILD_RANDOM = true;
var NOOB_WANDER = 0.5;
function aiNoobTurn(side, foe) {
  ["banking", "logistics", "smithing", "fortification"].forEach(function (tech) {
    if (!S.winner && canResearch(side, tech) && S.tiles) doResearch(side, tech);
  });
  var guard = 0;
  while (S.gold[side] >= ARMY_COST && guard++ < 20 && !S.winner) {
    var sites = buildSites(side);
    if (!sites.length) break;
    var pick = NOOB_BUILD_RANDOM ? sites[Math.floor(Math.random() * sites.length)] : sites[0];
    if (!doBuild(side, pick, 1)) break;
  }
  var stacks = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });
  stacks.forEach(function (id) {
    if (S.winner) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    var ns = neighbors(id);
    var target = null, supportId = null;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (!(isAttackTarget(nt, side) && isRevealed(side, n))) return;
      var help = 0, helpId = null;
      neighbors(n).forEach(function (m) {
        if (m !== id && S.tiles[m].owner === side && movable(S.tiles[m]) > help) { help = movable(S.tiles[m]); helpId = m; }
      });
      if (myCount + help >= defenseOf(nt) + NOOB_ATTACK_MARGIN && (!target || defenseOf(nt) < defenseOf(S.tiles[target]))) { target = n; supportId = helpId; }
    });
    if (target) { doMove(side, id, target, myCount, supportId); return; }
    if (Math.random() < NOOB_WANDER) {
      var free = ns.filter(function (n) {
        return !(isAttackTarget(S.tiles[n], side) && isRevealed(side, n));
      });
      if (free.length) {
        doMove(side, id, free[Math.floor(Math.random() * free.length)], myCount, null);
        return;
      }
    }
    // 0335: same knowledge gate as Normal -- no capital goal until it is known.
    var goal = foeCapitalKnown(side);
    var best = null, bestScore = Infinity;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
      var score = goal ? manhattan(n, goal) * 10 : nearestUnseen(side, n) * 10;
      score += (nt.owner === side ? 3 : 0) + Math.random() * 2;
      if (score < bestScore) { bestScore = score; best = n; }
    });
    if (goal && (best && manhattan(best, goal) < manhattan(id, goal) || (best && S.tiles[best].owner !== side && manhattan(best, goal) <= manhattan(id, goal)))) {
      doMove(side, id, best, myCount, null);
    } else if (!goal && best) {
      doMove(side, id, best, myCount, null);
    }
  });
}

