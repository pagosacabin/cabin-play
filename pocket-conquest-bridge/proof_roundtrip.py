#!/usr/bin/env python3
"""0300 round-trip regression: every state the engine produces must validate again.

The wedge this task fixes was a state the engine produced and then refused to
accept: `apply_move` handed back a tile that `normalise_position` rejects
("Tile C5 carries barbarians and cannot have an owner", "Neutral militia town
cannot have armies"). So the invariant is the engine validating its own output:

    pos' = apply_move(pos, move);  normalise_position(pos')   must not raise

Every `apply_move` return is checked, and because an END move runs
`barbarian_turn` and `_grow_towns` inside it, checking the return covers the
barbarian phase too -- the test also re-validates after an explicit
`barbarian_turn` call so that path is exercised on its own.

Random-move games, deterministic seeds, fixed layout (the v1.1 board).

    python3 proof_roundtrip.py [games] [max_plies] [seed0]

Exits 0 on 0 wedges; prints the wedge count and the first failing states.
"""

import random
import sys

import pocket_conquest as pc


def validate(pos, where, log):
    """Re-accept the engine's own state; return True when it validates."""
    try:
        pc.normalise_position(pos)
        return True
    except ValueError as exc:
        log.append((where, str(exc)))
        return False


def run_game(seed, max_plies):
    """Play one random-move game; return its wedge log (empty = clean)."""
    rng = random.Random(seed)
    pos = pc.initial_position()
    log = []
    for ply in range(max_plies):
        if pos.get("winner"):
            break
        moves = pc.legal_moves(pos)
        if not moves:
            break
        move = rng.choice(moves)
        try:
            pos = pc.apply_move(pos, move, rng)
        except ValueError as exc:  # an illegal move from legal_moves is a bug too
            log.append((f"seed {seed} ply {ply} apply {move}", str(exc)))
            return log
        if not validate(pos, f"seed {seed} ply {ply} after {move}", log):
            return log
        # Exercise the barbarian phase on its own as well, on a copy, so a
        # barbarian_turn that wedges is caught even on a board where no END
        # move happens to run it.
        probe = pos.copy()
        if any(t.get("barbarians", 0) > 0 for t in probe["grid"].values()):
            import copy
            probe = copy.deepcopy(pos)
            pc.barbarian_turn(probe, random.Random(seed * 1000003 + ply))
            if not validate(probe, f"seed {seed} ply {ply} after barbarian_turn", log):
                return log
    return log


def main():
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    max_plies = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    seed0 = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    wedges = []
    games_with_wedge = 0
    total_plies = 0
    for g in range(games):
        seed = seed0 + g
        log = run_game(seed, max_plies)
        total_plies += 0
        if log:
            games_with_wedge += 1
            wedges.extend(log[:2])
    print(f"games={games} max_plies={max_plies} seed0={seed0}")
    print(f"games_with_a_wedge={games_with_wedge} rate={games_with_wedge / games:.1%}")
    for where, msg in wedges[:10]:
        print(f"  WEDGE {where}: {msg}")
    print("RESULT: " + ("CLEAN (0 wedges)" if not wedges else f"{len(wedges)} wedge(s)"))
    return 0 if not wedges else 1


if __name__ == "__main__":
    sys.exit(main())
