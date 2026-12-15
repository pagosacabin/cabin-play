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

/* ---- 0326 Advanced: phased play with a per-game archetype -----------------
   Advanced is rebuilt as a bot with PHASES rather than a single pass:
     1 opening   -- build before researching; move to reveal; contest towns
     2 build-up  -- Banking early, garrison owned towns, build at town-weighted sites
     3 finish    -- the 0320 strengths (parity attacks with support, town targets,
                    treasure claims, two-tile Logistics, funnel pressure)
   An ARCHETYPE is a weighting profile over those same phases -- never a separate
   bot. One is drawn per game at Advanced (economist / explorer / conqueror /
   balanced) and kept on the game state so it survives reload and share codes.
   Every target/look is gated by isRevealed: no phase may use hidden information. */
/* The 0320 levers stay as the phase switches they always were. */
var ADV_BUILD_TOWN_BONUS = 2;
var ADV_ATTACK_TOWN_BONUS = 2;   // a winnable town/capital outranks a weaker plain
var ADV_DEFEND = true;
var ADV_TREASURE = true;
// 0359: proof hook -- the strength mirror disables the detour for ONE side so the
// same build plays old Advanced against new Advanced on identical seeds. The UI
// never sets it; it is the only way to isolate this change from the engine it
// lives in.
var ADV_DETOUR_OFF = {};
function detourEnabled(side) { return !ADV_DETOUR_OFF[side]; }
var ADV_LOGISTICS_TWO = true;
var ARCH_NAMES = { economist: "Economist", explorer: "Explorer", conqueror: "Conqueror", balanced: "Balanced" };
var ARCH_ORDER = ["economist", "explorer", "conqueror", "balanced"];
var ARCH = {
  // 0336: Siege is the Conqueror's identity tech -- it is the only bonus that
  // pays against the targets contact reaches first (towns), so its opener is
  // Siege -> Smithing. The other three append it last (declared in the reply):
  // it is a military purchase and none of them is a military identity, so it
  // must not become everyone's second tech.
  // 0359: the treasure pull. `treasurePull` is the score gained per tile of
  // approach to a treasure this side may legally know about; it must exceed the
  // per-tile funnel weight or a detour can never pay for itself (the 0354 bot
  // earned 0-3 against a 12-14 funnel cost, which is why it walked past gold).
  // `treasureRange` is how many tiles out a detour is considered at all.
  // 0359 iteration 2: `split` is how many armies a stack peels off as a scout
  // (0 = never), `splitMin` the movable count a stack must have to spare them,
  // and `scoutPull` how far a scout will travel to a treasure it may legally
  // know about. The main body no longer detours: `treasurePull` is spent only by
  // a scout stack, so a claim costs the funnel a scout, not the whole army.
  balanced:  { town: 0, reveal: 4, treasure: 0, treasurePull: 32, treasureRange: 4, split: 1, splitMin: 4, scoutRange: 8, funnel: 12, aggression: 1, garrison: false, research: ["banking", "cartography", "logistics", "smithing", "fortification", "siege"], buildOrder: "one" },
  economist: { town: 16, reveal: 4, earlyReveal: 18, treasure: 0, treasurePull: 36, treasureRange: 4, split: 1, splitMin: 4, scoutRange: 8, funnel: 12, aggression: 1, garrison: true,  research: ["banking", "cartography", "fortification", "logistics", "smithing", "siege"], buildOrder: "one" },
  explorer:  { town: 0, reveal: 6, treasure: 3, treasurePull: 30, treasureRange: 4, split: 2, splitMin: 4, scoutRange: 8, funnel: 12, aggression: 1, garrison: false, research: ["logistics", "cartography", "banking", "smithing", "fortification", "siege"], buildOrder: "one" },
  conqueror: { town: 0, reveal: 3, treasure: 0, treasurePull: 15, treasureRange: 4, split: 1, splitMin: 4, scoutRange: 8, funnel: 14, aggression: 1, garrison: false, research: ["siege", "smithing", "logistics", "banking", "fortification", "cartography"], buildOrder: "one" }
};
function drawArchetype() { return ARCH_ORDER[Math.floor(Math.random() * ARCH_ORDER.length)]; }
// The draw belongs to the game, not the page: it is stored on S (and therefore
// travels in the save and the share code) and cleared by newState().
function advancedArchetype() {
  if (!S.arch) S.arch = drawArchetype();
  return S.arch;
}

