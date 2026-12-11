"""PC-02 — one dice stream for the page and the engine.

Stephen's decision (2026-12-10, option b): the page and the Python engine must
be *bit-identical* in their combat randomness, so the server can replay a
submitted turn and reproduce exactly the board the player saw.

Two pieces, and nothing else may draw from a dice site:

* ``SharedRng`` — a 32-bit mulberry32 generator whose arithmetic is exactly
  reproducible in JavaScript (every step is an unsigned 32-bit add / xor /
  ``Math.imul``). ``mirror`` of the block in ``pocket-conquest-page/index.html``
  (search for ``pcRngNext``); the two are held together by
  ``tests/proof_pc02.py``, which runs the golden vectors through both.
* ``dice_seed(move, round_no, side)`` — a seed derived from the side to act, the
  round number and the order's own engine-grammar text, so the same turn always
  rolls the same dice on both sides.

The seed is deliberately **fog-independent**. The first version fingerprinted
the whole board (``tile=owner:armies`` for every tile), which the page cannot
reproduce once any hidden tile's contents differ from its local copy — a
replay-time dice split that surfaces as a bogus "forged board" refusal. Neither
is the board usable as a nonce: coupling the dice to state the two sides can
disagree about turns one divergence into a cascade.

Canonicalisation is ASCII-only and trivial: the seed string is

    "<SIDE>|<round>|<MOVE>"

where ``SIDE`` is ``S`` (nord) / ``R`` (ember), ``round`` is the engine's
``turn`` counter (== the page's ``ceil(ply / 2)``), and ``MOVE`` is the order
verbatim (``M A1 B1 3``, ``B A1 2``, ``T tech``, ``END``, ``BARBARIANS``,
``CHOOSE``). The page builds the identical string in ``pcDiceSeed`` — no JSON
canonicalisation to disagree about, and every byte is ASCII so JS
``charCodeAt`` == UTF-8.

What this does *not* do: hide the dice from the client. A deterministic seed is
computable by whoever runs the page, so a player can compare candidate orders'
rolls; PC-02's guarantee is that the server will not accept a *board* the rules
and this stream cannot produce, not that the roll is unpredictable. Say that
plainly in any review of this file.
"""

from __future__ import annotations

FNV_OFFSET = 0x811C9DC5
FNV_PRIME = 0x01000193
MUL_ADD = 0x6D2B79F5

# Page owner names -> engine owner codes. Engine SIDES are ("R", "S").
_PAGE_TO_ENGINE = {"nord": "S", "ember": "R", "S": "S", "R": "R"}


def _u32(value: int) -> int:
    return value & 0xFFFFFFFF


def imul_u32(a: int, b: int) -> int:
    """``Math.imul(a, b) >>> 0`` — 32-bit two's-complement product, unsigned."""
    return _u32(_u32(a) * _u32(b))


def fnv1a32(text: str) -> int:
    """FNV-1a over the UTF-8 bytes, 32-bit. ASCII in, so JS matches byte for byte."""
    value = FNV_OFFSET
    for byte in text.encode("utf-8"):
        value = _u32(value ^ byte)
        value = imul_u32(value, FNV_PRIME)
    return value


def owner_code(owner: object) -> str:
    if owner is None:
        return "-"
    return _PAGE_TO_ENGINE.get(str(owner), "-")


def board_fingerprint(tiles: dict, side: str) -> str:
    """Board description kept for diagnostics only — NOT part of the dice seed.

    PC-02's seed is fog-independent (see ``dice_seed``); a board fingerprint is
    exactly what the page cannot compute behind fog, so it must never reach the
    RNG. Retained because the review surface and the golden-vector harness quote
    it when explaining a refusal.
    """
    parts = []
    for name in sorted(tiles):
        tile = tiles[name] or {}
        parts.append(
            "%s=%s:%d"
            % (name, owner_code(tile.get("owner")), int(tile.get("armies") or 0))
        )
    return "%s;%s" % (owner_code(side), ",".join(parts))


def seed_string(move: str, round_no: int, side: str) -> str:
    """The exact ASCII text both sides hash: ``"<SIDE>|<round>|<MOVE>"``."""
    return "%s|%d|%s" % (owner_code(side), int(round_no), move)


def dice_seed(move: str, round_no: int, side: str) -> int:
    return fnv1a32(seed_string(move, round_no, side))


class SharedRng:
    """mulberry32 with the exact arithmetic of the page's ``pcRngNext``."""

    def __init__(self, seed: int):
        self.state = _u32(seed)

    def next_u32(self) -> int:
        self.state = _u32(self.state + MUL_ADD)
        t = self.state
        t = imul_u32(t ^ (t >> 15), t | 1)
        u = imul_u32(t ^ (t >> 7), t | 61)
        t = _u32(t ^ _u32(t + u))
        return _u32(t ^ (t >> 14))

    def random(self) -> float:
        return self.next_u32() / 4294967296.0

    def randint(self, low: int, high: int) -> int:
        """Inclusive, and exactly ``low + floor(random() * (high - low + 1))``."""
        return low + int(self.random() * (high - low + 1))

    def choice(self, seq):
        if not seq:
            raise IndexError("empty sequence")
        return seq[int(self.random() * len(seq))]


def dice_rng(move: str, position: dict) -> SharedRng:
    """Seed a dice stream from a position dict (engine shape) and the move string.

    ``position["turn"]`` is the round, which is also the page's ``ceil(ply/2)``.
    """
    return SharedRng(dice_seed(move, int(position.get("turn") or 1), position.get("side") or "-"))
