#!/usr/bin/env python3
"""0424: cut the forest terrain icon out of its opaque dark plate.

The shipped forest-icon was the only terrain icon never keyed: an opaque RGB
1920x1280 plate whose near-black ground painted a black rectangle over the
neighbouring tiles. Reuses the 0403 capital cut-out (tools/alpha_capital_art
.cutout: median border ground, edge flood-fill, enclosed-pocket removal,
feathered alpha, bbox crop) and writes a content-addressed RGBA webp.
"""
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alpha_capital_art import cutout  # noqa: E402
from PIL import Image  # noqa: E402

PAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PAGE, "art", "forest-icon.01086979aa.webp")
LONG_SIDE = 1024
PAD = 0.012


def main():
    im = Image.open(SRC).convert("RGB")
    cut, bg, removed = cutout(im)
    bbox = cut.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if not bbox:
        raise SystemExit("cut-out is empty")
    x0, y0, x1, y1 = bbox
    pad = int(round(max(x1 - x0, y1 - y0) * PAD))
    cut = cut.crop((max(0, x0 - pad), max(0, y0 - pad),
                    min(cut.width, x1 + pad), min(cut.height, y1 + pad)))
    if max(cut.size) != LONG_SIDE:
        s = LONG_SIDE / max(cut.size)
        cut = cut.resize((max(1, round(cut.width * s)),
                          max(1, round(cut.height * s))), Image.Resampling.LANCZOS)
    digest = hashlib.sha256(cut.tobytes()).hexdigest()[:10]
    name = "forest-icon.%s.webp" % digest
    dest = os.path.join(PAGE, "art", name)
    cut.save(dest, "WEBP", quality=90, method=6, exact=True)
    print("bg=%s removed=%.1f%% -> %s (%dx%d %s, %d B)" % (
        bg, 100.0 * removed / (im.width * im.height), name,
        cut.width, cut.height, cut.mode, os.path.getsize(dest)))
    return name


if __name__ == "__main__":
    main()