// 0362: dispatcher. The mirror harness flips ADV_HARD_OFF[side] so the SAME
// build plays the pre-0362 Advanced for that seat; the UI never sets it.
function aiAdvancedTurn(side, foe, forcedArchetype) {
  if (ADV_HARD_OFF[side] === true) return aiAdvancedTurnLegacy(side, foe, forcedArchetype);
  return aiAdvancedTurnHard(side, foe, forcedArchetype);
}
function aiAdvancedTurnLegacy(side, foe, forcedArchetype) {
  window.__splitCap = 2; window.__splitEnd = 12; window.__homeGuard = false;
  var arch = forcedArchetype || advancedArchetype();
  var W = ARCH[arch] || ARCH.balanced;

  // ---- 0332: research discipline + the town-strike exception --------------
  // The identity tech is the first tech in this archetype's order that it does
  // not own. If it is one turn of income away, hold the gold for it: buildOne
  // still happens (an army on the board comes first) but the rest of the gold is
  // kept, and no cheaper later tech may be bought in the meantime. A wider
  // shortfall is today's behaviour -- spend, research whatever is affordable in
  // order; there is no multi-turn hoarding.
  function techPriority() {
    var order = researchPlan();
    for (var pi = 0; pi < order.length; pi++) {
      if (!hasTech(side, order[pi])) return order[pi];
    }
    return null;
  }
  // 0338: an archetype's order lists Cartography, which only exists under
  // capital fog. Filtering the order (rather than only refusing the purchase)
  // keeps a fog-off turn reading exactly the 0332 order: techPriority is what
  // the reserve/no-leapfrog logic keys on, so an unresearchable entry sitting
  // second would otherwise hold the gold for a tech that can never be bought
  // and starve every later tech after it.
  function researchPlan() {
    return W.research.filter(function (t) { return t !== "cartography" || capsFogInPlay(); });
  }
  // Stephen's own opening: a revealed town a stack can reach this turn or next,
  // where the assault wins even after the town grows one more militia, outranks
  // the saved tech. Fog-honest (revealed towns only) and time-boxed to the open
  // strike window; a distant or losing town does not fire it.
  function strikeCandidate() {
    var bestId = null, bestReach = 9;
    for (var id in S.tiles) {
      var t = S.tiles[id];
      if (t.terrain !== "town" || t.owner === side) continue;
      if (!isRevealed(side, id)) continue;
      // What stands there NOW. The window is deliberately not inflated by a
      // speculative militia growth: on the spec's own scripted position (capital
      // two tiles from a militia-1 town, one movable army after the opening build,
      // 10 gold) a stricter window never opens and the town is not taken by turn 3.
      // The assault itself is gated on `total > defense` in the strike pass below,
      // so the exception can never attack at parity -- it spends, marches, and
      // attacks only on a real win.
      var need = defenseOf(t) - siegeBonus(side, t);
      if (need < 1) need = 1;
      var reach = 9, force = 0;
      for (var sid in S.tiles) {
        var st = S.tiles[sid];
        if (st.owner !== side) continue;
        var d = manhattan(sid, id);
        // Force as it stands: no speculative army is counted here. The growth case
        // is handled where it belongs -- the strike pass attacks only when the
        // assault actually wins against the militia of that turn.
        var m = movable(st);
        if (d <= 2 && m > force) force = m;
        if (d < reach) reach = d;
      }
      if (reach > 2 || force < need) continue;
      if (reach < bestReach) { bestReach = reach; bestId = id; }
    }
    return bestId;
  }
  var prio = techPriority();
  var prioCost = prio ? TECHS[prio].cost : 0;
  var prioIncome = incomeFor(side);
  var prioShort = prio ? Math.max(0, prioCost - S.gold[side]) : 0;
  // Decided at the RESEARCH step (after buildOne), below: `noLeapfrog` blocks a
  // cheaper later tech while the priority is one turn of income away;
  // `saveForPrio` also holds the buildRest gold (but not during a strike).
  var noLeapfrog = false;
  var saveForPrio = false;
  // Gold to hold NOW so that next turn's income completes the purchase.
  var prioReserve = Math.max(0, prioCost - prioIncome);
  // The town-strike exception is independent of the bank: a revealed town a
  // stack can reach this turn or next, winnable even after one more militia
  // growth, outranks the saved tech -- spend, march, take it, and the tech is
  // bought on the first affordable turn after the strike.
  var strikeNow = (W.town > 0 && !!prio && !S.winner) ? strikeCandidate() : null;
  // 0332: the town contest. A revealed, unclaimed town the side can actually
  // take -- its militia no more than the biggest stack plus one turn of growth
  // on the way -- is worth a detour; a militia wall is not (a long, ungated
  // distance-to-town attraction lost every paired run: it fed stacks to militia
  // they could not beat). Time-boxed to the early game, where a money engine is
  // supposed to be racing for income rather than marching on the capital.
  var townTargets = [];
  if (W.town > 0 && !S.winner && S.ply <= 10) {
    var biggest = 0;
    Object.keys(S.tiles).forEach(function (id) {
      if (S.tiles[id].owner === side) biggest = Math.max(biggest, movable(S.tiles[id]));
    });
    if (biggest > 0) Object.keys(S.tiles).forEach(function (id) {
      var tt = S.tiles[id];
      if (tt.terrain !== "town" || tt.owner === side) return;
      if (!isRevealed(side, id)) return;
      if (defenseOf(tt) > biggest + 1 + siegeBonus(side, tt)) return; // one turn of growth on the way
      townTargets.push(id);
    });
  }

  // ---- phase 1a: opening -- build before researching -----------------------
  // An army on the board is worth more than a tech in the bank, so the gold
  // goes to the stronghold closest to the front first (towns weighted by the
  // archetype), and research waits for whatever is left.
  // Build at least one army before any research (the spec's order), but keep
  // enough in the bank to buy the next tech -- draining every coin into armies
  // is what left the pre-0326 bot with no Smithing, Logistics or Banking at all.
  function buildOne() {
    var sites = buildSites(side);
    if (!sites.length) return false;
    sites.sort(function (a, b) {
      var sb = buildScore(side, a, foe, W), sc = buildScore(side, b, foe, W);
      // 0362 home guard: while the capital is thin, reinforce it first -- a rush
      // wins by arriving at an empty capital, so the capital is never the thin end.
      if (ADV_FEAT.homeGuard) {
        var cap = capitalOf(side);
        if (cap) {
          var need = 6 - S.tiles[cap].armies;
          if (need > 0) {
            if (a === cap) sb -= 3 * need;
            if (b === cap) sc -= 3 * need;
          }
        }
      }
      return sb - sc;
    });
    return doBuild(side, sites[0], 1);
  }
  function buildRest() {
    // No reserve knob: measured with and without one (0/5/9/13 gold held back)
    // and keeping gold banked for the next tech was worse every time -- 56.5% to
    // 58.5% pooled against 58.5% for spending it, on the same 400 layouts.
    var n = 0, g = 0;
    while (S.gold[side] >= ARMY_COST && g++ < 20 && !S.winner) {
      if (!buildOne()) break;
      n++;
    }
    return n;
  }
  function researchOne() {
    // 0332: while the priority tech is one turn of income away, a cheaper later
    // tech must not leapfrog it (the old loop bought the first AFFORDABLE entry,
    // so 10g Smithing beat a 15g Banking that was one turn away). The town-strike
    // exception frees the GOLD for armies; it does not license a leapfrog tech.
    if (noLeapfrog) {
      if (canResearch(side, prio)) { doResearch(side, prio); return true; }
      return false;
    }
    var order = researchPlan();
    for (var ri = 0; ri < order.length; ri++) {
      if (S.winner) break;
      if (canResearch(side, order[ri])) { doResearch(side, order[ri]); return true; }
    }
    return false;
  }
  // 0332: the same spend as buildRest, but never dipping below `reserve` gold --
  // used only while the priority tech is one turn of income away.
  function buildRestKeeping(reserve) {
    var n = 0, g = 0;
    while (S.gold[side] >= ARMY_COST && S.gold[side] - ARMY_COST >= reserve && g++ < 20 && !S.winner) {
      if (!buildOne()) break;
      n++;
    }
    return n;
  }
  if (W.buildOrder === "research") { researchOne(); buildRest(); }
  else if (W.buildOrder === "one") {
    // The identity tech never waits behind a build when it is already affordable:
    // buildOne's 5 gold is exactly what made the 15g Banking miss (17 -> 12 ->
    // first affordable was a 10g Fortification). Buy it, then build.
    if (prio && canResearch(side, prio)) {
      doResearch(side, prio);
      prio = techPriority();
      prioCost = prio ? TECHS[prio].cost : 0;
      prioIncome = incomeFor(side);
      prioReserve = Math.max(0, prioCost - prioIncome);
    }
    // buildOne always happens: an army on the board still comes first (the task's
    // own wording). Holding the REST of the gold is what buys the tech next turn.
    if (S.gold[side] >= ARMY_COST && !S.winner) buildOne();
    // the research-step arithmetic: after the build, what is the shortfall?
    prioShort = prio ? Math.max(0, prioCost - S.gold[side]) : 0;
    noLeapfrog = !!prio && !S.winner && prioShort > 0 && prioShort <= prioIncome;
    saveForPrio = noLeapfrog && !strikeNow;
    researchOne();
    if (saveForPrio) buildRestKeeping(prioReserve); else buildRest();
  }
  else buildRest();

  // ---- phase 2/3: move every stack ---------------------------------------
  var stacks = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });

  // ---- 0332 strike pass: take the town the exception fired for -------------
  // Deterministic, and only while a strike window is open: our stacks converge
  // on the town, attack the moment the assault wins, and otherwise hold the siege
  // line instead of wandering off (which is what a generic weighted step does
  // when the stack is one army short of the militia).
  var strikeTouched = {};
  if (strikeNow) {
    var mine = Object.keys(S.tiles).filter(function (id) {
      return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
    }).sort(function (a, b) { return manhattan(a, strikeNow) - manhattan(b, strikeNow); });
    var sDef = defenseOf(S.tiles[strikeNow]);
    var adj = mine.filter(function (id) { return manhattan(id, strikeNow) === 1; });
    var winStack = null, winSupport = null;
    adj.forEach(function (id) {
      var extra = 0, extraId = null;
      neighbors(strikeNow).forEach(function (n) {
        if (n !== id && S.tiles[n].owner === side && movable(S.tiles[n]) > extra) { extra = movable(S.tiles[n]); extraId = n; }
      });
      if (movable(S.tiles[id]) + extra + siegeBonus(side, S.tiles[strikeNow]) > sDef) { winStack = id; winSupport = extraId; }
    });
    if (winStack) {
      // The support stack that made the assault win actually joins it: doMove's
      // supportId is what carries those armies into the fight.
      doMove(side, winStack, strikeNow, movable(S.tiles[winStack]), winSupport);
      strikeTouched[winStack] = true; strikeTouched[strikeNow] = true;
      strikeNow = null;
    } else if (adj.length) {
      // hold: bring the nearest reserve onto the siege line
      var hold = adj[0];
      for (var mi = 0; mi < mine.length; mi++) {
        var mid = mine[mi];
        if (mid === hold || manhattan(mid, strikeNow) > 2) continue;
        if (manhattan(mid, hold) === 1) {
          doMove(side, mid, hold, movable(S.tiles[mid]), null);
          strikeTouched[mid] = true; strikeTouched[hold] = true;
          break;
        }
      }
    } else if (mine.length) {
      var sFrom = mine[0], sStep = null, sBest = manhattan(sFrom, strikeNow);
      neighbors(sFrom).forEach(function (n) {
        var nt = S.tiles[n];
        if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
        var d = manhattan(n, strikeNow);
        if (d < sBest) { sBest = d; sStep = n; }
      });
      if (sStep) {
        doMove(side, sFrom, sStep, movable(S.tiles[sFrom]), null);
        strikeTouched[sFrom] = true; strikeTouched[sStep] = true;
      }
    }
  }
  // the stacks the strike pass handled do not get a second, generic move
  stacks = stacks.filter(function (id) { return !strikeTouched[id]; });

  // 0359 iteration 2: a scout is any stack of at most two armies that is not
  // garrisoning an owned town -- the shape a split produces. It is not a named
  // "smallest stack" any more: every scout follows through on its own.
  // 0361 (Nova MAJOR): every stack AIMS before anyone SPLITS. Phase (b) reads a
  // neighbouring friendly stack's movable count for support, so an earlier
  // stack's split -- which moves armies off a friendly tile -- must not be able
  // to change a later stack's assault. Every (a) defend and (b) assault decision
  // therefore runs for the whole side first; the adjacent-treasure claim, the
  // split and the remainder's normal move follow in a second pass, on the same
  // turn. (The split's remainder is still fresh: doMove spends only the movers.)
  function aimStack(id, t) {
    var myCount = movable(t);
    var ns = neighbors(id);
    // 0335: null while the foe capital is still face-down; the funnel and the
    // two-tile march below are then skipped and the weighted step explores.
    var goal = foeCapitalKnown(side);



    // a) defend a threatened stronghold (its capital or a town it owns).
    if (ADV_DEFEND) {
      var threats = Object.keys(S.tiles).filter(function (tid) {
        var tt = S.tiles[tid];
        if (!tt || tt.owner !== side) return false;
        if (tt.terrain !== "capital" && tt.terrain !== "town") return false;
        return neighbors(tid).some(function (n) {
          var nt = S.tiles[n];
          // Only a revealed enemy stack is a known threat (adjacency reveals it,
          // but the gate is explicit: fog honesty is a rule, not a coincidence).
          return nt && isRevealed(side, n) && nt.owner && nt.owner !== side && nt.armies > 0;
        });
      });
      for (var ti = 0; ti < threats.length; ti++) {
        var th = threats[ti];
        if (th === id) continue;
        if (ns.indexOf(th) >= 0) { doMove(side, id, th, myCount, null); return true; }
        var step = neighbors(th).filter(function (n) {
          var nt = S.tiles[n];
          // A face-down neighbour is unknown: it may be interposed through.
          return ns.indexOf(n) >= 0 && !(isAttackTarget(nt, side) && isRevealed(side, n));
        });
        if (step.length) { doMove(side, id, step[0], myCount, null); return true; }
      }
    }

    // b) attack: revealed targets. Parity is allowed when support joins; the
    //    archetype moves that margin (conqueror accepts a bare parity, the
    //    economist wants a surplus).
    var target = null, supportId = null;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (!(isAttackTarget(nt, side) && isRevealed(side, n))) return;
      var help = 0, helpId = null;
      neighbors(n).forEach(function (m) {
        if (m !== id && S.tiles[m].owner === side && movable(S.tiles[m]) > help) { help = movable(S.tiles[m]); helpId = m; }
      });
      var def = defenseOf(nt);
      var total = myCount + help + siegeBonus(side, nt);
      var wins;
      if (window.__gateSides && window.__gateSides[side]) {
        // 0362 EV gate on the EXISTING Advanced move policy: the assault must
        // win more often than the engine's own rounds say, and must not feed a
        // stronghold at under `minRatio` times its defence.
        var pb = advAssaultBonuses(side, helpId ? [id, helpId] : [id], n);
        var od = advAssaultOdds(total, def, pb.atk, pb.def);
        var mr = advFeatNum("minRatio", 1.5);
        var grows = nt.terrain === "town" && (S.ply % TOWN_GROWTH_TURNS) === TOWN_GROWTH_TURNS - 1;
        var need = grows ? Math.min(mr, 1.25) : mr;
        wins = total > 0 && od.pw >= advFeatNum("gate", 0.55) &&
               (nt.terrain === "capital" || !need || total >= need * def);
      } else {
        wins = total > def || (W.aggression <= 0 && total >= def && total > 0);
      }
      function targetScore(tid) {
        var tt = S.tiles[tid];
        var bonus = (tt.terrain === "town" || tt.terrain === "capital") ? ADV_ATTACK_TOWN_BONUS : (tt.terrain === "forest" ? -1 : 0); // 0404: forest defenders are harder targets
        return defenseOf(tt) - bonus;
      }
      if (wins && (!target || targetScore(n) < targetScore(target))) { target = n; supportId = helpId; }
    });
    if (target) { doMove(side, id, target, garrisonCount(t, side, myCount, W), supportId); return true; }

    return false;
  }

  var pending = [];
  stacks.forEach(function (id) {
    if (S.winner) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    if (aimStack(id, t)) return;              // defended or assaulted: spent
    pending.push(id);
  });

  // ---- second pass: claim, split, then the remainder's normal move ----------
  // Nothing decided here can change an assault: every (a)/(b) decision above is
  // already made, so a split can never disarm another stack's attack.
  pending.forEach(function (id) {
    if (S.winner) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    var ns = neighbors(id);
    var goal = foeCapitalKnown(side);

    // c) claim an adjacent revealed treasure that is not a fight.
    if (ADV_TREASURE) {
      for (var i = 0; i < ns.length; i++) {
        var tn = S.tiles[ns[i]];
        if (tn && tn.treasure && isRevealed(side, ns[i]) && !isAttackTarget(tn, side)) {
          doMove(side, id, ns[i], garrisonCount(t, side, myCount, W), null);
          return;
        }
      }
    }

    // 0359 iteration 2: split-scout. Only after the defensive and assault phases
    // have had the whole army: the main body's step is decided first, and a spare
    // 1-2 armies peel off only toward a square the main body is not taking, so a
    // claim costs a scout rather than the army's punch. The remainder then plays
    // its normal move below, on the same turn.
    if (detourEnabled(side) && W.split > 0 && !S.winner) {
      // 0361 (Nova NIT 3): the guard is scored with advScore -- the same score
      // the main body's step uses below -- so the split can never target the
      // square the main body itself takes. stepScore alone omits the fog-off
      // treasure pull, which is exactly what made the two disagree.
      // 0361 (Nova NIT 3): the guard is scored with advScore -- the same score
      // the main body's step uses below -- so the split can never target the
      // square the main body itself takes. stepScore alone omits the fog-off
      // treasure pull, which is exactly what made the two disagree.
      var mStep = null, mScore = advScore(id, myCount);
      ns.forEach(function (n) {
        var mt = S.tiles[n];
        if (!mt || (isAttackTarget(mt, side) && isRevealed(side, n))) return;
        var sc = advScore(n, myCount);
        if (sc > mScore) { mScore = sc; mStep = n; }
      });
      var sp = splitScoutTarget(id, side, W, mStep);
      if (sp && doMove(side, id, sp.to, sp.count, null)) {
        S.splitCount = S.splitCount || {};
        S.splitCount[side] = (S.splitCount[side] || 0) + 1;
        S.splitLog = S.splitLog || [];
        S.splitLog.push({ side: side, from: id, to: sp.to, count: sp.count, ply: S.ply });
        t = S.tiles[id];
        if (!t || t.owner !== side) return;
        myCount = movable(t);
        if (myCount <= 0) return;
      }
    }
    // 0359 iteration 2: a scout is a stack of at most two armies that is not
    // garrisoning an owned town -- the shape a split produces. It follows through
    // on its own: unseen tiles first, known treasures second, no funnel pull.
    // Defence (a) and the winning assault (b) already ran, so a scout still
    // fights when it should and still holds a threatened stronghold.
    // 0361: advScore takes the count it scores for, so the split guard can score
    // the main body's step before the split and the remainder can score its own
    // after it. Omitted = the stack's current movable count.
    function advScore(n, cnt) {
      if (cnt === undefined) cnt = myCount;
      var isScoutStack = detourEnabled(side) && cnt <= 2 && !(t.terrain === "town" && t.owner === side);
      var v = stepScore(n, side, foe, W, strikeNow, townTargets);
      if (!isScoutStack) {
        // 0359 iteration 2: with the fog off every treasure is visible, so a
        // detour costs the main body nothing it could not see; with the fog on,
        // only a scout leaves the line (the split-scout rule). Either way no
        // hidden contents are read -- treasurePull's own gate sees to that.
        if (S.fogOn === false) v += treasurePull(n, id, side, W);
        return v;
      }
      // the shared step score charges the funnel; a scout does not pay it
      var g = foeCapitalKnown(side);
      if (g) v += W.funnel * manhattan(n, g);
      v += treasurePull(n, id, side, W);
      if (S.fogOn !== false) {
        var flips = isRevealed(side, n) ? 0 : 1;
        neighbors(n).forEach(function (m) { if (S.tiles[m] && !isRevealed(side, m)) flips++; });
        v += 12 * flips - 3 * nearestUnseen(side, n);
      }
      return v;
    }

    // d) a two-tile Logistics march, scored like any other step: the destination
    //    must beat staying put, which lets it close on the funnel AND lets a
    //    treasure the pull has already paid for win the same comparison. A
    //    Logistics owner therefore detours instead of being locked to the funnel.
    if (ADV_LOGISTICS_TWO && goal && hasTech(side, "logistics")) {
      var dests = moveDestinationsView(id, side);
      var best2 = null;
      if (detourEnabled(side)) {
        // 0359: scored like any other step -- the destination must beat staying
        // put, so it can close on the funnel AND a treasure the pull has already
        // paid for can win the same comparison. A Logistics owner can detour.
        var best2Score = advScore(id);
        Object.keys(dests).forEach(function (n) {
          if (dests[n] !== 2) return;
          var nt = S.tiles[n];
          if (!nt || (isAttackTarget(nt, side) && isRevealed(side, n))) return;
          var sc2 = advScore(n);
          if (sc2 > best2Score) { best2Score = sc2; best2 = n; }
        });
      } else {
        // pre-0359 behaviour, kept for the mirror suite's control side.
        var bestD = manhattan(id, goal);
        Object.keys(dests).forEach(function (n) {
          if (dests[n] !== 2) return;
          var nt2 = S.tiles[n];
          if (!nt2 || (isAttackTarget(nt2, side) && isRevealed(side, n))) return;
          var d2 = manhattan(n, goal);
          if (d2 < bestD) { bestD = d2; best2 = n; }
        });
      }
      if (best2) { doMove(side, id, best2, garrisonCount(t, side, myCount, W), null); return; }
    }

    // e) the weighted step: funnel pressure, town-seeking, revealing, treasure.
    //    This is the phase where 0326 changes the most: the old funnel only
    //    closed on the enemy capital, so a town off that line was never claimed.
    var stay = advScore(id);
    var best = null, bestScore = stay;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
      var score = advScore(n);
      if (score > bestScore) { bestScore = score; best = n; }
    });

    // f) anti-stall: a stack with movable armies never freezes while a legal
    //    non-attack move exists. When nothing improves on staying put, take the
    //    least-bad step (a square that is not a revealed attack target).
    if (!best) {
      var legal = ns.filter(function (n) {
        var nt = S.tiles[n];
        return !(isAttackTarget(nt, side) && isRevealed(side, n));
      });
      if (!legal.length) return;                       // boxed in: nothing legal
      legal.sort(function (a, b) { return advScore(b) - advScore(a); });
      best = legal[0];
    }
    if (best) doMove(side, id, best, garrisonCount(t, side, myCount, W), null);
  });
}

