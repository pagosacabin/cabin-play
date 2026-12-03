"""Pure-stdlib prompt builder and reply validator for Pocket Conquest AI."""

from __future__ import annotations

import re
import sys

import pocket_conquest as pc

_RULES_CONDENSED = (
    "SETUP: Nordhold moves first; Emberhold starts with 4 armies to Nordhold's 3 (second-player "
    "compensation). RULES: {grid} grid ({cols},{rows}), orthogonal moves. Build: 5g/army at your "
    "capital or owned town (not captured this turn); built armies cannot move this turn (the rest of the "
    "stack can). Move: 1 tile; each army once/turn: a split remainder may move, a merge only its fresh "
    "count (~=spent/built). Empty tile claimed. ASSAULT (enemy tile or militia town): each round atk+1d6 "
    "vs def+1d6(+1 hill H), ties to def; the loser loses 1 army plus 1 more per 3 points of margin, the "
    "winner loses none. Fight rounds until the defenders are wiped (you move in) or you break off: keep "
    "fighting only while strictly outnumbering; otherwise it ends where it stands (armies that fought are "
    "spent). Pincer (+): an adjacent stack adds its armies every round and takes losses after the main "
    "stack. END collects gold (cap 5, town 4, plain/hill 2). Win by occupying enemy capital. "
    "TREASURE: 3-4 plain tiles carry one (2-3 in v1.0); moving onto it claims it: a gold cache pays "
    "+10 gold, reinforcements add +3 armies, then either is gone. A relic stays on its tile "
    "and belongs to its owner: an attack relic adds +2 when its holder attacks from that tile, a defense "
    "relic adds +2 when its holder defends it, and capturing the tile hands it to the taker. TECH: 6 flat "
    "techs, no prerequisites; one per turn, any time before you end it, paid at once (both sides may). "
    "smithing 10g: +1 your assault rounds. fortification 10g: +1 defending. logistics 15g: move 2 tiles on "
    "an unblocked path (no attack that turn). banking 15g: towns pay 5 not 4. siege 10g: +2 your "
    "assault rounds vs a town or capital only (not open armies, camps, or barbarians holding a town). "
    "cartography 10g (fog-on only): reveal the foe capital and all fixed terrain as a map, no counts. "
    "Tech and relic bonuses stack. Research: 'T <tech>'. FOG: towns, treasures and barbarian camps start "
    "face-down; capitals, hills and plains are visible. A tile flips (and stays revealed) when your stack is "
    "on it or moves adjacent to it, and both capitals' neighbours start revealed. '?' = unrevealed: maybe a "
    "town, treasure or camp; do not "
    "plan on its contents. BARBARIANS: three hidden camps hold 2 barbarian armies each. After each "
    "player's turn every REVEALED barbarian stack steps 1 tile toward the nearest player stack or town "
    "(ties to the lower tile name) and attacks as the attacker under the same rules if it lands there; "
    "barbarians never enter a capital. A camp whose stack is destroyed becomes an ordinary plain. "
    "Barbarians that beat a town's militia occupy it: no income until a stack of yours destroys them; "
    "such a town has 0 militia and does not regrow, and if militia and barbarians are both present both "
    "must be cleared to take it (then it regrows from 0). TOWN GROWTH: every third turn (3, 6, 9, ...) "
    "every town gains 1 militia, up to 4; militia defends before its owner's stack, and a town you take "
    "keeps 0 militia and regrows. STRATEGY: take a weak militia town early, garrison your capital, claim "
    "treasure; assault only when you outnumber."
)

_CANDIDATE_RE = re.compile(
    r"(?<![A-Za-z0-9_+])("
    r"M [A-G][1-7] [A-G][1-7] [1-9][0-9]* \+ [A-G][1-7] [1-9][0-9]*"
    r"|M [A-G][1-7] [A-G][1-7] [1-9][0-9]*"
    r"|B [A-G][1-7] [1-9][0-9]*"
    r"|T (?:smithing|fortification|logistics|banking|siege|cartography)"
    r"|END"
    r")(?![A-Za-z0-9_+])"
)


def _army_totals(position: dict) -> tuple[int, int]:
    """Return total armies on the board for ('S', 'R')."""
    s_armies = 0
    r_armies = 0
    for tile in position["grid"].values():
        if tile["owner"] == "S":
            s_armies += tile["armies"]
        elif tile["owner"] == "R":
            r_armies += tile["armies"]
    return s_armies, r_armies


