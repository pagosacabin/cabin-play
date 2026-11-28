#!/usr/bin/env python3
"""0282: render a frame notice (two text lines) into the DAC's RGB222 bytes.

Every notice the frame shows is a 480x140 asset in PORTRAIT space -- upright as
the viewer sees it -- that `build_notice_view()` blits into the centre of the
canvas and the panel transform rotates with everything else.  Until 0282 the
assets were made by an ad-hoc script that was never committed, so the pack
format had to be reverse-engineered from notice_sd.h.  It is:

    byte = (b << 4) | (g << 2) | r          each 2-bit field (MSB, LSB)

with the four reachable levels per channel 0, 1/3, 2/3, 1 of full scale (the
270/470/75 ohm ladder), i.e. the DAC emits level**2.2 of full scale.  A source
colour is therefore snapped in *code space* to the nearest of
[0, 1/3**(1/2.2), (2/3)**(1/2.2), 1] * 255 -- no dithering: these are notices,
flat colour and flat text read better than a speckled ramp.

Style, matched from notice_sd.h (measured off its render): headline in
DejaVu Sans Bold 38 px brand orange, subline in DejaVu Sans 20 px light grey,
centred, headline ink from y=29, subline ink from y=92.

    ./make_notice.py --name no_photos \
        --headline "No photos on card" --subline "Add photos, then power cycle"

    ./make_notice.py --verify notice_sd.h   # re-render a known asset and compare
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 480, 140
GAMMA = 2.2
LEVELS = np.array([0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0], dtype=np.float32)
# what the DAC shows for each level, in 8-bit sRGB code space
CODE_LEVELS = np.power(LEVELS, np.float32(1.0 / GAMMA)) * 255.0

ORANGE = (255, 155, 56)      # brand orange: the same 0x1B the C code uses
GREY = (212, 212, 212)       # level-2 grey
HEAD_TOP, HEAD_SIZE = 29, 38
SUB_TOP, SUB_SIZE = 92, 20
FONT_DIR = "/usr/share/fonts/dejavu-sans-fonts"
FONT_HEAD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
FONT_SUB = os.path.join(FONT_DIR, "DejaVuSans.ttf")


def render_line(text, font_path, size, colour, ink_top, canvas):
    font = ImageFont.truetype(font_path, size)
    probe = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(probe).text((20, 20), text, fill=255, font=font)
    ink = np.array(probe) > 110
    ys, xs = np.where(ink)
    if len(ys) == 0:
        raise SystemExit("make_notice: empty line %r" % text)
    box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    x = (W - (box[2] - box[0])) // 2
    draw = ImageDraw.Draw(canvas)
    draw.text((int(x - box[0] + 20), int(ink_top - box[1] + 20)), text, fill=colour, font=font)
    return (int(x), int(ink_top), int(x + (box[2] - box[0])), int(ink_top + (box[3] - box[1])))


def to_dac_bytes(im):
    """Nearest DAC level per channel in code space, packed (b<<4)|(g<<2)|r."""
    a = np.asarray(im.convert("RGB"), dtype=np.float32)
    idx = np.abs(a[:, :, :, None] - CODE_LEVELS[None, None, None, :]).argmin(axis=3)
    r, g, b = idx[:, :, 0], idx[:, :, 1], idx[:, :, 2]
    return ((b << 4) | (g << 2) | r).astype(np.uint8)


def write_header(path, guard, name, data):
    lines = [
        "/* %s -- 480x140 RGB222, PORTRAIT space (upright as the viewer sees it) */" % name,
        "#pragma once",
        "#include <stdint.h>",
        "#define NOTICE_%s_W %d" % (guard, W),
        "#define NOTICE_%s_H %d" % (guard, H),
        "static const uint8_t NOTICE_%s[%d] = {" % (guard, data.size),
    ]
    flat = data.reshape(-1)
    for i in range(0, flat.size, 24):
        lines.append("    " + ",".join("0x%02x" % v for v in flat[i:i + 24]) + ",")
    lines.append("};")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", help="asset name, e.g. no_photos -> notice_no_photos.h")
    ap.add_argument("--headline", default="")
    ap.add_argument("--subline", default="")
    ap.add_argument("--out", default=None)
    ap.add_argument("--png", default=None, help="also write the 8-bit render here")
    ap.add_argument("--verify", default=None, metavar="HEADER",
                    help="re-render this header's text and diff the bytes")
    args = ap.parse_args()

    if args.verify:
        return verify(args.verify)

    if not args.name or not args.headline:
        raise SystemExit("make_notice: --name and --headline are required")

    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    boxes = [render_line(args.headline, FONT_HEAD, HEAD_SIZE, ORANGE, HEAD_TOP, canvas)]
    if args.subline:
        boxes.append(render_line(args.subline, FONT_SUB, SUB_SIZE, GREY, SUB_TOP, canvas))

    for (x0, y0, x1, y1) in boxes:
        if x0 < 8 or x1 > W - 8 or y1 > H - 4:
            raise SystemExit("make_notice: ink box %r leaves the 480x140 asset" % ((x0, y0, x1, y1),))

    data = to_dac_bytes(canvas)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "src", "notice_%s.h" % args.name)
    write_header(out, args.name.upper(), "notice_%s" % args.name, data)
    if args.png:
        canvas.save(args.png)
    print("%s: %d B, ink boxes %s" % (out, data.size, boxes))
    return 0


def verify(header):
    """Re-render notice_sd from its measured text and report the byte agreement."""
    import re
    txt = open(header).read()
    body = txt[txt.index("{") + 1: txt.rindex("}")]
    ref = np.array([int(v, 16) for v in re.findall(r"0x([0-9A-Fa-f]{2})", body)],
                   dtype=np.uint8).reshape(H, W)
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    render_line("SD card not found", FONT_HEAD, HEAD_SIZE, ORANGE, HEAD_TOP, canvas)
    render_line("Check the card, then power cycle", FONT_SUB, SUB_SIZE, GREY, SUB_TOP, canvas)
    got = to_dac_bytes(canvas)
    same = (got == ref).sum()
    print("%s: %d/%d bytes identical (%.2f%%), %d differ"
          % (header, same, ref.size, 100.0 * same / ref.size, ref.size - same))
    return 0


if __name__ == "__main__":
    sys.exit(main())
