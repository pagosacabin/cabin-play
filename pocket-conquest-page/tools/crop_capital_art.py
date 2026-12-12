#!/usr/bin/env python3
"""Crop the 0403 capital miniatures from their approved sources, keeping the whole city.

    /usr/bin/python3 tools/crop_capital_art.py [--src DIR] [--out ART_DIR] [--pad 0.012]

The sources are the Stephen-approved 1920x1280 paintings staged in the mailbox
(`mailbox/files/0403/capital-{emberhold,frosthold}.webp`). The first shape of this
task cropped them to a centre SQUARE, which cut the far ends of the outer walls
and banners on both sides -- content the approved art uses to read as a walled
city rather than a lone keep. This crops to the painted structure's own bounding
box (luminance above the dark ground, with a small pad) so nothing of the city is
lost, and writes content-addressed names the runtime build expects.

The bbox is measured, not eyeballed: a luminance threshold over the source, then
the outer rows/columns that carry real coverage (a stray speck cannot widen the
frame; see MIN_COVER).
"""
import argparse
import hashlib
import os
import sys

from PIL import Image
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.dirname(HERE)
DEFAULT_SRC = "/home/astroboy/nordtronics/mailbox/files/0403"
DEFAULT_OUT = os.path.join(PAGE, "art")
NAMES = {"capital-emberhold": "capital-emberhold", "capital-frosthold": "capital-frosthold"}
THRESH = 60          # luminance above the dark ground
MIN_COVER = 8        # px of structure in a row/column before it counts
LONG_SIDE = 768      # px, long side of the delivered webp


def bbox(path):
    im = Image.open(path).convert("RGB")
    lum = np.asarray(im).astype(float).mean(axis=2)
    m = lum > THRESH
    cols = np.where(m.sum(axis=0) > MIN_COVER)[0]
    rows = np.where(m.sum(axis=1) > MIN_COVER)[0]
    return im, (int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--pad", type=float, default=0.012)
    args = ap.parse_args()

    for src_name, out_name in NAMES.items():
        src = os.path.join(args.src, src_name + ".webp")
        im, (x0, y0, x1, y1) = bbox(src)
        w, h = im.size
        px, py = int(w * args.pad), int(h * args.pad)
        box = (max(0, x0 - px), max(0, y0 - py), min(w, x1 + px), min(h, y1 + py))
        cut = im.crop(box)
        cw, ch = cut.size
        scale = LONG_SIDE / float(max(cw, ch))
        size = (max(1, round(cw * scale)), max(1, round(ch * scale)))
        cut = cut.resize(size, Image.LANCZOS)
        buf = None
        import io
        buf = io.BytesIO()
        cut.save(buf, "WEBP", quality=86, method=6)
        data = buf.getvalue()
        digest = hashlib.sha256(data).hexdigest()[:10]
        dest = os.path.join(args.out, "%s.%s.webp" % (out_name, digest))
        # drop a previous crop of the same name with a different hash, so art/ holds one copy
        for f in os.listdir(args.out):
            if f.startswith(out_name + ".") and f.endswith(".webp") and f != os.path.basename(dest):
                os.remove(os.path.join(args.out, f))
                print("removed stale %s" % f)
        with open(dest, "wb") as fh:
            fh.write(data)
        print("%s -> %s  crop=%s (%.1f%% x %.1f%% of source)  out=%dx%d %.0f B sha256[:10]=%s"
              % (src_name, os.path.basename(dest), box,
                 100.0 * cw / w, 100.0 * ch / h, size[0], size[1], len(data), digest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