def _tactics(position: dict, legal: list[str]) -> list[str]:
    """Name the concrete opportunities in `legal` so the model does not miss them.

    This is a hint list, not a decision: every entry is one of the legal moves
    and the model still chooses. Without it the model tends to build while a
    capital sits undefended next to its stack.
    """
    grid = position["grid"]
    side = position["side"]
    fatal: list[str] = []
    good: list[str] = []
    # One hint per (source, target), naming the strongest commitment. Legal moves
    # are enumerated small-count-first, and the weakest viable split both
    # under-commits and turns a one-round wipe into a grind, so this loop keeps
    # the largest commitment for each target instead of the first one it sees.
    best: dict[tuple[str, str], tuple[int, str]] = {}
    for move in legal:
        parsed = pc._parse_move(move)
        if not parsed or parsed[0] != "M":
            continue
        _, src, dst, count, sup, sup_count = parsed
        if not pc._is_attack_target(grid[dst], side):
            continue  # only real combats are worth a hint
        attackers = count + sup_count
        key = (src, dst)
        if key not in best or attackers > best[key][0]:
            best[key] = (attackers, move)
    for (src, dst), (attackers, move) in best.items():
        tile = grid[dst]
        militia = tile["town"]["militia"] if tile["town"] else 0
        defenders = militia if militia > 0 else (tile.get("barbarians", 0) or tile["armies"])
        bonus = 1 if tile["terrain"] == "hill" else 0
        # 0336: the same tech bonuses the assault resolves with. Siege is
        # town/capital only and never applies to barbarians holding a town.
        atk_tech = pc.TECH_SMITHING_BONUS if pc.has_tech(position, side, "smithing") else 0
        if (tile["terrain"] in ("town", "capital")
                and not (tile.get("barbarians", 0) or 0)
                and pc.has_tech(position, side, "siege")):
            atk_tech += pc.TECH_SIEGE_BONUS
        effective = attackers + atk_tech
        tech_note = f" with +{atk_tech} tech" if atk_tech else ""
        if tile["capital"] not in (None, side) and tile["owner"] != side:
            if effective >= defenders:
                fatal.append(f"{move} takes their capital and WINS the game{tech_note}")
        elif effective >= defenders + 6 + bonus:
            what = "militia town" if militia else "stack"
            good.append(f"{move} overwhelms the {what} ({effective} vs {defenders}{tech_note}, likely one round)")
        elif effective >= defenders + 2 + bonus:
            what = "militia town" if militia else "stack"
            good.append(f"{move} is a favourable attack ({effective} vs {defenders} {what}{tech_note})")
    # Treasure is claimed by moving onto the tile (no combat needed), so it gets
    # its own hint list: the model otherwise walks past a free +10 gold.
    treasure_best: dict[tuple[str, str], tuple[int, str]] = {}
    for move in legal:
        parsed = pc._parse_move(move)
        if not parsed or parsed[0] != "M":
            continue
        _, src, dst, count, _sup, _sup_count = parsed
        treasure = pc._treasure_of(grid[dst])
        if treasure is None or pc._is_attack_target(grid[dst], side):
            continue  # a defended treasure is already in the combat hints
        key = (src, dst)
        if key not in treasure_best or count > treasure_best[key][0]:
            treasure_best[key] = (count, move)
    treasure: list[str] = []
    for (_src, dst), (_count, move) in treasure_best.items():
        kind = pc._treasure_of(grid[dst])
        if kind["kind"] == "gold":
            treasure.append(f"{move} claims a gold cache (+{pc.TREASURE_GOLD} gold)")
        elif kind["kind"] == "armies":
            treasure.append(f"{move} claims reinforcements (+{pc.TREASURE_ARMIES} armies)")
        else:
            treasure.append(
                f"{move} takes a {kind['bonus']} relic "
                f"(+{pc.RELIC_BONUS} {kind['bonus']} while you hold that tile)"
            )
    hints = fatal[:2] + treasure[:2] + good[:2]
    return hints


def treasure_line(position: dict) -> str:
    """The TREASURES: line, or '' when nothing is left to claim."""
    summary = pc.treasure_summary(position)
    return f"{summary}\n" if summary else ""


def _tactics_block(position: dict, legal: list[str]) -> str:
    """Render the tactics hints as one prompt line (empty when there is nothing)."""
    hints = _tactics(position, legal)
    if not hints:
        return ""
    return "TACTICS: " + "; ".join(hints) + ".\n"


def _rules_condensed(position: dict) -> str:
    """Fill the board shape into the rules text from the position itself.

    v1.0 games are 6x5 and v1.1 games 7x7, and the AI can only play the board the
    prompt names, so the size comes from the grid rather than a constant.
    """
    names = pc.board_names(position["grid"])
    cols = sorted({n[0] for n in names})
    rows = sorted({n[1] for n in names})
    return _RULES_CONDENSED.format(
        grid=f"{len(cols)}x{len(rows)}",
        cols=f"{cols[0]}-{cols[-1]}",
        rows=f"{rows[0]}-{rows[-1]}",
    )


