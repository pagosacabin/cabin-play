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
* ``dice_seed(move, tiles, side)`` — a seed derived from the *board before the
  move* and the move string, so the same position + the same order always rolls
  the same dice on both sides, and a client cannot pick a lucky roll.

Canonicalisation is deliberately trivial and ASCII-only: the seed string is

    "<SIDE>;<tile>=<owner>:<armies>,<tile>=<owner>:<armies>,..."  (tiles sorted)

where owner is ``S`` (nord), ``R`` (ember) or ``-`` (nobody) and armies is an
integer. ``side`` is the side *about to act*. The page builds the identical
string in ``pcBoardFingerprint`` — there is no JSON canonicalisation to disagree
about, and every byte is ASCII so JS ``charCodeAt`` == UTF-8.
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
    """Canonical ASCII description of the board and the side to act."""
    parts = []
    for name in sorted(tiles):
        tile = tiles[name] or {}
        parts.append(
            "%s=%s:%d"
            % (name, owner_code(tile.get("owner")), int(tile.get("armies") or 0))
        )
    return "%s;%s" % (owner_code(side), ",".join(parts))


def dice_seed(move: str, tiles: dict, side: str) -> int:
    return fnv1a32(move + "|" + board_fingerprint(tiles, side))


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
    """Seed a dice stream from a position dict (engine shape) and the move string."""
    return SharedRng(dice_seed(move, position.get("grid") or {}, position.get("side") or "-"))
