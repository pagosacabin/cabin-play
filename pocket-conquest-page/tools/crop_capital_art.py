#!/usr/bin/env python3
"""Crop the 0403 capital miniatures from their approved sources.

    /usr/bin/python3 tools/crop_capital_art.py --src DIR [--out art] [--pad 0.012]

The sources are the Stephen-approved 1920x1280 paintings
(`capital-emberhold.webp`, `capital-frosthold.webp`). They are NOT in this repo;
Juno files them in the nordtronics mailbox under `mailbox/files/0403/`, so --src
must point at a directory holding them. SOURCE_SHA256 below pins the exact files
this crop was made from: if the bytes differ, the tool refuses rather than
silently re-cropping different art (pass --force to accept a new source on
purpose).

The crop box is measured, not eyeballed: a luminance threshold over the source,
then the outer rows/columns that carry real coverage (a stray speck cannot widen
the frame -- see MIN_COVER). A centre SQUARE crop (the first shape of this task)
cut the far ends of the outer walls and banners; this keeps the whole city.

Output names are content-addressed (`<name>.<sha256[:10]>.webp`), because the
runtime build rewrites every asset URL to its hash. The tool does NOT delete old
crops and does NOT rewrite js/03-view.js: it prints the two lines to update, so a
re-run can never leave the page pointing at a file that no longer exists.
"""
import argparse
import hashlib
import io
import os
import sys

from PIL import Image
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.dirname(HERE)
OUT_NAMES = ("capital-emberhold", "capital-frosthold")
# The exact sources the committed crops came from (2026-12-11).
SOURCE_SHA256 = {
    "capital-emberhold": "0b1052eb4ad049524283b93feb4980ca45060a1fbaee717e5138b9107c4c675f",
    "capital-frosthold": "f517c434986d2cd13e1a6450979cd801c73f9a5d5dc4b8b788a62f1d1f72ff80",
}
THRESH = 60          # luminance above the dark ground
MIN_COVER = 8        # px of structure in a row/column before it counts
LONG_SIDE = 768      # px, long side of the delivered webp


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bbox(im):
    lum = np.asarray(im.convert("RGB")).astype(float).mean(axis=2)
    m = lum > THRESH
    cols = np.where(m.sum(axis=0) > MIN_COVER)[0]
    rows = np.where(m.sum(axis=1) > MIN_COVER)[0]
    return int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="directory holding capital-*.webp")
    ap.add_argument("--out", default=os.path.join(PAGE, "art"))
    ap.add_argument("--pad", type=float, default=0.012)
    ap.add_argument("--force", action="store_true", help="accept a source whose sha256 is not pinned")
    args = ap.parse_args()
    if not os.path.isdir(args.out):
        sys.exit("output directory does not exist: %s" % args.out)

    for name in OUT_NAMES:
        src = os.path.join(args.src, name + ".webp")
        if not os.path.exists(src):
            sys.exit("missing source: %s" % src)
        digest = sha256(src)
        if digest != SOURCE_SHA256[name] and not args.force:
            sys.exit("%s sha256 %s is not the pinned source (%s); re-run with --force if the art "
                     "was re-approved" % (src, digest[:12], SOURCE_SHA256[name][:12]))
        im = Image.open(src).convert("RGB")   # the approved paintings carry no alpha
        w, h = im.size
        x0, y0, x1, y1 = bbox(im)
        px, py = int(w * args.pad), int(h * args.pad)
        box = (max(0, x0 - px), max(0, y0 - py), min(w, x1 + px), min(h, y1 + py))
        cut = im.crop(box)
        cw, ch = cut.size
        scale = LONG_SIDE / float(max(cw, ch))
        size = (max(1, round(cw * scale)), max(1, round(ch * scale)))
        cut = cut.resize(size, Image.LANCZOS)
        buf = io.BytesIO()
        cut.save(buf, "WEBP", quality=86, method=6)
        data = buf.getvalue()
        out = "%s.%s.webp" % (name, hashlib.sha256(data).hexdigest()[:10])
        with open(os.path.join(args.out, out), "wb") as fh:
            fh.write(data)
        print("%s -> art/%s  crop=%s (%.1f%% x %.1f%% of source)  out=%dx%d %.0f B"
              % (name, out, box, 100.0 * cw / w, 100.0 * ch / h, size[0], size[1], len(data)))
        print("   update js/03-view.js CAPITAL_ART with: art/%s" % out)
    print("\nold crops are left in place on purpose -- remove one only after the JS no longer names it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