/* ============ 0362: Advanced means hard (EV gate + massing) ================
   0359/0361 tuned Advanced for fairness: it assaulted any target whose
   defence it strictly exceeded (`total > def`), which is close to a coin flip
   once the defender's d6 is counted, and it funnelled stacks at the capital
   one at a time. 0362 keeps every rule, the archetypes and the identity techs
   and changes only the decisions:

     (1) EV attack gate -- the win probability is the engine's OWN assault
         process (assaultRound's die pair, margin losses, ties-to-defender,
         and runFullAssault's break-off rule), solved exactly by recursion;
     (2) massing -- a stack only assaults a stronghold when the force that can
         join THIS turn clears the gate, and otherwise holds while the rest
         converge instead of feeding piecemeal;
     (3) anticipatory defence -- a revealed enemy stack within two tiles of an
         owned town or the capital is garrisoned before contact (fog-honest);
     (4) the town contest runs all game, not just plies 0-10.

   ADV_HARD_OFF turns the whole block off for one side, so the mirror harness
   can play new-Advanced against old-Advanced on identical seeds.            */
var ADV_HARD_OFF = {};
// 0362 ablation switches: the proof harness turns one feature off at a time to
// measure what each one actually contributes. The UI leaves all three on.
// Shipped policy. Every field is an ablation switch the proof harness may
// override; these values are the measured configuration (see the 0362 reply):
// EV gate 0.55, no assault under 1.5x the defence, the enemy capital as the
// funnel target (x8), the town contest all game. Anticipatory defence, the
// hold-based massing and the adaptive funnel (expand at x2 until close, then
// x12) are implemented but each measured WORSE on the mirror than the flat x8
// funnel, so they ship off -- measured, not silently dropped.
var ADV_FEAT = { defend: false, mass: false, townAll: true, gateScale: 1.0, townFloor: 0,
                 splitCap: 2, splitEnd: 12, revealMul: 1.0, splitMinAdd: 0,
                 minRatio: 1.5, capGate: 0.45, funnelScale: 8,
                 funnelAdaptive: false, calmFunnel: 2, rushFunnel: 12 };
