#!/usr/bin/env python3
"""0424: build the painted full-tile forest ground (`--art-tile_forest`).

Stephen's Dec 15 commission: forest should sit on a painted full-diamond tile in
the same style as mountains/hills, not on a flat CSS colour. The painted forest
art already exists and is approved -- it is Juno's forest painting
(`forest-icon.01086979aa.webp`, the opaque 1920x1280 plate the terrain icon was
keyed out of; it is the same file as `mailbox/files/0404/forest-tile.webp`).

This tool crops the plate's dense centre square, scales it to the 512 px tile
size the other painted tiles use, and grades it toward the hills/plains tiles'
luminance balance so the forest tile reads in the same register as its
neighbours. It writes a content-addressed RGB webp, matching the tile-plains /
tile-hills convention (sha256 of the FILE bytes, first 10 hex chars).

    python3 tools/forest_tile_art.py --src <plate.webp>

Source plate: recover from git history rather than the working tree --
    git show d75ddc0^:pocket-conquest-page/art/forest-icon.01086979aa.webp \\
        > /tmp/forest-plate.webp
"""
import argparse
import hashlib
import os
import sys

import numpy as np
from PIL import Image

PAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Crop window in plate pixels (1920x1280), a 900 px square centred on the tree
# cluster's alpha centroid (~938, 633); keeps the densest canopy and drops the
# plate's near-black vignette corners.
CROP = (488, 183, 1388, 1083)
SIZE = 512
# Channel balance toward tile-hills (mean RGB 62/68/42): the plate's greens and
# blues run light (63/58/36 raw at this crop), so lift G/B slightly.
GAINS = (1.00, 1.12, 1.10)
GAMMA = 0.94  # lift the shadows a touch; the plate's median lum is 41 vs hills 53


def build(src_path, out_dir):
    plate = Image.open(src_path).convert("RGB")
    tile = plate.crop(CROP).resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    a = np.asarray(tile).astype(np.float32) / 255.0
    a = a * np.array(GAINS, dtype=np.float32)
    a = np.clip(a, 0.0, 1.0) ** GAMMA
    out = Image.fromarray((a * 255.0 + 0.5).astype(np.uint8), "RGB")
    tmp = os.path.join(out_dir, ".tile-forest.tmp.webp")
    out.save(tmp, "WEBP", quality=82, method=6, exact=True)
    with open(tmp, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()[:10]
    name = "tile-forest.%s.webp" % digest
    dest = os.path.join(out_dir, name)
    os.replace(tmp, dest)
    return name, np.asarray(out).astype(float)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="the 1920x1280 forest plate")
    ap.add_argument("--out", default=os.path.join(PAGE, "art"))
    args = ap.parse_args()
    name, a = build(args.src, args.out)
    lum = 0.299 * a[:, :, 0] + 0.587 * a[:, :, 1] + 0.114 * a[:, :, 2]
    print("%s mean=%s std=%s lum p10/50/90=%s bytes=%d" % (
        name,
        np.round(a.reshape(-1, 3).mean(0), 1).tolist(),
        np.round(a.reshape(-1, 3).std(0), 1).tolist(),
        np.round(np.percentile(lum, [10, 50, 90]), 1).tolist(),
        os.path.getsize(os.path.join(args.out, name))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
