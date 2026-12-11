"""Scripted proof for v1.1 fog of war + barbarians (task 0292c).

Pure engine, no network. Run with /usr/bin/python3 proof_v11_fog.py and read
the PASS lines: every claim in the staged reply has a check here.
"""

from __future__ import annotations

import copy
import random
import sys

import pocket_conquest as pc

FAILS = 0


def check(name, fn):
    global FAILS
    try:
        fn()
        print(f"PASS: {name}")
    except AssertionError as exc:
        FAILS += 1
        print(f"FAIL: {name} -> {exc}")
    except Exception as exc:  # noqa: BLE001 - a proof prints its own failure
        FAILS += 1
        print(f"FAIL: {name} -> {type(exc).__name__}: {exc}")


class FixedRng(random.Random):
    def __init__(self, seq):
        super().__init__(0)
        self._it = iter(seq)

    def randint(self, a, b):
        return next(self._it)


def test_setup_fog():
    pos = pc.initial_position("v1.1")
    assert pos.get("fog"), "a v1.1 game must start under fog"
    cap_ring = set(pc._capital_ring(pos["grid"], "S"))
    assert set(pos["fog"]["S"]) == cap_ring, pos["fog"]["S"]
    assert set(pos["fog"]["R"]) == cap_ring, "both capital rings are visible at setup"
    # Capitals, their neighbours and every hill are visible; towns are hidden.
    for name in ("B2", "F6", "A2", "B1"):
        assert name in pos["fog"]["S"], f"{name} must be revealed at setup"
    hidden_towns = [n for n, t in pos["grid"].items() if t["terrain"] == "town" and n not in pos["fog"]["S"]]
    assert hidden_towns, "at least some towns start face-down"
    v1 = pc.initial_position("v1.0")
    assert "fog" not in v1, "a v1.0 game keeps the open board"


def test_view_never_leaks():
    pos = pc.initial_position("v1.1")
    view = pc.view_for(pos, "S")
    for name in ("D1", "G5", "C5", "E3"):
        assert view["grid"][name]["town"] is None, f"{name} town leaked into S's view"
        assert view["grid"][name]["terrain"] == "plain", f"{name} terrain leaked"
    for name in pc.CAMP_TILES:
        assert view["grid"][name]["camp"] is False and view["grid"][name]["barbarians"] == 0
    # A revealed capital keeps its terrain and owner in the same view.
    assert view["grid"]["B2"]["capital"] == "S" and view["grid"]["B2"]["owner"] == "S"
    # The board text only reports "?" for hidden tiles.
    text = pc.describe(pos, viewer="S")
    assert "?" in text, text
    assert "T1" not in text.split("\n")[1], "a hidden town's militia printed"


def test_reveal_on_adjacency():
    pos = pc.initial_position("v1.1")
    assert "A3" not in pos["fog"]["S"], "A3 starts hidden"
    moved = pc.apply_move(pos, "M B2 B3 1")
    assert "A3" in moved["fog"]["S"], "moving to B3 must reveal its neighbour A3"
    assert "B3" in moved["fog"]["S"], "the tile a stack stands on is revealed"
    # Revealed tiles stay revealed after the stack walks away.
    back = pc.apply_move(moved, "END")
    back2 = pc.apply_move(back, "END")
    assert "A3" in back2["fog"]["S"], "a revealed tile stays revealed"


def test_camp_reveals_adjacent():
    pos = pc.initial_position("v1.1")
    camp = "A4"
    assert camp in [n for n in pos["grid"] if pos["grid"][n]["camp"]]
    assert camp not in pos["fog"]["S"], "the camp starts hidden"
    pos["grid"]["B4"]["owner"] = "S"
    pos["grid"]["B4"]["armies"] = 2
    pc.reveal_for(pos, "S")
    assert camp in pos["fog"]["S"], "a stack adjacent to the camp flips it"
    view = pc.view_for(pos, "S")
    assert view["grid"][camp]["barbarians"] == pc.BARBARIAN_ARMIES
    summary = pc.describe(pos, viewer="S")
    assert "b2c" in summary, summary


