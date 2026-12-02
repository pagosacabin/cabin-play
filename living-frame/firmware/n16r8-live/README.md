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
| mounted, but a write or a read fails mid-run (0334) | "Storage failure / Check the SD card" -- held; cleared by the first successful store or load, and the slideshow keeps retrying every 3 s so a re-seated card recovers without a power cycle |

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

## A card that mounts and then fails (0334)

0278's freeze was a card that mounted, then returned short writes and short reads: the
frame kept the last photo on the glass and said nothing.  0334 gives that state its own
notice (`Storage failure / Check the SD card`, generated the same way as the others with
`--headline "Storage failure" --subline "Check the SD card"`), held until the card
answers, and keeps retrying at 3 s so the recovery needs no power cycle.  A store that
fails on a full card or a full library is *not* this state -- those keep their existing
behaviour and no notice.

It also stops the library lying about what it holds: `live_scan()` counts only files that
are exactly one framebuffer (`FB_BYTES`), so a zero-length or short `LIVE<nnnn>.BIN` left
behind by a dying card is excluded from the count and the slideshow order and is unlinked
when the card allows it.  The next index is still max+1 over the files that are frames, so
a cleaned hole cannot overwrite a higher-numbered photo.

`env:n16r8-photo-storage-fault` is the matching **bench instrument, never shipped**: it
fails every store on the short-write path (`-DSTORAGE_FAULT_SIM`) without writing to or
deleting from the card, so the notice, its hold and its clear-on-recovery can be exercised
on a healthy card.  The zero-length case is exercised by planting an empty
`LIVE0001.BIN` on the card instead: the scan must skip and remove it.

## Card access with no card reader (0339)

The frame's card sits in the frame, so a bench host with no SD reader cannot plant,
list or remove a file.  `env:n16r8-photo-cardctl` (`-DCARDCTL`) adds a line-command
channel on the console UART, which the FTDI link already carries: the shipped code
plus a command task, nothing else -- the storage paths under test are unchanged.

| command | effect |
|---|---|
| `list` | every file in `/sdcard/LIVE` with its size; anything not exactly `FB_BYTES` is marked `[not a frame]`; then free space and mount state |
| `plant <LIVE0001.BIN> [bytes]` | create that name (default 0 bytes).  Refuses anything that is not `LIVE<digits>.BIN`, and refuses a name that already exists |
| `del <name> [force]` | remove that name.  A file of exactly `FB_BYTES` is a real photo and is refused without `force` |
| `free` | `esp_vfs_fat_info` on the mount |
| `rep` | print every record still on the 64 KiB `report` partition (read-only) |
| `reboot` | `esp_restart()`, so the boot scan sees a planted file without touching DTR/RTS |

`env:n16r8-photo-bench` is both instruments at once (`-DSTORAGE_FAULT_SIM -DCARDCTL`),
for the run where the fault has to be produced by a human press and then read back:
a boot erases the report, so producing and reading it must happen in the same boot.

Neither bench env ships.  `strings .pio/build/n16r8-photo/firmware.bin | grep -c cardctl`
is 0, and `n16r8-photo` builds without the code at all.