// The harness replaces ADV_FEAT wholesale, so every read below is defensive:
// an undefined knob means its default, never NaN.
function advFeatNum(k, d) { var v = ADV_FEAT[k]; return typeof v === "number" ? v : d; }
// Tuning multipliers (search harness only; the shipped defaults are 1/absent).
function advTuneNum(k, d) { var v = ADV_TUNE[k]; return typeof v === "number" ? v : d; }
var ADV_TUNE = {};
window.__homeGuard = false;
var ADV_HARD = {
  conqueror: { gate: 0.55, growBonus: 0.10, soloMargin: 0.10 },
  explorer:  { gate: 0.55, growBonus: 0.08, soloMargin: 0.10 },
  economist: { gate: 0.55, growBonus: 0.08, soloMargin: 0.12 },
  balanced:  { gate: 0.55, growBonus: 0.08, soloMargin: 0.10 }
};

// Exact outcome distribution of an assault, by recursion over the engine's own
// round transition. Returns {pw, ea, ed}: probability the attacker takes the
// tile, expected surviving attackers, expected surviving defenders.
var ADV_ODDS_MEMO = {};
function advAssaultOdds(A, D, aB, dB) {
  if (A <= 0) return { pw: 0, ea: 0, ed: D };
  if (D <= 0) return { pw: 1, ea: A, ed: 0 };
  var key = A + "|" + D + "|" + aB + "|" + dB;
  var hit = ADV_ODDS_MEMO[key];
  if (hit) return hit;
  var pw = 0, ea = 0, ed = 0, ra, rd;
  for (ra = 1; ra <= 6; ra++) {
    for (rd = 1; rd <= 6; rd++) {
      var at = A + ra + aB, dt = D + rd + dB;
      if (at > dt) {
        var d2 = D - Math.min(D, assaultLoss(at - dt));
        if (d2 <= 0) { pw += 1; ea += A; }
        else if (A > d2) { var s1 = advAssaultOdds(A, d2, aB, dB); pw += s1.pw; ea += s1.ea; ed += s1.ed; }
        else { ea += A; ed += d2; }               // break-off: defenders hold
      } else {
        var a2 = A - Math.min(A, assaultLoss(dt - at));
        if (a2 <= 0) { ed += D; }                  // assault force destroyed
        else if (a2 > D) { var s2 = advAssaultOdds(a2, D, aB, dB); pw += s2.pw; ea += s2.ea; ed += s2.ed; }
        else { ea += a2; ed += D; }                // break-off: defenders hold
      }
    }
  }
  var out = { pw: pw / 36, ea: ea / 36, ed: ed / 36 };
  ADV_ODDS_MEMO[key] = out;
  return out;
}

// The engine's own bonuses for one assault, so the odds are computed on the
// same numbers assaultRound would roll.
function advAssaultBonuses(side, parts, toId) {
  var to = S.tiles[toId];
  var atk = 0;
  for (var i = 0; i < parts.length; i++) {
    var pt = S.tiles[parts[i]];
    if (pt && pt.treasure && pt.treasure.kind === "relic" && pt.treasure.bonus === "attack" && pt.owner === side) atk = 2;
  }
  atk += hasTech(side, "smithing") ? 1 : 0;
  atk += siegeBonus(side, to);
  var def = 0;
  if (to.terrain === "hills") def += 1;
  if (to.owner && to.owner !== side && to.owner !== "neutral" && hasTech(to.owner, "fortification")) def += 1;
  if (to.treasure && to.treasure.kind === "relic" && to.treasure.bonus === "defense" && to.owner && to.owner !== side) def += 2;
  return { atk: atk, def: def };
}