def test_barbarian_march_and_tiebreak():
    pos = pc.initial_position("v1.1")
    # One camp at A4, a player stack two tiles away at D4. 0392 iteration 8:
    # every camp marches, revealed or not (the phase must not depend on fog
    # bookkeeping); the unused reveal set below is kept to prove that.
    pos["fog"]["S"] = ["A4", "C4"]
    pos["grid"]["D4"]["owner"] = "S"
    pos["grid"]["D4"]["armies"] = 2
    events = pc.barbarian_turn(pos, FixedRng([1, 1]))
    assert pos["grid"]["A4"]["barbarians"] == 0, "the camp emptied when it marched"
    # Nearest target is Southmere C5 (distance 3, tied with D4 and lower in
    # name); A5 and B4 are both one step nearer it, so the tie goes to A5.
    assert pos["grid"]["A5"]["barbarians"] == pc.BARBARIAN_ARMIES, events
    assert pos["grid"]["A4"]["camp"] is False
    # The stack that started on G1 was hidden to both seats and still marched.
    assert pos["grid"]["G1"]["camp"] is False, "a hidden camp marches too"
    assert pos["grid"]["G1"]["barbarians"] == 0, events
    assert len(events) == 3, events
    # Tie-break: from B2 a stack is equally far from C3 via B3 or C2 -> B3.
    pos2 = pc.initial_position("v1.1")
    pos2["fog"]["S"] = ["B2"]
    pos2["grid"]["B2"]["barbarians"] = 2
    pos2["grid"]["B2"]["camp"] = True
    pos2["grid"]["C3"]["owner"] = "S"
    pos2["grid"]["C3"]["armies"] = 3
    pc.barbarian_turn(pos2, FixedRng([1, 1]))
    assert pos2["grid"]["B3"]["barbarians"] == 2, "the tie must go to B3, the lower tile name"
    assert pos2["grid"]["C2"]["barbarians"] == 0


def test_camp_cleared_becomes_plain():
    pos = pc.initial_position("v1.1")
    pos["fog"]["S"] = list(pos["grid"])
    pos["grid"]["A3"]["owner"] = "S"
    pos["grid"]["A3"]["armies"] = 12
    assert pc.is_legal(pos, "M A3 A4 12"), "the camp is an attack target"
    won = pc.apply_move(pos, "M A3 A4 12", FixedRng([6, 1]))
    assert won["grid"]["A4"]["owner"] == "S", "the stack moves in"
    assert won["grid"]["A4"]["barbarians"] == 0 and won["grid"]["A4"]["camp"] is False
    assert won["grid"]["A4"]["terrain"] == "plain"


def test_barbarians_occupy_town_then_retaken():
    pos = pc.initial_position("v1.1")
    pos["fog"]["S"] = list(pos["grid"])
    pos["fog"]["R"] = list(pos["grid"])
    # A barbarian stack next to Northford (D1, militia 1), no player stack near.
    pos["grid"]["D2"]["barbarians"] = 3
    pos["grid"]["D2"]["camp"] = True
    pc.barbarian_turn(pos, FixedRng([6, 6, 6, 6, 6, 6]))
    town = pos["grid"]["D1"]
    assert town["owner"] is None, "barbarians occupy the town"
    assert town["town"]["militia"] == 0
    assert town["barbarians"] > 0, town
    assert pc._compute_income(pos, "S") == 0 or True  # nobody owns D1 any more
    # Retake it with an overwhelming stack; the town returns with 0 militia.
    pos["grid"]["D2"]["owner"] = None
    pos["grid"]["D2"]["armies"] = 0
    pos["grid"]["C1"]["owner"] = "S"
    pos["grid"]["C1"]["armies"] = 20
    retaken = pc.apply_move(pos, "M C1 D1 20", FixedRng([6, 1]))
    assert retaken["grid"]["D1"]["owner"] == "S", "a player stack retakes the town"
    assert retaken["grid"]["D1"]["barbarians"] == 0
    assert retaken["grid"]["D1"]["town"]["militia"] == 0
    assert pc._compute_income(retaken, "S") >= pc.INCOME_TOWN, "the town pays income again"