def tech_line(position: dict) -> str:
    """Render each side's researched techs, so the AI can see the race.

    A position from an older payload may carry no techs key at all; that reads
    as "nobody has researched anything", which is exactly what it means.
    """
    techs = position.get("techs", {})

    def side_list(side: str) -> str:
        names = techs.get(side, []) or []
        return ",".join(names) if names else "-"

    return f"TECHS S:{side_list('S')} R:{side_list('R')}"


def barbarian_line(position: dict, viewer: str | None = None) -> str:
    """One line naming every barbarian stack `viewer` may see, for the prompt."""
    side = viewer or position.get("side")
    seen = pc.revealed_tiles(position, side) if side in pc.SIDES else set(position["grid"])
    parts: list[str] = []
    for name in pc.board_names(position["grid"]):
        tile = position["grid"][name]
        barbs = tile.get("barbarians", 0)
        if barbs <= 0 or name not in seen:
            continue
        where = "camp" if tile.get("camp") else ("occupied town" if tile["town"] else "stack")
        parts.append(f"{name} {where} {barbs} barbarians")
    if not parts:
        return ""
    return "BARBARIANS: " + "; ".join(parts) + ".\n"


def build_prompt(position: dict, legal: list[str]) -> str:
    """Build the compact prompt containing rules, board, resources, and legal moves."""
    side = position["side"]
    gold = position["gold"]
    s_armies, r_armies = _army_totals(position)
    board = pc.describe(position, viewer=side)
    numbered = "\n".join(f"{idx}. {move}" for idx, move in enumerate(legal, start=1))
    return (
        f"{_rules_condensed(position)}\n"
        f"Turn {position['turn']} | Side: {side} | "
        f"Gold S:{gold['S']} R:{gold['R']} | Armies S:{s_armies} R:{r_armies}\n"
        f"{tech_line(position)}\n"
        f"{board}\n"
        f"{treasure_line(position)}"
        f"{barbarian_line(position, side)}"
        f"{_tactics_block(position, legal)}"
        f"Legal moves:\n{numbered}\n"
        f"If a TACTICS move is listed, prefer it. "
        f"Reply with EXACTLY ONE move string from the list above and nothing else. "
        f"Any reply not in the list will be rejected."
    )


def parse_reply(text: str, legal: list[str]) -> str | None:
    """Extract a single legal move from text, or return None if invalid or ambiguous."""
    if not isinstance(text, str) or not legal:
        return None
    stripped = text.strip()
    if not stripped:
        return None
    legal_set = set(legal)
    if stripped in legal_set:
        return stripped
    unquoted = stripped.strip("`'\"")
    if unquoted in legal_set:
        return unquoted

    # The prompt numbers the list, so a bare index is an unambiguous answer.
    index = stripped.rstrip(".")
    if index.isdigit():
        n = int(index)
        if index == str(n) and 1 <= n <= len(legal):  # "01" is not an index
            return legal[n - 1]
        return None

    line_matches: list[str] = []
    for line in stripped.splitlines():
        found = _CANDIDATE_RE.findall(line)
        if len(found) > 1:
            return None
        if len(found) == 1:
            candidate = found[0]
            if candidate not in legal_set:
                return None
            line_matches.append(candidate)

    unique = set(line_matches)
    if len(unique) == 1:
        return next(iter(unique))
    return None


def pick_legal(position: dict, model_call, retries: int = 2) -> tuple[str | None, list[dict]]:
    """Call model_call with retries until a legal move is parsed, or return (None, trace)."""
    legal = pc.legal_moves(position)
    if not legal:
        return None, [{"attempt": 0, "error": "no legal moves available"}]

    base_prompt = build_prompt(position, legal)
    prompt = base_prompt
    trace: list[dict] = []

    for attempt in range(1, retries + 2):
        try:
            raw = model_call(prompt)
        except Exception as exc:
            err = f"model_call raised {type(exc).__name__}: {exc}"
            trace.append({"attempt": attempt, "error": err})
            prompt = (
                f"{base_prompt}\n\n"
                f"Previous attempt failed ({err}). "
                f"Reply with ONLY one exact move string from the list."
            )
            continue

        move = parse_reply(raw, legal)
        if move is not None:
            return move, trace

        shown = repr(raw)
        snippet = shown if len(shown) <= 80 else shown[:77] + "..."
        err = f"unparseable or illegal reply: {snippet}"
        trace.append({"attempt": attempt, "error": err})
        prompt = (
            f"{base_prompt}\n\n"
            f"Previous reply was rejected ({err}). "
            f"Reply with ONLY one exact move string from the list."
        )

    return None, trace


