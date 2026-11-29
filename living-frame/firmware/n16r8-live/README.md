# n16r8-live -- 0244 frame side

YD-ESP32-S3 N16R8 living frame: VGA DAC output, SD library, ESP-NOW link, and
the physical button that starts the photo flow.

    build / flash:  pio run -e n16r8-photo -t upload     (640x480, 16-line bounce)

## Flow

    press (GPIO14 -> GND, pull-up, 30 ms debounce)
      -> panel shows 3, 2, 1 (one second each, block digits)
      -> 'F','T' SHOOT to the camera
      -> 1,280 ESP-NOW chunks arrive (~1.6 s while associated; ~6.5 s unassociated)
      -> SHA-256 checked against the sender's; on a match the frame is written
         to /sdcard/LIVE/LIVE####.BIN (307,200 B) and shown
      -> cycling resumes over the whole LIVE library at 10 s per image

Presses during a countdown or a transfer are ignored.  The library is separate
from 0243's `/sdcard/FRAMES` (800x600) and from `/NEWCARD.BIN`; nothing here
formats a card -- `format_if_mount_failed` is false everywhere.

## SD bring-up (this is the part that bites)

The card in this rig does not answer the stock driver cold.  Two things are
required, both learned the hard way:

1. **The 0239 fold**: 74+ clocks with CS high, one throwaway CMD0 on the raw bus
   at 400 kHz, then release the bus so `esp_vfs_fat_sdspi_mount` can initialise
   SPI2 itself.  Without it the mount returns `ESP_ERR_TIMEOUT (263)`.
2. **Retries**: first-init is intermittent (`ESP_ERR_INVALID_CRC (265)` is normal
   on attempt 1).  Up to six attempts, each re-running the fold; the failure path
   must `spi_bus_free(SPI2_HOST)` or the next fold dies with
   `ESP_ERR_INVALID_STATE`.

## Files

- `src/main.c` -- VGA driver, panel start, report partition, fallback photograph
- `src/live.c` -- SD library, button, countdown, SHOOT, ESP-NOW receive, slideshow

The console on this bench is unusable (the FT232R returns a fixed byte cycle),
so every claim the app makes is written to the `report` flash partition and read
back with `esptool read_flash 0x310000 0x10000 report.bin`.

## What the panel says when there is nothing to show (0282)

Three states, three different messages.  The first two are 0277's; the third is 0282's.

| the card | the panel |
|---|---|
| no card, or unreadable | "SD card not found / Check the card, then power cycle" -- held; the card is retried every 10 s |
| readable, 0 photos | "No photos on card / Add photos, then power cycle" -- held; storing a photo ends it |
| readable, photos | splash, then the first photo, then the slideshow |

"A readable card with no photos" is deliberately *not* the SD error: the card is fine,
the library is empty, and the two want different things done about them.

Notices are 480x140 portrait-space RGB222 assets generated from text by
`tools/make_notice.py` -- committed in 0282, because the generator for the earlier
assets was never kept:

    ./tools/make_notice.py --name no_photos \
        --headline "No photos on card" --subline "Add photos, then power cycle"

It packs `(b << 4) | (g << 2) | r`, four levels per channel at 0, 1/3, 2/3 and 1 of
full scale, and re-renders `src/notice_sd.h` to 97.7 % of its bytes from the text alone
(`--verify`); the residue is freetype antialiasing, not layout.

`env:n16r8-photo-empty` is a **bench instrument, never shipped**: it makes a readable
card report an empty library (`-DEMPTY_LIBRARY_SIM`), so the middle state can be
exercised without pulling the card or changing a byte on it.

## The prompts have a mouth now (0286)

Both prompts ask their question from a rotating set of five lines -- Stephen's
wording, verbatim:

| prompt | lines |
|---|---|
| keep/discard, after a shoot | "Keeper or kindling?" / "Wall-worthy, or bin it?" / "Frame it or forget it?" / "Keep it, or it never happened?" / "Worth the wall space?" |
| hold-to-delete | "Shred it? No take-backs." / "Nuke it from orbit?" / "This one's getting the boot. Sure?" / "This one's getting evicted." / "Last showing for this photo." |

Rotation is **round-robin per prompt**, so five shows walk the whole set in order
and then start over; the log names the line shown (`flavor     : keep prompt 3/5
"Frame it or forget it?"`).  Only the question rotates.  The answers, the hold
times and the instruction line under the question ("press = keep  hold 2 s =
discard") are unchanged -- the instruction line is copied byte for byte out of the
0258 strips, which is why `prompt_strip.h` / `delete_strip.h` stay in the tree as
the generator's style base even though nothing compiles them in any more.

`tools/make_strip.py` generates `src/flavor_strips.h`: headline DejaVu Sans Bold
(`FLAVOR_FONT` overrides the face; otherwise the Fedora/Debian location, then
fontconfig's DejaVu Sans Bold),
brand orange, ink top y=15 (the size measured back off the 0258 strips), shrunk to
the largest size <= 26 px that still leaves a 16 px margin -- 26 for the keep set,
23 for the longer delete set.  It also writes the ten strips as PNGs to
`bench/flavor/`, which is exactly what the DAC is fed.  Nothing in the build
regenerates the header, so the drift guard is a check rather than a step:
`./tools/make_strip.py --check` exits 1 when the committed header no longer
matches a fresh render.

`env:n16r8-photo-flavor` is a **bench instrument, never shipped**: at boot it puts
all ten strips through the real `build_confirm_view()` + `publish()` path over a
synthetic photo and logs each one's CRC, so the strips can be seen on the frame
without a hand on the button.  It never answers a prompt and never writes to the
card.