// Odds for `side` assaulting `toId` with `force` armies from `fromId`, plus one
// adjacent friendly support stack if `supportId` is given.
function advOdds(side, fromId, toId, force, supportId) {
  var parts = [fromId];
  if (supportId && supportId !== fromId) parts.push(supportId);
  var b = advAssaultBonuses(side, parts, toId);
  return advAssaultOdds(force, defenseOf(S.tiles[toId]), b.atk, b.def);
}

// Value of taking a tile, in armies, for the EV comparison. A capital ends the
// game; a town is income and militia; a plain or a camp is only the stack on it.
function advTileValue(t) {
  if (t.terrain === "capital") return 60;
  if (t.terrain === "town") return 9;
  if (t.camp) return 4;
  return 2;
}

function aiAdvancedTurnHard(side, foe, forcedArchetype) {
  var arch = forcedArchetype || advancedArchetype();
  var W0 = ARCH[arch] || ARCH.balanced;
  var G = ADV_HARD[arch] || ADV_HARD.balanced;
  // 0362: a town is 4-5 gold a turn for the rest of the game, so every
  // archetype contests one it can actually take. The archetype's own weight is
  // kept when it is larger (the Economist's 16 still leads); the floor only
  // stops the military identities walking past free income. `townFloor` is the
  // ablation knob.
  window.__homeGuard = !!ADV_FEAT.homeGuard;
  /* 0369 Part D (measured, NOT shipped): two Advanced commanders on an 8x8 board
     can fortify a static front and build for ever -- 4 of 40 fog-on games still had
     the borders unchanged at ply 400, both sides at 800+ armies, and 3 of 40 after
     a late-game gate relaxation was trialled. The deadlock is an EV fixpoint plus a
     fog effect (the massed stack is on the frontier while the enemy capital is
     still unrevealed two tiles away, so no funnel forms). A 7x7 game never ran past
     36 plies in the same sweep. The mitigation is a bot-balance decision, and 0369
     says report those first, so nothing here is changed: see the staged reply. */
  var _revealMul = advFeatNum("revealMul", 1.0);
  var _splitMinAdd = advFeatNum("splitMinAdd", 0);
  var _townFloor = advFeatNum("townFloor", 0);
  window.__splitCap = advFeatNum("splitCap", 2);
  window.__splitEnd = advFeatNum("splitEnd", 12);
  var W = W0;
  var _fMul = advTuneNum("funnel", advFeatNum("funnelScale", 8)), _rMul = advTuneNum("reveal", 1), _tMul = advTuneNum("town", 1);
  // adaptive funnel: expand while the enemy capital is far, then commit every
  // stack to it once one of ours is within reach of the walls.
  if (ADV_FEAT.funnelAdaptive) {
    var _g = foeCapitalKnown(side), _near = 99;
    if (_g) {
      Object.keys(S.tiles).forEach(function (id) {
        var t = S.tiles[id];
        if (t.owner === side && movable(t) > 0) _near = Math.min(_near, manhattan(id, _g));
      });
    }
    _fMul = (_g && _near <= 3) ? advFeatNum("rushFunnel", 10) : advFeatNum("calmFunnel", 1.5);
  }
  if (_revealMul !== 1.0 || _splitMinAdd || (_townFloor && W0.town < _townFloor) || ADV_FEAT.noScout || ADV_FEAT.noTreasure ||
      _fMul !== 1 || _rMul !== 1 || _tMul !== 1 || ADV_FEAT.cartoEarly || ADV_FEAT.rusherOrder || ADV_FEAT.funnelAdaptive) {
    W = {};
    for (var wk in W0) W[wk] = W0[wk];
    if (_townFloor && W0.town < _townFloor) W.town = _townFloor;
    if (ADV_FEAT.noScout) W.split = 0;
    if (ADV_FEAT.noTreasure) W.treasurePull = 0;
    if (_revealMul !== 1.0) W.reveal = Math.round(W0.reveal * _revealMul);
    if (_splitMinAdd) W.splitMin = W0.splitMin + _splitMinAdd;
    if (_fMul !== 1) W.funnel = Math.round(W0.funnel * _fMul);
    if (_rMul !== 1) W.reveal = Math.round(W0.reveal * _rMul);
    if (_tMul !== 1) W.town = Math.round(W0.town * _tMul);
    // 0362: the rush needs the enemy capital's location. Cartography is the only
    // early source of it under fog, so a rush archetype buys it right after its
    // identity tech instead of fifth.
    if (ADV_FEAT.rusherOrder) {
      // a rush buys movement and money first: Logistics (two-tile marches) then
      // Banking, then the identity techs. Declared as a policy change.
      W.research = ["logistics", "banking", "cartography", "smithing", "fortification", "siege"];
    }
    if (ADV_FEAT.cartoEarly && S.fogOn !== false) {
      var ord = W.research.filter(function (t) { return t !== "cartography"; });
      ord.splice(Math.min(1, ord.length), 0, "cartography");
      W.research = ord;
    }
  }

  // ---- research discipline + town-strike exception (0359/0361, unchanged) --
  function researchPlan() {
    return W.research.filter(function (t) { return t !== "cartography" || capsFogInPlay(); });
  }
  function techPriority() {
    var order = researchPlan();
    for (var pi = 0; pi < order.length; pi++) {
      if (!hasTech(side, order[pi])) return order[pi];
    }
    return null;
  }
  function strikeCandidate() {
    var bestId = null, bestReach = 9;
    for (var id in S.tiles) {
      var t = S.tiles[id];
      if (t.terrain !== "town" || t.owner === side) continue;
      if (!isRevealed(side, id)) continue;
      var need = defenseOf(t) - siegeBonus(side, t);
      if (need < 1) need = 1;
      var reach = 9, force = 0;
      for (var sid in S.tiles) {
        var st = S.tiles[sid];
        if (st.owner !== side) continue;
        var d = manhattan(sid, id);
        var m = movable(st);
        if (d <= 2 && m > force) force = m;
        if (d < reach) reach = d;
      }
      if (reach > 2 || force < need) continue;
      if (reach < bestReach) { bestReach = reach; bestId = id; }
    }
    return bestId;
  }
  var prio = techPriority();
  var prioCost = prio ? TECHS[prio].cost : 0;
  var prioIncome = incomeFor(side);
  var prioShort = prio ? Math.max(0, prioCost - S.gold[side]) : 0;
  var noLeapfrog = false;
  var saveForPrio = false;
  var prioReserve = Math.max(0, prioCost - prioIncome);
  var strikeNow = (W.town > 0 && !!prio && !S.winner) ? strikeCandidate() : null;

  // ---- 0362 (4): the town contest runs all game --------------------------
  // Same winnability gate as 0332 (a militia wall is never fed), but no
  // ply<=10 window: a town that becomes takeable at ply 14 is still income.
  var townTargets = [];
  if (W.town > 0 && !S.winner && (ADV_FEAT.townAll || S.ply <= 10)) {
    var biggest = 0;
    Object.keys(S.tiles).forEach(function (id) {
      if (S.tiles[id].owner === side) biggest = Math.max(biggest, movable(S.tiles[id]));
    });
    if (biggest > 0) Object.keys(S.tiles).forEach(function (id) {
      var tt = S.tiles[id];
      if (tt.terrain !== "town" || tt.owner === side) return;
      if (!isRevealed(side, id)) return;
      if (defenseOf(tt) > biggest + 1 + siegeBonus(side, tt)) return;
      townTargets.push(id);
    });
  }

  // ---- build / research: identical to 0359/0361 ---------------------------
  function buildOne() {
    var sites = buildSites(side);
    if (!sites.length) return false;
    sites.sort(function (a, b) {
      return buildScore(side, a, foe, W) - buildScore(side, b, foe, W);
    });
    return doBuild(side, sites[0], 1);
  }
  function buildRest() {
    var n = 0, g = 0;
    while (S.gold[side] >= ARMY_COST && g++ < 20 && !S.winner) {
      if (!buildOne()) break;
      n++;
    }
    return n;
  }
  function researchOne() {
    if (noLeapfrog) {
      if (canResearch(side, prio)) { doResearch(side, prio); return true; }
      return false;
    }
    var order = researchPlan();
    for (var ri = 0; ri < order.length; ri++) {
      if (S.winner) break;
      if (canResearch(side, order[ri])) { doResearch(side, order[ri]); return true; }
    }
    return false;
  }
  function buildRestKeeping(reserve) {
    var n = 0, g = 0;
    while (S.gold[side] >= ARMY_COST && S.gold[side] - ARMY_COST >= reserve && g++ < 20 && !S.winner) {
      if (!buildOne()) break;
      n++;
    }
    return n;
  }
  if (W.buildOrder === "research") { researchOne(); buildRest(); }
  else if (W.buildOrder === "one") {
    if (prio && canResearch(side, prio)) {
      doResearch(side, prio);
      prio = techPriority();
      prioCost = prio ? TECHS[prio].cost : 0;
      prioIncome = incomeFor(side);
      prioReserve = Math.max(0, prioCost - prioIncome);
    }
    if (S.gold[side] >= ARMY_COST && !S.winner) buildOne();
    prioShort = prio ? Math.max(0, prioCost - S.gold[side]) : 0;
    noLeapfrog = !!prio && !S.winner && prioShort > 0 && prioShort <= prioIncome;
    saveForPrio = noLeapfrog && !strikeNow;
    researchOne();
    if (saveForPrio) buildRestKeeping(prioReserve); else buildRest();
  }
  else buildRest();

  if (S.winner) return;

  function movableStacks() {
    return Object.keys(S.tiles).filter(function (id) {
      return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
    }).sort(function (a, b) { return S.tiles[b].armies - S.tiles[a].armies; });
  }
  function bestSupport(excludeId, toId) {
    var help = 0, helpId = null;
    neighbors(toId).forEach(function (m) {
      if (m === excludeId) return;
      var mt = S.tiles[m];
      if (mt && mt.owner === side && movable(mt) > help) { help = movable(mt); helpId = m; }
    });
    return helpId;
  }

  // ---- phase 1: anticipatory defence (0362, criterion 3) ------------------
  // A revealed enemy stack within two tiles of an owned town or the capital is
  // a known threat: its owner moves next. Garrison it -- move a stack onto the
  // stronghold, or one step along the path if it cannot arrive this turn --
  // BEFORE the attack phase, so defence is not an afterthought to contact.
  var committed = {};
  if (ADV_HARD_OFF[side] !== true && ADV_FEAT.defend) {
    var holds = Object.keys(S.tiles).filter(function (id) {
      var t = S.tiles[id];
      return t.owner === side && (t.terrain === "capital" || t.terrain === "town");
    });
    holds.forEach(function (hid) {
      if (S.winner) return;
      var h = S.tiles[hid];
      var threat = 0, threatId = null;
      Object.keys(S.tiles).forEach(function (eid) {
        var et = S.tiles[eid];
        if (!et.owner || et.owner === side || et.owner === "neutral") return;
        if (!isRevealed(side, eid) || et.armies <= 0) return;
        if (manhattan(eid, hid) > 2) return;
        if (et.armies > threat) { threat = et.armies; threatId = eid; }
      });
      if (!threat) return;
      var defence = defenseOf(h);
      // Support already on the stronghold is part of its defence; a stack one
      // tile away can join the defence next turn.
      var near = 0;
      neighbors(hid).forEach(function (n) {
        var nt = S.tiles[n];
        if (nt && nt.owner === side && nt.terrain !== "capital" && nt.terrain !== "town") near += movable(nt);
      });
      if (threat <= defence + near * 0.6) return;   // it can hold as it stands
      // Nearest uncommitted stack that can actually help.
      var mine = movableStacks().filter(function (id) {
        return !committed[id] && S.tiles[id].terrain !== "capital" && S.tiles[id].terrain !== "town";
      });
      if (!mine.length) return;
      mine.sort(function (a, b) { return manhattan(a, hid) - manhattan(b, hid); });
      var from = mine[0];
      var t = S.tiles[from];
      if (manhattan(from, hid) === 1) {
        doMove(side, from, hid, movable(t), null);
        committed[from] = true; committed[hid] = true;
        return;
      }
      var step = null, bestD = manhattan(from, hid);
      neighbors(from).forEach(function (n) {
        var nt = S.tiles[n];
        if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
        var d = manhattan(n, hid);
        if (d < bestD) { bestD = d; step = n; }
      });
      if (step) {
        doMove(side, from, step, movable(t), null);
        committed[from] = true; committed[step] = true;
      }
    });
  }

  // ---- phase 2: EV-gated assault + massing (criteria 1 and 2) -------------
  var stacks = movableStacks();
  var held = {};
  // The strike pass (0332's town exception) still runs first, but through the
  // same gate: it converges on the town and only assaults when the odds clear.
  if (strikeNow) {
    var mine = Object.keys(S.tiles).filter(function (id) {
      return S.tiles[id].owner === side && movable(S.tiles[id]) > 0 && !committed[id];
    }).sort(function (a, b) { return manhattan(a, strikeNow) - manhattan(b, strikeNow); });
    var adj = mine.filter(function (id) { return manhattan(id, strikeNow) === 1; });
    var sTarget = S.tiles[strikeNow];
    var winStack = null, winSupport = null, winScore = -1e9;
    adj.forEach(function (id) {
      var sup = bestSupport(id, strikeNow);
      var force = movable(S.tiles[id]) + (sup ? movable(S.tiles[sup]) : 0);
      var odds = advOdds(side, id, strikeNow, force, sup);
      var vs = advTileValue(sTarget);
      var score = odds.pw * vs + (odds.ed - (force - odds.ea));
      // 0332's town-strike exception is a cheap opening grab: a militia-1 town
      // inside the first six plies is worth an uneven assault (4 gold a turn for
      // the rest of the game). Every later strike is held to the same EV gate and
      // no-feed ratio as any other assault.
      var earlyGrab = sTarget.terrain === "town" && defenseOf(sTarget) <= 1 && S.ply <= 6;
      var gate = (sTarget.terrain === "capital") ? 0.45 : (earlyGrab ? 0 : advFeatNum("gate", G.gate));
      // 0370 (Nova 0362 finding 1): the strike pass never enforced the no-feed ratio,
      // so a town that had grown past militia 1 could still be hit under `minRatio`
      // times its defence -- the exact bypass Nova flagged. The militia-1 opening grab
      // is the one documented exception; every other strike is held to the ratio the
      // generic assault path already applies.
      if (!earlyGrab && sTarget.terrain !== "capital") {
        var mrStrike = advFeatNum("minRatio", 1.5);
        if (mrStrike && force < mrStrike * defenseOf(sTarget)) return;
      }
      if (odds.pw >= gate && score > winScore) { winScore = score; winStack = id; winSupport = sup; }
    });
    if (winStack) {
      doMove(side, winStack, strikeNow, movable(S.tiles[winStack]), winSupport);
      committed[winStack] = true; committed[strikeNow] = true;
      strikeNow = null;
    } else if (adj.length) {
      // hold the siege line: bring the nearest reserve alongside, exactly once
      var hold = adj[0];
      for (var mi = 0; mi < mine.length; mi++) {
        var mid = mine[mi];
        if (mid === hold || manhattan(mid, strikeNow) > 2) continue;
        if (manhattan(mid, hold) === 1) {
          doMove(side, mid, hold, movable(S.tiles[mid]), null);
          committed[mid] = true; committed[hold] = true;
          break;
        }
      }
    } else if (mine.length) {
      // converge: the nearest stack takes one step toward the town and is spent
      var sFrom = mine[0], sStep = null, sBest = manhattan(sFrom, strikeNow);
      neighbors(sFrom).forEach(function (n) {
        var nt = S.tiles[n];
        if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
        var d = manhattan(n, strikeNow);
        if (d < sBest) { sBest = d; sStep = n; }
      });
      if (sStep) {
        doMove(side, sFrom, sStep, movable(S.tiles[sFrom]), null);
        committed[sFrom] = true; committed[sStep] = true;
      }
    }
  }

  stacks.forEach(function (id) {
    if (S.winner || committed[id]) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    // 0370 (Nova 0362 finding 2): evaluate the force that is actually SENT. A
    // garrisoning archetype leaves one army behind when it leaves a town it owns,
    // so modelling `myCount` let a stack cross both the EV gate and the minRatio
    // gate on armies it never sends.
    var send = garrisonCount(t, side, myCount, W);
    var ns = neighbors(id);
    var best = null, bestSupportId = null, bestScore = -1e9;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (!(isAttackTarget(nt, side) && isRevealed(side, n))) return;
      var sup = bestSupport(id, n);
      var force = send + (sup ? movable(S.tiles[sup]) : 0);
      var odds = advOdds(side, id, n, force, sup);
      var vs = advTileValue(nt);
      var score = odds.pw * vs + (odds.ed - (force - odds.ea));
      var gate = advFeatNum("capGate", 0.45);   // a capital kill ends the game
      if (nt.terrain !== "capital") {
        gate = advFeatNum("gate", G.gate) * advFeatNum("gateScale", 1.0);
        // a town that grows at the end of this ply is worth a thinner margin:
        // waiting strictly worsens the position by one militia.
        if (nt.terrain === "town" && (S.ply % TOWN_GROWTH_TURNS) === TOWN_GROWTH_TURNS - 1) gate -= G.growBonus;
      }
      if (odds.pw < gate || score <= 0) return;
      // 0362 (2): never feed a stronghold piecemeal. An assault whose force is
      // under `minRatio` times the defence is not worth the armies it burns,
      // unless it is a capital kill or the town grows before the next turn.
      var mr = advFeatNum("minRatio", 1.5);
      if (mr && nt.terrain !== "capital") {
        var grows = nt.terrain === "town" && (S.ply % TOWN_GROWTH_TURNS) === TOWN_GROWTH_TURNS - 1;
        // a town that grows this ply may be hit thinner -- but never at feeding
        // depth: the growth exception buys one militia, not a wasted stack.
        var need = grows ? Math.min(mr, 1.25) : mr;
        if (force < need * defenseOf(nt)) return;
      }
      // prefer the best value, then the best odds
      var key = score + odds.pw * 0.01;
      if (key > bestScore) { bestScore = key; best = n; bestSupportId = sup; }
    });
    if (best) {
      doMove(side, id, best, send, bestSupportId);
      committed[id] = true; committed[best] = true;
      return;
    }
    // Massing hold: adjacent to a stronghold that is not yet winnable alone but
    // WOULD be once the stacks within two tiles arrive -- hold and let them come
    // instead of feeding the assault piecemeal or wandering off.
    var massTarget = null;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (!(isAttackTarget(nt, side) && isRevealed(side, n))) return;
      if (nt.terrain !== "town" && nt.terrain !== "capital") return;
      if (nt.terrain === "capital") return;         // the funnel already converges
      var potential = myCount;
      Object.keys(S.tiles).forEach(function (m) {
        if (m === id) return;
        var mt = S.tiles[m];
        if (!mt || mt.owner !== side || movable(mt) <= 0) return;
        if (manhattan(m, n) <= 2) potential += movable(mt);
      });
      if (potential <= myCount) return;
      var odds2 = advOdds(side, id, n, potential, null);
      if (odds2.pw >= G.gate) massTarget = n;
    });
    if (massTarget && ADV_FEAT.mass) { held[id] = true; }
  });

  // ---- phase 3: claim, split, then the remainder's normal move ------------
  // Same shape as 0359/0361 (treasure claim, split-scout, two-tile Logistics
  // march, weighted step, anti-stall) with the all-game town pull and a mass
  // attraction toward the town the held stacks are waiting on.
  var massPoint = null;
  Object.keys(held).forEach(function (id) {
    neighbors(id).forEach(function (n) {
      var nt = S.tiles[n];
      if (nt && nt.terrain === "town" && nt.owner !== side && isRevealed(side, n)) massPoint = n;
    });
  });

  stacks.forEach(function (id) {
    if (S.winner || committed[id] || held[id]) return;
    var t = S.tiles[id];
    if (!t || t.owner !== side || movable(t) <= 0) return;
    var myCount = movable(t);
    var ns = neighbors(id);
    var goal = foeCapitalKnown(side);

    if (ADV_TREASURE) {
      for (var i = 0; i < ns.length; i++) {
        var tn = S.tiles[ns[i]];
        if (tn && tn.treasure && isRevealed(side, ns[i]) && !isAttackTarget(tn, side)) {
          doMove(side, id, ns[i], garrisonCount(t, side, myCount, W), null);
          return;
        }
      }
    }

    function advScore(n, cnt) {
      if (cnt === undefined) cnt = myCount;
      var isScoutStack = detourEnabled(side) && cnt <= 2 && !(t.terrain === "town" && t.owner === side);
      var v = stepScore(n, side, foe, W, strikeNow, townTargets);
      if (massPoint && manhattan(n, massPoint) < manhattan(id, massPoint)) v += 6;
      if (!isScoutStack) {
        if (S.fogOn === false) v += treasurePull(n, id, side, W);
        return v;
      }
      var g = foeCapitalKnown(side);
      if (g) v += W.funnel * manhattan(n, g);
      v += treasurePull(n, id, side, W);
      if (S.fogOn !== false) {
        var flips = isRevealed(side, n) ? 0 : 1;
        neighbors(n).forEach(function (m) { if (S.tiles[m] && !isRevealed(side, m)) flips++; });
        v += 12 * flips - 3 * nearestUnseen(side, n);
      }
      return v;
    }

    if (detourEnabled(side) && W.split > 0 && !S.winner) {
      var mStep = null, mScore = advScore(id);
      ns.forEach(function (n) {
        var mt = S.tiles[n];
        if (!mt || (isAttackTarget(mt, side) && isRevealed(side, n))) return;
        var sc = advScore(n, myCount);
        if (sc > mScore) { mScore = sc; mStep = n; }
      });
      var sp = splitScoutTarget(id, side, W, mStep);
      if (sp && doMove(side, id, sp.to, sp.count, null)) {
        S.splitCount = S.splitCount || {};
        S.splitCount[side] = (S.splitCount[side] || 0) + 1;
        S.splitLog = S.splitLog || [];
        S.splitLog.push({ side: side, from: id, to: sp.to, count: sp.count, ply: S.ply });
        t = S.tiles[id];
        if (!t || t.owner !== side) return;
        myCount = movable(t);
        if (myCount <= 0) return;
      }
    }

    if (ADV_LOGISTICS_TWO && goal && hasTech(side, "logistics")) {
      var dests = moveDestinationsView(id, side);
      var best2 = null, best2Score = advScore(id);
      Object.keys(dests).forEach(function (n) {
        if (dests[n] !== 2) return;
        var nt = S.tiles[n];
        if (!nt || (isAttackTarget(nt, side) && isRevealed(side, n))) return;
        var sc2 = advScore(n);
        if (sc2 > best2Score) { best2Score = sc2; best2 = n; }
      });
      if (best2 && doMove(side, id, best2, garrisonCount(t, side, myCount, W), null)) return;
      // 0371: the view cannot see a hidden garrison, so a two-tile plan onto a
      // face-down tile can be refused by the engine's legality check (the tile is
      // in fact held). Falling through -- instead of returning on the failed
      // move -- keeps the stack's turn: it takes the best legal one-tile step
      // below rather than standing still. Standing still is what made a single
      // refused plan permanent: every ply re-planned the same illegal jump and
      // abandoned the turn, so the mass never advanced and the frontier stayed
      // thin (the measured fog-on deadlock). The planner still reads only the
      // view; the fallback is the ordinary one-tile path, not a retry with
      // hidden knowledge.
      t = S.tiles[id];
      if (!t || t.owner !== side) return;
      myCount = movable(t);
      if (myCount <= 0) return;
    }

    var stay = advScore(id);
    var best = null, bestScore = stay;
    ns.forEach(function (n) {
      var nt = S.tiles[n];
      if (isAttackTarget(nt, side) && isRevealed(side, n)) return;
      var score = advScore(n);
      if (score > bestScore) { bestScore = score; best = n; }
    });
    if (!best) {
      var legal = ns.filter(function (n) {
        var nt = S.tiles[n];
        return !(isAttackTarget(nt, side) && isRevealed(side, n));
      });
      if (!legal.length) return;
      legal.sort(function (a, b) { return advScore(b) - advScore(a); });
      best = legal[0];
    }
    if (best) doMove(side, id, best, garrisonCount(t, side, myCount, W), null);
  });
}

