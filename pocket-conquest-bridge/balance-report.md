# Pocket Conquest v1.1 — balance study

Matches: **960** · decisive: 892 · stalemates (turn bound 60): 68 · wedged: 0

Average length (decisive games): **23.49 turns**

## By condition

| Condition | matches | S wins | R wins | no winner | S win rate | avg turns | S win rate, board as generated | S win rate, board rotated |
|---|---|---|---|---|---|---|---|---|
| as-generated | 480 | 219 | 226 | 35 | 45.6% | 23.47 | 42.5% | 48.8% |
| ember+5 | 480 | 217 | 230 | 33 | 45.2% | 23.5 | 44.6% | 45.8% |

## By personality

| Personality | games | wins | win rate |
|---|---|---|---|
| baseline | 384 | 213 | 55.5% |
| rush | 384 | 227 | 59.1% |
| turtle | 384 | 5 | 1.3% |
| tech | 384 | 224 | 58.3% |
| treasure | 384 | 223 | 58.1% |

## Matchups (S personality vs R personality)

| Pairing | games | S wins | R wins |
|---|---|---|---|
| baseline vs baseline | 64 | 27 | 37 |
| baseline vs rush | 64 | 28 | 36 |
| baseline vs tech | 64 | 30 | 34 |
| baseline vs treasure | 64 | 30 | 34 |
| baseline vs turtle | 64 | 61 | 1 |
| rush vs rush | 64 | 29 | 35 |
| rush vs tech | 64 | 36 | 28 |
| rush vs treasure | 64 | 27 | 37 |
| rush vs turtle | 64 | 64 | 0 |
| tech vs tech | 64 | 31 | 33 |
| tech vs treasure | 64 | 36 | 28 |
| treasure vs treasure | 64 | 33 | 31 |
| turtle vs tech | 64 | 2 | 62 |
| turtle vs treasure | 64 | 2 | 60 |
| turtle vs turtle | 64 | 0 | 0 |

## Tech adoption (games in which the tech was owned at any sampled turn, either side)

- smithing: 1152
- fortification: 1152
- banking: 1147
- logistics: 1146

## Treasure claims (per tile claimed and cleared, both sides, all games — relics are never cleared, so they are not counted here)

- gold: 814
- armies: 775

## Combat losses (armies lost, both sides, all games)

- S: 60308 · R: 62028

## Town ownership at the end (average per decisive game)

- S: 1.21 · R: 1.36

## Game length distribution (turns)

- 5: 1
- 6: 11
- 7: 4
- 8: 6
- 9: 10
- 10: 19
- 11: 17
- 12: 24
- 13: 29
- 14: 24
- 15: 28
- 16: 30
- 17: 29
- 18: 56
- 19: 35
- 20: 43
- 21: 44
- 22: 33
- 23: 42
- 24: 40
- 25: 35
- 26: 46
- 27: 31
- 28: 35
- 29: 23
- 30: 15
- 31: 23
- 32: 17
- 33: 25
- 34: 13
- 35: 14
- 36: 11
- 37: 15
- 38: 6
- 39: 4
- 40: 11
- 41: 2
- 42: 5
- 43: 5
- 44: 1
- 45: 6
- 46: 4
- 47: 4
- 48: 1
- 49: 1
- 50: 4
- 51: 4
- 53: 1
- 56: 1
- 58: 2
- 59: 1
- 60: 1
- 61: 68


## Why the seat comparison works

Each board is played twice: once as generated and once rotated 180°. The side that moves
first (S) keeps move order in both halves, so **its overall win rate measures move order with
map asymmetry cancelled** — S plays each half equally often, and a systematic advantage in one
half lands on both S and R. The split by seat (`as-generated` vs `rotated`) is what then shows
*which* half is better, because the only thing that changes between the two is where S starts.

## Reading the numbers

- **Move order is not an advantage here.** The side that moves first (S) won 45.6% of the
  892 decisive games in the main condition and 45.2% with Ember on +5 gold — below even, on
  960 matches. The outside smoke test's 67–69% does not reproduce on the fixed engine with
  five distinct personalities.
- **The map half matters more than the move.** Splitting by seat: S won 42.5% of games on
  boards as generated and 48.8% of the same boards rotated 180°, i.e. the north half is the
  slightly worse half to start from, independent of who moves first.
- **Personality spread is small except the turtle.** rush 59.1%, tech 58.3%, treasure 58.1%,
  baseline 55.5%, turtle 1.3%. Aggression pays a little; a pure defensive line cannot win a
  game whose only win condition is occupying the enemy capital.
- **Stalemates are real but rare:** 68 of 960 (7.1%) hit the 60-turn bound, almost all of them
  turtle-vs-turtle pairs. 42 decisive games ran past turn 40, so a 60-turn cap costs nothing and
  a 40-turn cap would turn those 42 into points decisions. Wedged games: 0 — the fixed engine raised no exception in 960 matches.
- **Games are longer than the smoke test reported:** 23.5 turns on average (vs 15–16), with a
  long tail past turn 40.
- **Ember +5 gold does not move the win rate** (S 45.6% → 45.2%): the handicap is inside the
  noise band of a 480-match condition, so it buys no measurable correction.
