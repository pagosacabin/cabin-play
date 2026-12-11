# 0395 — HA publish cadence 1 Hz → 10 s

Firmware: `propane-377-alarm.yaml`. Flashed 2026-12-11 07:04 MST over OTA to
`propane-bench-test-32` (192.168.1.234). Compiled config hash `0x4b5fbd46`.

## What changed

The five 1 Hz HA-facing sensors became **internal**, and same-named template
mirrors publish at **10 s**:

| Entity (HA name unchanged) | Before | After |
|---|---|---|
| ADS A0 | ads1115, 1 s, published | ads1115 `a0_ads` internal 1 s; `ads_a0_ha` 10 s |
| A0 Averaged | template 1 s, published | `a0_avg` internal 1 s; `a0_avg_ha` 10 s |
| MQ-6 Sensor Volts | template 1 s, published | `sensor_volts` internal 1 s; `sensor_volts_ha` 10 s |
| MQ-6 Rs | template 1 s, published | `rs_kohm` internal 1 s; `rs_kohm_ha` 10 s |
| Rs over R0 | template 1 s, published | `rs_ratio` internal 1 s; `rs_ratio_ha` 10 s |

Unchanged: `ads1115` sampling (1 s), the 1 s interval that fills `a0_buf` and
runs the fault guard + alarm decision, the 250 ms output pattern, the alarm
number/switch/button entities, `Rs Hourly Sample` (1 h), parked A1–A3 (10 s),
uptime/WiFi (60 s), `Alarm State` (1 s, string — republishes only on change),
`Event Log` (5 s, string).

## Why this shape rather than a filter

An ESPHome `throttle` filter on the 1 s sensors would have throttled their
`.state` too, and the 1 s interval reads `id(a0_ads).state` to sample, the
fault/alarm path reads `id(a0_avg).state`, and the R0 "Capture Baseline"
button reads `id(rs_kohm).state`. Internal sensors + 10 s mirrors keep the
whole on-device chain at 1 s and throttle only what goes onto WiFi/recorder.

## Measured (HA REST API, `/api/history/period`, 2026-12-11)

Before (07:35–07:52 MST, old firmware): MQ-6 Rs 1090 samples / 19.9 min,
median gap **1.00 s**, **78,761 rows/day**; ADS A0 median 1.00 s, 71,628 rows/day.

After (07:04:30–07:11:30 MST, new firmware, post-boot): median gap **10.00 s**
on all five entities; Rs 8,951 rows/day, ADS A0 7,786, A0 Averaged 8,972,
Sensor Volts 8,941, Rs over R0 9,019 → **≈8.8–9.2× fewer recorder rows**.

## Alarm invariance

- Source: the diff touches only the sensor names/`internal:` flags and adds the
  mirror block. The 1 s interval lambda, fault guard, latch/quiet/re-sound
  logic, buttons and number entities are byte-identical (`git diff` has no hunk
  in those regions).
- Live injection re-test on the flashed build (`Bench Inject A0` = 0.9 V,
  alarm armed): trip `ratio 0.54 <= 0.55` → `alarming`; Acknowledge while gas
  present → `quiet (acked, gas present)`; 60 s later → `RE-SOUND ratio 0.27`.
  Parameters read back 0.55 / 0.75 / 20 s. Event Log carries the three lines.
  Injection returned to -1, alarm disarmed, sensor fault off, Rs back to 63 kΩ.
- The switch was turned **off** at 14:23:47Z, 6 s after the re-sound, by a
  client using the same HA user as this test's calls (logbook `call_service`
  `switch.turn_off`); it was not issued by this run. The alarm therefore ended
  the test disarmed, which is also its power-on default.

## R0 path

`Capture Baseline (R0 = current Rs)` still reads `id(rs_kohm).state`, which is
now the internal 1 s sensor — resolution unchanged. R0 itself survived the
reflash from NVS (`r0_kohm` restore, ratio 1.03 against Rs 63 kΩ at clean air),
so tonight's 21:30 clean-air capture is unaffected.
