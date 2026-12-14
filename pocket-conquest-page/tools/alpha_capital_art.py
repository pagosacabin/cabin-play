#!/usr/bin/env python3
"""Cut the 0403 capital paintings out of their dark ground (real alpha, not a CSS fade).

    /usr/bin/python3 tools/alpha_capital_art.py [--src DIR] [--out ART_DIR]

Stephen, 2026-12-11 19:41 MST: the Frosthold keep rendered as "a huge opaque
SQUARE block covering multiple tiles, hard rectangular edges, dark background
unmasked". The approved paintings are RGB with a baked dark ground, so a CSS
gradient mask can only fade the outer band -- the plate still covers the
neighbouring tiles.

This removes the ground properly:
  * ground colour = median of the frame border;
  * outside ground is flood-filled from the frame edge;
  * large ENCLOSED ground pockets (the dark gaps between towers) are removed too;
    small interior darks (windows, shadows) survive;
  * the alpha edge is feathered, the result is cropped to its own alpha bbox and
    written content-addressed.
The page then draws a cut-out miniature with no mask of its own.
"""
import argparse
import hashlib
import os
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.dirname(HERE)
DEFAULT_SRC = "/home/astroboy/nordtronics/mailbox/files/0403"
DEFAULT_OUT = os.path.join(PAGE, "art")
NAMES = ("capital-emberhold", "capital-frosthold")
LONG_SIDE = 768
TOL = 18          # max-channel distance from the ground colour that still counts as ground
FEATHER = 0.9     # px of alpha blur
PAD = 0.012       # crop padding, fraction of the long side
GAP_FRACTION = 0.0025   # enclosed ground pockets at least this fraction of the frame are removed


def _grow(seed_mask, allowed, h, w):
    """4-connected flood fill inside `allowed`, starting from the True pixels of seed_mask."""
    seen = np.array(seed_mask, dtype=bool)
    q = deque(zip(*np.nonzero(seen)))
    while q:
        y, x = q.popleft()
        if y + 1 < h and allowed[y + 1, x] and not seen[y + 1, x]:
            seen[y + 1, x] = True; q.append((y + 1, x))
        if y > 0 and allowed[y - 1, x] and not seen[y - 1, x]:
            seen[y - 1, x] = True; q.append((y - 1, x))
        if x + 1 < w and allowed[y, x + 1] and not seen[y, x + 1]:
            seen[y, x + 1] = True; q.append((y, x + 1))
        if x > 0 and allowed[y, x - 1] and not seen[y, x - 1]:
            seen[y, x - 1] = True; q.append((y, x - 1))
    return seen


def cutout(im, tol=TOL, feather=FEATHER):
    rgb = im.convert("RGB")
    a = np.asarray(rgb).astype(np.int16)
    h, w, _ = a.shape
    band = 5
    border = np.concatenate([
        a[0:band].reshape(-1, 3), a[-band:].reshape(-1, 3),
        a[:, 0:band].reshape(-1, 3), a[:, -band:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    ground = np.abs(a - bg).max(axis=2) <= tol

    # outside ground: begin at every ground pixel on the frame edge
    edge = np.zeros((h, w), bool)
    edge[0, :] = ground[0, :]
    edge[-1, :] = ground[-1, :]
    edge[:, 0] = ground[:, 0]
    edge[:, -1] = ground[:, -1]
    outside = _grow(edge, ground, h, w)

    # enclosed ground: label what is left, drop the pockets bigger than the threshold
    rest = ground & ~outside
    min_gap = max(600, int(GAP_FRACTION * h * w))
    while rest.any():
        ys, xs = np.nonzero(rest)
        seed = np.zeros((h, w), bool)
        seed[ys[0], xs[0]] = True
        comp = _grow(seed, rest, h, w)
        rest &= ~comp
        if comp.sum() >= min_gap:
            outside |= comp

    alpha = np.where(outside, 0, 255).astype(np.uint8)
    alpha = np.asarray(Image.fromarray(alpha, "L").filter(ImageFilter.GaussianBlur(feather)))
    out = rgb.copy()
    out.putalpha(Image.fromarray(alpha, "L"))
    return out, tuple(int(v) for v in bg), int(outside.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--x0", type=float, default=0.34,
                    help="left crop fraction of the source (the keep must fit the tile diamond)")
    ap.add_argument("--x1", type=float, default=0.66, help="right crop fraction of the source")
    args = ap.parse_args()

    for stem in NAMES:
        src = os.path.join(args.src, stem + ".webp")
        if not os.path.exists(src):
            raise SystemExit("missing source: " + src)
        im = Image.open(src).convert("RGB")
        # Stephen, 20:52 MST: the keep must fit inside its tile diamond -- the wide
        # walled city (aspect 1.26) cannot, so the painting is cropped to a PORTRAIT
        # window around the central keep before the ground is cut out.
        W, H = im.size
        im = im.crop((int(W * args.x0), 0, int(W * args.x1), H))
        cut, bg, removed = cutout(im)

        bbox = cut.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if not bbox:
            raise SystemExit("cut-out is empty: " + src)
        x0, y0, x1, y1 = bbox
        pad = int(round(max(x1 - x0, y1 - y0) * PAD))
        cut = cut.crop((max(0, x0 - pad), max(0, y0 - pad),
                        min(cut.width, x1 + pad), min(cut.height, y1 + pad)))

        if max(cut.size) != LONG_SIDE:
            scale = LONG_SIDE / float(max(cut.size))
            cut = cut.resize((max(1, round(cut.width * scale)), max(1, round(cut.height * scale))),
                             Image.Resampling.LANCZOS)
        digest = hashlib.sha256(cut.tobytes()).hexdigest()[:10]
        name = "%s.%s.webp" % (stem, digest)
        dest = os.path.join(args.out, name)
        cut.save(dest, "WEBP", quality=90, method=6, exact=True)
        print("%s bg=%s removed=%.1f%% -> %s (%dx%d, %d B)" % (
            stem, bg, 100.0 * removed / (im.width * im.height), dest, cut.width, cut.height,
            os.path.getsize(dest)))


if __name__ == "__main__":
    main()
