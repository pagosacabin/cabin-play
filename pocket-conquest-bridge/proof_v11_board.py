"""Proof for 0292 increment 1: the 7x7 board and town growth.

Run from pocket-conquest-bridge/ with:  python3 proof_v11_board.py

Each check prints PASS/FAIL with the numbers it measured, so the staged reply can
cite the output instead of a claim. Everything here is engine-direct (no server,
no network): this increment is the engine half of v1.1.
"""

from __future__ import annotations

import sys

import agent_core
import game_state
import pocket_conquest as pc

failures = 0


def check(name, fn):
    global failures
    try:
        detail = fn()
        print(f"PASS {name}" + (f" -- {detail}" if detail else ""))
    except AssertionError as exc:
        failures += 1
        print(f"FAIL {name} -- {exc}")
    except Exception as exc:  # noqa: BLE001 - a proof run reports, it does not crash
        failures += 1
        print(f"FAIL {name} -- {type(exc).__name__}: {exc}")


def full_round(pos):
    pos = pc.apply_move(pos, "END")
    return pc.apply_move(pos, "END")


def test_board_shape():
    pos = pc.initial_position()
    grid = pos["grid"]
    hills = {n for n, t in grid.items() if t["terrain"] == "hill"}
    towns = {t["town"]["name"]: t["town"]["militia"] for t in grid.values() if t["town"]}
    caps = {n: (t["capital"], t["armies"]) for n, t in grid.items() if t["capital"]}
    assert len(grid) == 49, f"tiles={len(grid)}"
    assert hills == {"B1", "C2", "D4", "F1", "A5", "D6", "G3"}, sorted(hills)
    assert towns == {"Northford": 1, "Crossroads": 2, "Southmere": 1, "Millbrook": 1}, towns
    assert len(caps) == 2 and {v[0] for v in caps.values()} == {"S", "R"}, caps
    # 0322: Nordhold (S) moves first in every mode, so Ember (R) — always the
    # second player — starts with one extra army at its capital (4 to 3).
    by_side = {side: armies for (side, armies) in caps.values()}
    assert by_side == {"S": 3, "R": 4}, caps
    rows = sorted(int(n[1]) for n in caps)
    assert rows[0] in (1, 2) and rows[1] in (6, 7), rows
    (a, b) = sorted(caps)
    dist = abs(pc.COLS.index(a[0]) - pc.COLS.index(b[0])) + abs(int(a[1]) - int(b[1]))
    assert dist >= 5, dist
    return f"49 tiles, capitals {sorted(caps)} {caps} (manhattan {dist}), 7 hills, 4 towns {sorted(towns)}"


def page_payload(pos):
    """The shape the page POSTs: its own board/tiles, gold and turn."""
    page = game_state.page_state_from_engine(pos)
    board = {
        name: {
            "terrain": tile["terrain"],
            "name": tile["name"],
            "owner": tile["owner"],
            "armies": tile["armies"],
            "ready": tile["armies"] - tile["immobile"],
        }
        for name, tile in page["tiles"].items()
    }
    return {"game": "pocket-conquest", "you": "nord", "turn": 1,
            "gold": page["gold"], "board": board}


def test_adapter_roundtrip_7x7():
    pos = pc.initial_position()
    page = page_payload(pos)
    assert len(page["board"]) == 49, len(page["board"])
    capitals = game_state.capital_mapping_from_page(page)
    back = game_state.engine_position_from_page(page, "S", capitals)
    assert len(back["grid"]) == 49, len(back["grid"])
    assert back["grid"]["B2"]["capital"] == "S" and back["grid"]["F6"]["capital"] == "R"
    assert back["gold"] == {"S": 10, "R": 10}
    return "page payload 49 tiles -> engine position 49 tiles, capitals B2/F6 preserved"