// A build site is better the closer it is to the front and the more it is worth
// (an owned town is an income engine, so the archetype can weight it).
function buildScore(side, id, foe, W) {
  var t = S.tiles[id];
  var goal = foeCapitalKnown(side);
  // 0335: while the foe capital is face-down, the frontier (nearest unrevealed
  // tile) replaces it as the "front"; nothing hidden is read.
  var s = goal ? manhattan(id, goal) : nearestUnseen(side, id);
  if (t.terrain === "town" && t.owner === side) s -= W.town / 2;
  if (t.terrain === "capital") s -= 1;
  return s;
}

// Economist and balanced leave a garrison behind when a stack leaves a town it
// owns; the other archetypes take the whole stack.
function garrisonCount(t, side, myCount, W) {
  var c = myCount;
  if (W.garrison && t && t.terrain === "town" && t.owner === side && myCount > 1) c = myCount - 1;
  // 0362 home guard: the capital never empties its walls to join a march. A rush
  // wins by arriving at an unguarded capital, so two armies always stay home.
  if (window.__homeGuard && t && t.terrain === "capital" && t.owner === side) {
    c = Math.min(c, Math.max(1, t.armies - 2));
  }
  return c;
}

// 0359: what a step from `fromId` to `n` earns by closing on a treasure the side
// may legally know about -- scouted (isRevealed) or on a Cartography map
// (isMapped); an unseen, unmapped tile contributes nothing, so no hidden
// contents are ever read. Only PROGRESS pays (dn < dc), so a stack cannot camp
// beside a treasure for score, and `treasureRange` caps how far off the line a
// detour is considered at all. Called only for the forager stack.
function treasurePull(n, fromId, side, W, reachOverride) {
  if (!(W.treasurePull > 0) || !detourEnabled(side)) return 0;
  var reach = reachOverride || W.treasureRange || 3, best = 0;
  Object.keys(S.tiles).forEach(function (tid) {
    var tt = S.tiles[tid];
    if (!tt || !tt.treasure) return;
    if (tt.owner === side) return;      // already ours (a held relic) -- nothing to claim
    if (!(isRevealed(side, tid) || isMapped(side, tid))) return;
    var dn = manhattan(n, tid);
    if (dn > reach) return;
    var dc = fromId ? manhattan(fromId, tid) : dn + 1;
    if (dn >= dc) return;
    var b = W.treasurePull * (dc - dn);
    if (b > best) best = b;
  });
  return best;
}