def selftest() -> int:
    """Run agent_core self-tests with stub model calls and return failure count."""
    failures = 0

    def check(name: str, fn) -> None:
        nonlocal failures
        try:
            fn()
            print(f"PASS: {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL: {name} -> {exc}")
        except Exception as exc:
            failures += 1
            print(f"FAIL: {name} -> {type(exc).__name__}: {exc}")

    pos = pc.initial_position("v1.0")
    legal = pc.legal_moves(pos)
    prompt = build_prompt(pos, legal)
    print(f"Prompt length (initial position): {len(prompt)} chars")

    def test_prompt_contents_and_length() -> None:
        assert len(prompt) <= 4000, f"Prompt too long: {len(prompt)}"
        assert "Gold S:10 R:10" in prompt
        assert "Armies S:3 R:3" in prompt
        assert "Side: S" in prompt
        assert "rejected" in prompt.lower()
        for m in legal:
            assert m in prompt

    def test_good_answer() -> None:
        calls: list[str] = []

        def stub(p: str) -> str:
            calls.append(p)
            return "M B5 B4 2"

        move, trace = pick_legal(pos, stub)
        assert move == "M B5 B4 2"
        assert trace == []
        assert len(calls) == 1

    def test_illegal_well_formed_retried_and_rejected() -> None:
        calls: list[str] = []

        def stub(p: str) -> str:
            calls.append(p)
            return "M B5 A1 1"  # well-formed grammar, illegal move

        move, trace = pick_legal(pos, stub, retries=2)
        assert move is None
        assert len(calls) == 3
        assert len(trace) == 3
        assert all("attempt" in entry and "error" in entry for entry in trace)
        assert "rejected" in calls[-1].lower()

    def test_extra_prose_accepted() -> None:
        def stub(_p: str) -> str:
            return "Thinking about options...\nI choose `B B5 2` for expansion."

        move, trace = pick_legal(pos, stub)
        assert move == "B B5 2"
        assert trace == []

    def test_empty_reply_rejected() -> None:
        def stub(_p: str) -> str:
            return "   \n  "

        move, trace = pick_legal(pos, stub, retries=1)
        assert move is None
        assert len(trace) == 2

    def test_exception_then_recovery() -> None:
        attempts = {"n": 0}

        def stub(_p: str) -> str:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("transient timeout")
            return '"END"'

        move, trace = pick_legal(pos, stub, retries=2)
        assert move == "END"
        assert len(trace) == 1 and "RuntimeError" in trace[0]["error"]

    def test_bare_index_and_tactics() -> None:
        assert parse_reply("3", legal) == legal[2]
        assert parse_reply("99", legal) is None
        assert parse_reply("01", legal) is None  # a padded index is not an index
        siege = pc.initial_position("v1.0")
        siege["grid"]["E2"] = {"terrain": "plain", "owner": "S", "armies": 6}
        siege["grid"]["E1"]["armies"] = 1
        siege["gold"] = {"S": 5, "R": 8}
        siege = pc.normalise_position(siege)
        text = build_prompt(siege, pc.legal_moves(siege))
        assert "WINS the game" in text, text
        assert "M E2 E1 6" in text, text
        # A move into an empty tile is never an "attack" hint.
        quiet = pc.initial_position("v1.0")
        assert "TACTICS:" not in build_prompt(quiet, pc.legal_moves(quiet))

    def test_treasure_prompt_and_hints() -> None:
        pos = pc.initial_position("v1.0")
        pos["grid"]["B4"]["treasure"] = {"kind": "gold", "bonus": None}
        pos = pc.normalise_position(pos)
        text = build_prompt(pos, pc.legal_moves(pos))
        assert "TREASURES: B4 gold cache" in text, text
        assert "claims a gold cache (+10 gold)" in text, text
        pos2 = pc.initial_position("v1.0")
        pos2["grid"]["A4"].update({"owner": "R", "armies": 2})
        pos2["grid"]["A4"]["treasure"] = {"kind": "relic", "bonus": "defense"}
        text2 = build_prompt(pc.normalise_position(pos2), ["END"])
        assert "A4 defense relic" in text2 and "held by R" in text2, text2
        # With no treasure on the board there is no TREASURES line at all.
        assert "TREASURES:" not in build_prompt(pc.initial_position("v1.0"), ["END"])

    check("prompt_contents_and_length", test_prompt_contents_and_length)
    check("treasure_prompt_and_hints", test_treasure_prompt_and_hints)
    check("bare_index_and_tactics", test_bare_index_and_tactics)
    check("good_answer", test_good_answer)
    check("illegal_well_formed_retried_and_rejected", test_illegal_well_formed_retried_and_rejected)
    check("extra_prose_accepted", test_extra_prose_accepted)
    check("empty_reply_rejected", test_empty_reply_rejected)
    check("exception_then_recovery", test_exception_then_recovery)

    print(f"agent_core selftest total failures: {failures}")
    return failures


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(1 if selftest() > 0 else 0)