def test_legacy_6x5_still_loads():
    old = pc.initial_position("v1.0")
    assert len(old["grid"]) == 30, len(old["grid"])
    page = page_payload(old)
    assert len(page["board"]) == 30, len(page["board"])
    capitals = game_state.capital_mapping_from_page(page)
    back = game_state.engine_position_from_page(page, "S", capitals)
    assert len(back["grid"]) == 30, len(back["grid"])
    assert back["grid"]["B5"]["capital"] == "S" and back["grid"]["E1"]["capital"] == "R"
    # The corner behaves as it always did: F5 has no G5 neighbour.
    assert pc._neighbors_in(back["grid"], "F5") == ["F4", "E5"], pc._neighbors_in(back["grid"], "F5")
    moves = pc.legal_moves(back)
    assert moves and moves[-1] == "END", moves[-3:]
    return f"30 tiles, capitals B5/E1, F5 neighbours {pc._neighbors_in(back['grid'], 'F5')}, legal moves {len(moves)}"


def test_ragged_board_refused():
    pos = pc.initial_position()
    del pos["grid"]["G7"]
    try:
        pc.normalise_position(pos)
    except ValueError as exc:
        return f"48-tile board refused: {exc}"
    raise AssertionError("a 48-tile board was accepted")


def test_growth_on_turn_three():
    pos = pc.initial_position()
    # 0392 iteration 8: every barbarian stack marches now, so a camp that takes a
    # town would change the militia this test is about. Clear them to isolate the
    # growth cadence (barbarian behaviour has its own proof).
    for tile in pos["grid"].values():
        tile["barbarians"] = 0
        tile["camp"] = False
    start = {n: t["town"]["militia"] for n, t in pos["grid"].items() if t["town"]}
    pos = full_round(full_round(pos))
    assert pos["turn"] == 3, pos["turn"]
    after = {n: t["town"]["militia"] for n, t in pos["grid"].items() if t["town"]}
    expected = {n: min(4, m + 1) for n, m in start.items()}
    assert after == expected, f"{start} -> {after}"
    return f"turn 3: {start} -> {after}"


def test_growth_caps_and_repeats():
    pos = pc.initial_position()
    for tile in pos["grid"].values():  # see test_growth_on_turn_three
        tile["barbarians"] = 0
        tile["camp"] = False
    militias = []
    for _ in range(9):  # growth on turns 3, 6 and 9
        pos = full_round(pos)
        militias.append({n: t["town"]["militia"] for n, t in pos["grid"].items() if t["town"]})
    assert pos["turn"] == 10, pos["turn"]
    assert all(m == 4 for m in militias[8].values()), militias[8]  # capped, never above 4
    assert militias[0] == {"D1": 1, "E3": 1, "C5": 1, "G5": 2}, militias[0]  # turn 2: no growth
    assert militias[1] == {"D1": 2, "E3": 2, "C5": 2, "G5": 3}, militias[1]  # turn 3: +1
    assert militias[8] == {"D1": 4, "E3": 4, "C5": 4, "G5": 4}, militias[8]
    return f"militia by turn 10 (growth on 3, 6, 9): {militias[8]}"


def test_prompt_names_the_new_board():
    pos = pc.initial_position()
    text = agent_core.build_prompt(pos, pc.legal_moves(pos))
    assert "7x7 grid (A-G,1-7)" in text, text.splitlines()[0][:120]
    old = agent_core.build_prompt(pc.initial_position("v1.0"), ["END"])
    assert "6x5 grid (A-F,1-5)" in old, old.splitlines()[0][:120]
    # The reply grammar accepts a 7x7 move and still refuses an 8th column.
    assert agent_core.parse_reply("M G7 G6 2", ["M G7 G6 2"]) == "M G7 G6 2"
    assert agent_core.parse_reply("M H7 G6 2", ["END"]) is None
    return "prompt says 7x7 (A-G,1-7) for a v1.1 board and 6x5 (A-F,1-5) for a v1.0 one"


def main() -> int:
    check("board_shape", test_board_shape)
    check("adapter_roundtrip_7x7", test_adapter_roundtrip_7x7)
    check("legacy_6x5_still_loads", test_legacy_6x5_still_loads)
    check("ragged_board_refused", test_ragged_board_refused)
    check("growth_on_turn_three", test_growth_on_turn_three)
    check("growth_caps_and_repeats", test_growth_caps_and_repeats)
    check("prompt_names_the_new_board", test_prompt_names_the_new_board)
    print(f"proof_v11_board total failures: {failures}")
    return failures


if __name__ == "__main__":
    sys.exit(1 if main() > 0 else 0)