// 0359: is a treasure this side may legally know about within the pull's reach of
// `fromId`? The scout uses it to stay home: a known treasure outranks exploring,
// so the scouting bonus is suppressed while one is in reach.
function treasureInReach(fromId, side, W) {
  if (!(W.treasurePull > 0) || !detourEnabled(side)) return false;
  var reach = W.treasureRange || 3, found = false;
  Object.keys(S.tiles).forEach(function (tid) {
    if (found) return;
    var tt = S.tiles[tid];
    if (!tt || !tt.treasure || tt.owner === side) return;
    if (!(isRevealed(side, tid) || isMapped(side, tid))) return;
    if (manhattan(fromId, tid) <= reach) found = true;
  });
  return found;
}

// 0359 iteration 2: the split-scout. A stack with armies to spare peels 1-2 off
// toward a treasure it may legally know about (revealed or mapped, either fog
// mode) or, under fog, toward the nearest unseen tile -- the explorer's opening
// habit, applied to the bot's own army. Every read is legality-gated: an unseen
// tile contributes its geometry only, never its contents, and a treasure counts
// only when it is revealed or on a Cartography map. `mainStep` is the step the
// main body is about to take; the scout must go somewhere else, or the split
// buys nothing. Returns {to, count} or null.
function splitScoutTarget(fromId, side, W, mainStep) {
  if (!detourEnabled(side) || !(W.split > 0)) return null;
  var t = S.tiles[fromId];
  if (!t || t.owner !== side) return null;
  if (movable(t) < (W.splitMin || 5)) return null;
  if (S.ply > (window.__splitEnd || 12)) return null;                       // early game only
  if ((S.splitCount && S.splitCount[side]) >= (window.__splitCap || 2)) return null;   // cap: 2 per side
  var best = null, bestScore = 0;
  neighbors(fromId).forEach(function (n) {
    var nt = S.tiles[n];
    if (!nt) return;
    if (mainStep && n === mainStep) return;          // the main move covers it
    if (isAttackTarget(nt, side) && isRevealed(side, n)) return;  // never a suicide step
    var sc = treasurePull(n, fromId, side, W);        // progress toward a known treasure
    if (nt.treasure && !nt.owner && (isRevealed(side, n) || isMapped(side, n))) sc += 40;
    if (S.fogOn !== false) {
      var unseen = isRevealed(side, n) ? 0 : 1;
      neighbors(n).forEach(function (m) { if (S.tiles[m] && !isRevealed(side, m)) unseen++; });
      sc += 6 * unseen - 2 * nearestUnseen(side, n);
    }
    if (sc > bestScore) { bestScore = sc; best = n; }
  });
  if (!best) return null;
  // Always leave at least three armies on the main tile, so the split creates a
  // scout without turning the army itself into one.
  var count = Math.min(W.split, movable(t) - 3);
  if (count <= 0) return null;
  return { to: best, count: count };
}

