# 0377 — propane alarm: empirical threshold + latch-until-acknowledged

Firmware: `propane-377-alarm.yaml` (fw `0377.1`), on the ESP32 DevKit V1 rig
(`propane-bench-test-32`, MAC 4c:c3:82:da:d5:68, 192.168.1.234).
Supersedes the 0367.1 trip/reset behaviour; keeps the burn-in publishing.

## What this rung adds over 0367.1

| 0377 requirement | Implementation |
|---|---|
| Latch until acknowledged | states `idle → alarming → quiet`; recovery does **not** clear it |
| Ack = explicit ack **and** Rs ≥ reset | `Acknowledge Alarm`; ack below reset buys 60 s quiet, then re-sounds |
| Averaging window as an HA tunable | `Averaging Window` (5–60 s, default 20), sampled at 1 s and averaged in the interval — not an ESPHome filter, whose window is fixed at compile time |
| Threshold / reset tunables | `Alarm Trip Fraction` 0.55, `Alarm Reset Fraction` 0.75, both restored on reboot |
| Parked-channel diagnostics | A1/A2/A3 published; **parking is physical and still open** |
| Sensor-fault guard | A0 outside 0.02–2.00 V for 10 s → `Sensor Fault` + distinct double-blink LED, alarm suppressed |
| Autonomous alarm | no HA/WiFi in the decision path; proven by dropping WiFi with the alarm active |
| Outputs | LED GPIO25, passive piezo GPIO26 via LEDC 2700 Hz |

## Bench injection (declared equivalence)

`Bench Inject A0` (−1 = off) overrides A0 volts *inside the pipeline the ADC
feeds*, so the averaging, threshold, latch, ack and fault paths are the shipped
code. It is the task's "resistor substitution **or equivalent**". It does **not**
exercise the ADC or a real open circuit, and no physical resistor substitution
or A0 disconnect was performed this run.

## Bench results (2026-12-09, device clock via SNTP, MDT)

| Case | Action | Result |
|---|---|---|
| baseline | 30 s clean air, window 20 s | Rs 51.30 kΩ, sd 0.24 (0.5 %) |
| spike only | one 1 s dip to ratio 0.45 then back | **no alarm** |
| sustained | ratio 0.50 held | **ALARM** at ratio 0.55 |
| ack while gas present | ack at ratio 0.53 | quiet **57.6 s**, then **RE-SOUND** |
| ack after recovery | ratio 1.00, then ack | **cleared** |
| fault guard | A0 = 0.000 V (open divider) | **fault at 30 s** (20 s window + 10 s dwell), cleared 4 s after returning to the ADC |
| tunables | window → 5 s, restart | 5 s, trip 0.55, reset 0.75, R0 51.3, armed state all survived reboot |
| autonomy | alarm active, WiFi off 45 s | alarm stayed active; event log `WIFI-DOWN begin 09:55:34 / end 09:56:19` |

Device event log after the run:

```
09:52:55 ALARM trip: ratio 0.55 <= 0.55 | 09:52:58 ACK while gas present (0.53): quiet 60 s |
09:53:59 quiet ended, gas still present: RE-SOUND ratio 0.50 | 09:54:25 ACK + Rs recovered (1.00): cleared |
09:56:19 WIFI-DOWN end, link requested | 09:57:58 FAULT raised (A0 out of 0.02..2.00 V) | 09:58:02 FAULT cleared
```

## Baseline: NOT SETTLED

Burn-in began 2026-12-08 12:35 MST; the 24 h mark is 2026-12-09 12:35 MST.
At 09:58–10:01 MST the clean-air Rs drifted 58.4 → 51.3 → 54.4 kΩ across the
session (a 12 % swing in minutes), so the task's own settling rule
(drift < 5 % over a rolling 4 h) cannot be met yet and **no baseline is
captured**: `R0 Baseline` is left at 0 and the alarm is **disarmed**.
`Rs Hourly Sample` keeps logging the curve; capture R0 after 12:35 MST (48 h
preferred) with `Capture Baseline (R0 = current Rs)`.

## Open items (physical, need a bench session)

1. **Park A1/A2/A3** with 10 kΩ to GND. They read 0.554 / 0.562 / 0.551 V now
   (floating, as the task says they will). The alarm path only reads A0, so
   this is a hygiene/robustness item, but the task requires ~0 V before arming.
2. **Real A0 disconnect** for the fault criterion — the guard is proven by
   injection, not by pulling the wire.
3. **Audible/visible alarm** was not confirmed by a human this run; the output
   drive code runs (rung 1b proved LED + buzzer on these pins) but nothing on
   the bench could hear it.
4. **On-device ack input** — no spare GPIO/button on this rig, so ack is
   HA-only, which the task allows for this rung; a physical button is a
   follow-up.

## The 2026-12-11 07:22 "nuisance trip" was a bench injection, not a gas event

Full analysis: `logs-0377/04-event-2026-12-11-analysis.txt`; raw recorder
history: `logs-0377/05-event-2026-12-11-entities.txt`; replay:
`logs-0377/replay_0377_event.py`.

- `Bench Inject A0` was set to **0.90 V** at 07:22:06 and cleared at 07:24:11.
  The raw ADC (`ADS A0`) stayed flat at **0.322 V** through the whole window, and
  the parked channels A1/A2/A3 stayed flat at 0.034-0.038 V — so nothing physical
  moved and the supply did not sag.
- `A0 Averaged` followed the injection (0.3235 -> 0.5542 -> 0.8424 -> 0.9000 ->
  0.3243), which is exactly what the override branch does: it replaces the
  sample *before* the averaging buffer.
- The logic then did what it is specified to do: trip at ratio 0.54, ACK while
  gas present -> 60 s quiet, RE-SOUND at 07:23:41, operator disarm at 07:23:47.
  The replay script reproduces every transition within 1 s.
- **No hysteresis change is warranted for this event.** Trip 0.55 / reset 0.75,
  the tunable 20 s window and latch-until-ack are already the hysteresis.
- Disclosed weakness (unchanged, needs a decision): the window is an arithmetic
  **mean**, so a single deep outlier can pull it across the trip line; a median
  would not. Recommend a selectable mean/median mode with the next firmware edit.

**Known display defect:** `R0 Baseline` reads `0.0` in HA after every reboot
while the alarm keeps using the restored 61.0679 kΩ (proven by the ratio, not by
the number entity). Fix with the next firmware change — an operator who trusts
that 0.0 and presses "Capture Baseline" would re-baseline onto the current Rs.

## Baseline: still not settled — temperature-dominated, not burn-in

Hourly clean-air medians (MST): night windows 69.4 / 62.9 / 66.4 / 70.2 kΩ for
Dec 10-13 — non-monotone, oscillating within ~±6 % of ~67 kΩ, so **burn-in
maturity is closed**. But a single night window still spans 60.1-81.0 kΩ (35 %),
so the `<5 %/4 h` settling gate is not met on any window. A fixed R0 cannot be
honest until temperature/humidity is compensated (BME280 on the existing I2C
bus) — that is 0405's compensation question, not more waiting.

## Files

- `propane-shootout/propane-377-alarm.yaml` — firmware
- `propane-shootout/logs-0377/` — raw driver output from the run, plus the
  2026-12-11 event analysis (`04-*`), its entity history (`05-*`) and the
  replay script
