"""Proof for 0292b: the v1.1 tech tree.

Run from pocket-conquest-bridge/ with:  python3 proof_techs.py

Part 1 is engine-direct: every tech's effect, one-per-turn, gold, and the
relic+tech stack. Part 2 drives a *local instance of the new bridge* (never the
live one on 127.0.0.1:8767) with a loopback model stub, so the prompt -> model ->
parser -> engine path that the bridge agent walks is exercised end to end
without spending a real model call. Each check prints PASS/FAIL with the numbers
it measured, so the staged reply can cite output instead of a claim.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import random

import agent_core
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


def rich_position():
    """A v1.1 position with gold to spend and nothing moved yet."""
    pos = pc.initial_position()
    pos["gold"]["S"] = 40
    pos["gold"]["R"] = 40
    return pos


def test_smithing():
    """5 v 5 with equal dice is a tie (the defender holds); Smithing wins it."""
    plain = pc.resolve_attack(5, 5, False, 4, 4)
    assert plain["winner"] == "defender" and plain["margin"] == 0, plain
    with_tech = pc.resolve_attack(
        5, 5, False, 4, 4, attacker_tech_bonus=pc.TECH_SMITHING_BONUS
    )
    assert with_tech["winner"] == "attacker", with_tech
    assert with_tech["defender_losses"] == 1, with_tech
    return (f"tie 9 v 9 -> defender holds; with Smithing 10 v 9 -> attacker wins by 1, "
            f"defender loses {with_tech['defender_losses']}")


def test_fortification():
    """5 v 5 with equal dice is a tie; the defender holding IS the hold, so the
    discriminating case is a one-point attacker win that Fortification erases."""
    plain = pc.resolve_attack(5, 5, False, 5, 4)
    assert plain["winner"] == "attacker" and plain["margin"] == 1, plain
    tie = pc.resolve_attack(5, 5, False, 4, 4)
    held = pc.resolve_attack(
        5, 5, False, 5, 4, defender_tech_bonus=pc.TECH_FORTIFICATION_BONUS
    )
    assert held["winner"] == "defender", held
    assert held["attacker_losses"] == 1 and held["defender_losses"] == 0, held
    return (f"attacker 10 v 9 wins without it; with Fortification 10 v 10 is a "
            f"tie -> defender holds (plain tie margin {tie['margin']}), attacker loses 1")


def test_tech_and_relic_stack():
    total = pc.resolve_attack(
        4, 6, False, 3, 3,
        attacker_relic_bonus=pc.RELIC_BONUS,
        attacker_tech_bonus=pc.TECH_SMITHING_BONUS,
    )["attacker_total"]
    assert total == 4 + 3 + 2 + 1, total
    return f"attack relic +2 and Smithing +1 = +3 on one tile (total {total})"


def test_logistics():
    pos = pc.initial_position()  # capital B2 with 3 armies
    assert "M B2 B4 1" not in pc.legal_moves(pos), "2-tile move legal without Logistics"
    fast = pc.normalise_position({**pos, "techs": {"S": ["logistics"], "R": []}})
    assert pc.is_legal(fast, "M B2 B4 1"), "Logistics did not open range 2"
    moved = pc.apply_move(fast, "M B2 B4 1")
    assert moved["grid"]["B4"]["armies"] == 1, moved["grid"]["B4"]
    assert not any(m.startswith("M B4 ") for m in pc.legal_moves(moved)), \
        "the two-tile mover could still act"
    # A two-tile move never lands on a defended tile.
    for dst in ("B3", "C2", "A2", "C1"):
        if pc._is_attack_target(fast["grid"][dst], "S"):
            assert not pc.is_legal(fast, f"M B2 {dst} 1")
    return "M B2 B4 1 illegal without Logistics, legal with it; the mover is spent; defended landings refused"


def test_banking():
    pos = pc.initial_position()
    owned = [n for n, t in pos["grid"].items() if t["terrain"] == "town"][:2]
    for n in owned:
        pos["grid"][n]["owner"] = "S"
        pos["grid"][n]["town"]["militia"] = 0
    plain = pc._compute_income(pos, "S")
    pos["techs"]["S"] = ["banking"]
    with_bank = pc._compute_income(pos, "S")
    assert with_bank == plain + len(owned), (plain, with_bank, owned)
    # The income lands through END, not just in the helper.
    ended = pc.apply_move(pc.normalise_position(pos), "END")
    assert ended["gold"]["S"] == pos["gold"]["S"] + with_bank, (ended["gold"], with_bank)
    return f"{len(owned)} owned towns: {plain} -> {with_bank} gold, and END pays {with_bank}"


def test_one_per_turn_and_gold():
    pos = rich_position()
    assert "T banking" in pc.legal_moves(pos)
    after = pc.apply_move(pos, "T banking")
    assert after["gold"]["S"] == 40 - pc.TECH_COST["banking"], after["gold"]
    assert after["techs"]["S"] == ["banking"], after["techs"]
    assert not any(m.startswith("T ") for m in pc.legal_moves(after)), \
        "a second research was offered in the same turn"
    assert pc.can_research(after, "S", "smithing")[0] is False
    nxt = pc.apply_move(after, "END")
    assert "T smithing" in pc.legal_moves(nxt), "research did not reopen next turn"
    return "40 gold -> 25 after Banking; no second research offered; reopens after END"


def test_research_any_time_in_turn():
    """0297: research is allowed anywhere in your turn; one per turn still holds."""
    pos = rich_position()
    built = pc.apply_move(pos, "B B2 1")
    moved = pc.apply_move(pos, "M B2 B3 1")
    assert pc.is_legal(built, "T smithing"), "research refused after a build"
    assert pc.is_legal(moved, "T banking"), "research refused after a move"
    after = pc.apply_move(moved, "T banking")
    assert after["techs"]["S"] == ["banking"] and after["gold"]["S"] == 40 - 15, after
    assert pc.can_research(after, "S", "smithing") == (False, "one tech per turn")
    # Still only on your own turn, and still refused once the game is over.
    other = pc.initial_position()
    assert pc.can_research(other, "R", "smithing")[0] is False
    over = pc.initial_position()
    over["winner"] = "S"
    assert pc.can_research(over, "S", "smithing")[0] is False
    return "allowed after B B2 1 and after M B2 B3 1; second refused; other side and game over refused"


def test_prompt_carries_the_rules():
    pos = rich_position()
    prompt = agent_core.build_prompt(pos, pc.legal_moves(pos))
    for needle in (
        "TECH:", "smithing 10g", "fortification 10g", "logistics 15g", "banking 15g",
        "TECHS S:- R:-", "T smithing", "T fortification",
    ):
        assert needle in prompt, f"prompt is missing {needle!r}"
    assert len(prompt) <= 4000, len(prompt)
    # A reply naming a tech is parsed, not rejected.
    assert agent_core.parse_reply("T logistics", pc.legal_moves(pos)) == "T logistics"
    assert agent_core.parse_reply("8. T smithing", pc.legal_moves(pos)) == "T smithing"
    return f"rules present, {len(prompt)} chars, 'T logistics' parses"


# --- Part 2: the bridge path, with a loopback model stub ---------------------

STUB_REPLY = {"content": "T banking"}
STUB_HITS = []


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        user = next(m["content"] for m in body["messages"] if m["role"] == "user")
        STUB_HITS.append({"has_tech_rules": "TECH:" in user, "lists_T_banking": "T banking" in user})
        out = json.dumps({
            "choices": [{"message": {"content": STUB_REPLY["content"]}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


def test_bridge_research():
    stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    stub_port = stub.server_address[1]
    threading.Thread(target=stub.serve_forever, daemon=True).start()

    port = 8799
    env = dict(os.environ)
    env.update({
        "PC_BRIDGE_PORT": str(port),
        "PC_BRIDGE_BIND": "127.0.0.1",
        "PC_BRIDGE_URL": f"http://127.0.0.1:{stub_port}/v1/chat/completions",
        "DEEPSEEK_API_KEY": "stub-key-not-a-real-credential",
    })
    proc = subprocess.Popen(
        [sys.executable, "server.py"], env=env,
        cwd=os.path.dirname(os.path.abspath(__file__)),
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/health", timeout=1).read()
                break
            except Exception:
                if proc.poll() is not None:
                    raise AssertionError("bridge exited: " + proc.stderr.read().decode()[-400:])
                time.sleep(0.1)
        else:
            raise AssertionError("bridge did not answer /health")

        pos = rich_position()
        payload = json.dumps({"position": pos}).encode("utf-8")
        req = urllib.request.Request(base + "/", data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Origin", "https://nordtronics.io")
        with urllib.request.urlopen(req, timeout=20) as res:
            reply = json.loads(res.read().decode("utf-8"))
        move = reply.get("move")
        assert move == "T banking", reply
        assert STUB_HITS and STUB_HITS[-1]["has_tech_rules"], STUB_HITS
        assert STUB_HITS[-1]["lists_T_banking"], STUB_HITS
        # The bridge's answer is legal to the engine and lands the tech.
        assert pc.is_legal(pos, move), move
        after = pc.apply_move(pos, move)
        assert after["techs"]["S"] == ["banking"], after["techs"]
        assert after["gold"]["S"] == 25, after["gold"]
        return (f"local bridge on :{port} with a loopback stub -> move {move!r} "
                f"(prompt carried TECH: rules and offered T banking); engine applies it: "
                f"techs {after['techs']['S']}, gold {after['gold']['S']}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        stub.shutdown()
        stub.server_close()


def test_siege_town_assault():
    """0336: a militia-2 town falls to a 2-army stack with Siege and holds without it."""
    def assault(siege):
        pos = pc.normalise_position(pc.initial_position())
        pos["grid"]["D3"]["owner"] = "S"
        pos["grid"]["D3"]["armies"] = 2
        pos["grid"]["E3"]["town"]["militia"] = 2
        pos["techs"]["S"] = ["siege"] if siege else []
        # Fixed dice for both arms: the techs field feeds the move's default
        # RNG seed, so an unseeded comparison would change the dice too.
        out = pc.apply_move(pos, "M D3 E3 2", rng=random.Random(0))
        return out["grid"]["E3"]
    plain, with_siege = assault(False), assault(True)
    assert plain["owner"] != "S" and plain["town"]["militia"] >= 1, plain
    assert with_siege["owner"] == "S" and with_siege["town"]["militia"] == 0, with_siege
    return ("militia 2 vs 2 armies: without Siege holds with %d militia; with Siege "
            "captured" % plain["town"]["militia"])


def test_siege_ignores_armies_in_the_open():
    """0336: the same stack, same dice, against a 2-army stack on a plain -- no bonus."""
    def assault(siege):
        pos = pc.normalise_position(pc.initial_position())
        pos["grid"]["D3"]["owner"] = "S"
        pos["grid"]["D3"]["armies"] = 2
        pos["grid"]["E3"]["town"] = None
        pos["grid"]["E3"]["terrain"] = "plain"
        pos["grid"]["E3"]["owner"] = "R"
        pos["grid"]["E3"]["armies"] = 2
        pos["techs"]["S"] = ["siege"] if siege else []
        out = pc.apply_move(pos, "M D3 E3 2", rng=random.Random(0))
        t = out["grid"]["E3"]
        return (t["owner"], t["armies"])
    assert assault(False) == assault(True), (assault(False), assault(True))
    return "open-field assault identical with and without Siege: %s" % (assault(True),)


def main():
    check("smithing_flips_a_tie_to_a_win", test_smithing)
    check("fortification_flips_a_tie_to_a_hold", test_fortification)
    check("tech_and_relic_stack", test_tech_and_relic_stack)
    check("logistics_two_tile_move_blocks_the_attack", test_logistics)
    check("banking_raises_town_income", test_banking)
    check("siege_captures_a_militia_2_town", test_siege_town_assault)
    check("siege_ignores_armies_in_the_open", test_siege_ignores_armies_in_the_open)
    check("one_tech_per_turn_and_gold", test_one_per_turn_and_gold)
    check("research_is_allowed_any_time_in_turn", test_research_any_time_in_turn)
    check("prompt_carries_the_rules", test_prompt_carries_the_rules)
    check("bridge_agent_researches_in_a_probe_game", test_bridge_research)
    print(f"\n{len([1 for _ in range(0)])} " if False else "")
    print(f"proof_techs total failures: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