// How good it is for `side` to stand on tile `n`. Everything that is not the
// funnel term is archetype weight; every read of a tile's contents is gated by
// isRevealed, so an unrevealed tile contributes only the geometry of not having
// seen it yet (its own existence is known -- it is drawn face-down).
function stepScore(n, side, foe, W, strikeTile, townTargets) {
  var t = S.tiles[n];
  if (!t) return -1e9;
  // 0335: the funnel only exists once the foe capital is known; until then the
  // reveal weight below is the whole outward pressure, so a bot explores rather
  // than beelining at a tile it has never seen.
  var goal = foeCapitalKnown(side);
  var s = goal ? -W.funnel * manhattan(n, goal) : -2 * nearestUnseen(side, n);
  // 0332: while a strike window is open, the striking town outranks the funnel.
  if (strikeTile) s -= W.funnel * manhattan(n, strikeTile) / 2;
  // revealing: stepping here and the ring around it lifts the fog
  var unseen = isRevealed(side, n) ? 0 : 1;
  neighbors(n).forEach(function (m) { if (S.tiles[m] && !isRevealed(side, m)) unseen++; });
  // 0332: a money engine scouts for income -- while it has no town in sight the
  // Economist looks a tile further than its base reveal weight.
  var revealW = (W.earlyReveal && S.ply <= 10) ? W.earlyReveal : W.reveal;
  s += revealW * unseen;
  // Everything below reads the tile's CONTENTS, so the reveal gate is the first
  // test in every branch -- a hidden tile contributes its geometry and nothing
  // else, not even an evaluation of what is on it.
  var seen = isRevealed(side, n);
  // 0332: the town contest. Only winnable, revealed, unclaimed towns inside the
  // early-game window are in the list (see aiAdvancedTurn), so this pulls a stack
  // onto the nearest one instead of feeding it to a militia wall.
  // 0359: the treasure pull has the town pull's shape, but its gate is the
  // knowledge rule itself: a treasure counts only if this side has scouted the
  // tile (isRevealed) or holds a Cartography map entry for it (isMapped). An
  // unseen, unmapped treasure contributes nothing -- no contents are read.
  if (seen && townTargets && townTargets.length) {
    var pull = 0;
    townTargets.forEach(function (tid) {
      var d = manhattan(n, tid);
      if (d > 4) return;
      var b = W.town * (5 - d);
      if (b > pull) pull = b;
    });
    s += pull;
  }
  if (seen) {
    // a revealed, empty town is free income -- the 0326 town-seeking that the
    // funnel-only movement never did
    if (t.terrain === "town" && t.owner !== side && defenseOf(t) === 0) s += W.town * 2;
    // regroup on an owned town (garrison duty)
    if (t.terrain === "town" && t.owner === side) s += W.town / 2;
    if (t.treasure) s += W.treasure;
    if (t.owner === side) s += 2;
  }
  return s;
}

async function runComputerTurn() {
  ui.busy = true; render();
  await sleep(450);
  aiTakeTurn(S.turn);
  render();
  await sleep(350);
  if (!S.winner) endPly();
  ui.busy = false; render();
}