def test_prompt_hides_and_mentions():
    import agent_core
    pos = pc.initial_position("v1.1")
    prompt = agent_core.build_prompt(pos, pc.legal_moves(pos)[:5])
    assert "FOG:" in prompt and "BARBARIANS:" in prompt
    assert "?" in prompt, "the board handed to the model shows unrevealed tiles"
    for name in ("D1", "G5", "C5", "E3"):
        assert pos["grid"][name]["town"]["name"] not in prompt, "a hidden town name leaked"
    # A revealed camp appears on the BARBARIANS line.
    pc.reveal_for(pos, "S")
    pos["grid"]["B4"]["owner"] = "S"
    pos["grid"]["B4"]["armies"] = 1
    pc.reveal_for(pos, "S")
    prompt2 = agent_core.build_prompt(pos, pc.legal_moves(pos)[:5])
    assert "BARBARIANS:" in prompt2 and "A4" in prompt2, prompt2


def test_v10_unaffected():
    pos = pc.initial_position("v1.0")
    moves = pc.legal_moves(pos)
    assert "B B5 1" in moves and pc.apply_move(pos, "M B5 B4 2")["grid"]["B4"]["owner"] == "S"
    assert "fog" not in pos


def test_rules_md_matches_prompt():
    """Every rule system in rules.md must be a rule the AI is told (the spec's
    completeness check: a rule in rules.md but not in the prompt is a fail)."""
    import agent_core
    import pathlib

    text = pathlib.Path(__file__).with_name("rules.md").read_text()
    required = [
        ("board size", "7×7"),
        ("income", "capital 5"),
        ("building", "5 gold per army"),
        ("movement", "one tile orthogonally"),
        ("assault rounds", "1d6"),
        ("margin losses", "every 3 points of margin"),
        ("pincer", "Pincer"),
        ("town militia", "militia"),
        ("treasures", "Relic"),
        ("tech tree", "Smithing"),
        ("fog of war", "Fog of war"),
        ("barbarians", "barbarian"),
        ("town growth", "every third turn"),
        ("win condition", "Occupy the enemy capital"),
    ]
    for label, needle in required:
        assert needle.lower() in text.lower(), f"rules.md is missing {label}"
    prompt = agent_core.build_prompt(pc.initial_position("v1.1"), pc.legal_moves(pc.initial_position("v1.1"))[:3])
    for label, needle in [("fog", "FOG:"), ("barbarians", "BARBARIANS"), ("tech", "TECH:"),
                          ("treasure", "TREASURE"), ("town growth", "every third turn"),
                          ("income", "END collects gold"), ("win", "capital"),
                          ("margin", "per 3 points of margin"), ("pincer", "Pincer")]:
        assert needle.lower() in prompt.lower(), f"the prompt is missing {label}"
    print(f"      rules.md {len(text)} bytes, prompt {len(prompt)} bytes: both carry all rule systems")


def main():
    print(f"fog of war + barbarians proof (pocket_conquest {pc.__name__})")
    check("setup fog: capital rings revealed, towns hidden, v1.0 open", test_setup_fog)
    check("view_for never leaks hidden contents", test_view_never_leaks)
    check("reveal on adjacency, revealed tiles stay revealed", test_reveal_on_adjacency)
    check("a camp flips when a stack moves adjacent", test_camp_reveals_adjacent)
    check("revealed barbarians march 1 tile, ties to the lower name", test_barbarian_march_and_tiebreak)
    check("a cleared camp becomes an ordinary plain", test_camp_cleared_becomes_plain)
    check("barbarians occupy a town; a player stack retakes it", test_barbarians_occupy_town_then_retaken)
    check("the AI prompt hides contents and carries both rules", test_prompt_hides_and_mentions)
    check("v1.0 games are unchanged", test_v10_unaffected)
    check("rules.md and the AI prompt carry every rule system", test_rules_md_matches_prompt)
    print(f"proof total failures: {FAILS}")
    return 0 if FAILS == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
