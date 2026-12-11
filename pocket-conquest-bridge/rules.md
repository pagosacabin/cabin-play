# Pocket Conquest — rules

*The 7×7 ruleset — 7×7 field, town growth, treasures, a tech tree, fog of war and
barbarians. Paper-playable: everything below works with dice, tokens and simple
arithmetic. The bridge reports `version 1.1` for this ruleset.*

**Product version: 0.8.** The game ships as Pocket Conquest 0.8 — the tenths are a
product scale, not a ruleset scale. `v1.0` (6×5) and `v1.1` (7×7) are ruleset
names, kept because share codes, saves and the bridge's `version` field carry
them. 0.9 when the Advanced archetypes, the mode badge and the turn-cap decision
land; 1.0 after Bethany's playtest of the final build and a round of real games
needing no structural fixes.

## The board

A 7×7 grid, columns A–G and rows 1–7. Every tile is orthogonal to its
neighbours (no diagonals).

- **Capitals** — Nordhold (Nordhold's side, S) and Emberhold (Ember's side, R),
  one in rows 1–2 and one in rows 6–7, at least five Manhattan steps apart,
  never on a hill. A capital pays 5 gold and is how you win: occupy the enemy
  capital and the game ends at once.
- **Hills** — seven fixed hill tiles (B1, C2, D4, F1, A5, D6, G3 on the fixed
  board). A defender on a hill adds +1 to every assault round.
- **Towns** — four towns: Northford (militia 1), Crossroads (militia 2),
  Southmere (militia 1), Millbrook (militia 1). A town pays 4 gold to its owner
  and its militia defends it before any stack does.
- **Plains** — everything else: 2 gold.

A new game starts with both capitals held by their own side and 10 gold a side.
Nordhold always moves first; Emberhold starts with 4 armies to Nordhold's 3 as
the second player's compensation. (A 6×5 game keeps the old 3/3 setup.)

## Income and building

At the end of your turn you collect gold: capital 5, each town you own 4, every
other tile you own 2 (a plain or a hill you have claimed).

- Building costs 5 gold per army and happens only at your capital or at a town
  you own.
- You may not build at a town captured this turn.
- Armies raised this turn cannot move this turn. Only the newly raised armies
  are immobile: a stack of 3 that builds 1 may still move 3 of its 4.

## Moving

- A stack moves one tile orthogonally, and any part of it may be left behind
  (splitting is allowed).
- Moving onto an empty or friendly tile claims it. A tile keeps its owner until
  somebody takes it.
- Each army may move once per turn. A stack may split: move part of it, and
  the armies left behind are still fresh and may move too. An army that has
  moved or fought is *spent* until the end of the turn (a stack with spent
  armies is marked `~`).
- Merging follows the same count: moving fresh armies onto a stack spends only
  the arrivals, so the merged stack may move its fresh count onward and no army
  ever moves twice.
- **Logistics** (tech) lets a stack move two tiles along an unblocked path. A
  stack that moves two tiles may not attack that turn, and may not move through
  a tile that would fight.

## Combat (assault)

An assault is fought in rounds. Each round:

- attacker total = attacking armies + 1d6 (+2 with an attack relic held on the
  attacking tile) (+1 with Smithing) (+2 with Siege when the target is a town or
  a capital)
- defender total = defending armies + 1d6 (+1 on a hill) (+2 with a defense
  relic on the defended tile) (+1 with Fortification)

The higher total wins the round; a tie goes to the defender. The loser loses 1
army plus 1 more for every 3 points of margin (margin 1–2: 1 army, 3–5: 2, 6–8:
3, and so on). The winner loses nothing.

Rounds repeat until one side is wiped out or the attacker breaks off. A stack
keeps fighting only while its remaining armies are strictly greater than the
defenders'; otherwise it stops and stays where it is, its surviving armies
spent, with its losses. A tile falls only when its defenders reach 0; the surviving attackers
then move in.

**Pincer (+).** A friendly stack adjacent to the target may join: it adds its
armies to every round, stays where it is, and takes losses after the main
stack. Both stacks are spent for the turn.

**Towns.** A town with militia fights with its militia, not with the owner's
stack. A neutral town is defended by its militia alone; taking it leaves you
owning the town with 0 militia, and it regrows under town growth.

## Treasures

3-4 plain tiles carry a treasure (2–3 in the 6×5 game), at least two tiles
from every capital and town, and only one kind of hidden content per tile.

- **Gold cache** — the first stack to move onto the tile gains 10 gold; the
  cache is then gone and the tile is an ordinary owned plain.
- **Reinforcements** — the first stack to move onto the tile gains 3 armies;
  then gone.
- **Relic** — stays on its tile and belongs to the tile's owner: an attack relic
  adds +2 when its holder attacks from that tile, a defense relic adds +2 when
  its holder defends it. Taking the tile takes the relic with it.

## Tech tree

Six flat techs, no prerequisites. At most one research per turn, at any point
during your own turn before you end it — after moving or building is fine. Its
cost is paid at once, and both sides may research.

| Tech | Cost | Effect |
|---|---|---|
| Smithing | 10 gold | +1 on every assault round your stacks attack |
| Fortification | 10 gold | +1 on every assault round your stacks defend |
| Logistics | 15 gold | your stacks may move 2 tiles (but then may not attack) |
| Banking | 15 gold | each town you own pays 5 instead of 4 |
| Siege | 10 gold | +2 on every assault round against a town or a capital (never against armies in the open or a barbarian camp) |
| Cartography | 10 gold | fog-on 7×7 games only: reveal the enemy capital and every fixed feature — towns, camps and treasures (never an army count) |

Tech bonuses add to relic bonuses (a relic +2 and Smithing +1 is +3). On paper,
keep a token per tech beside your gold.

## Fog of war

- **Face-down at start:** every town, every treasure (and the tile that holds
  it) and every barbarian camp. **Face-up from the start:** capitals, hills and
  plains.
- **Setup reveal:** every capital and every tile adjacent to it is revealed to
  both sides before the first turn, so neither side starts blind.
- **Reveal rule:** when one of your stacks stands on a tile or moves adjacent to
  it, flip that tile face-up. It stays revealed for you for the rest of the
  game. On paper: turn the token over and leave it turned.
- Hidden contents are never shown to the other side until revealed: you may see
  that a tile is face-down, never what is under it. Moving a stack onto a
  face-down tile flips it as you arrive (and may start an assault).

## Barbarians

- Three camps sit face-down on plain tiles. Each camp starts with **2 barbarian
  armies**.
- A camp is revealed exactly like any other hidden tile: when a player stack
  moves adjacent to it.
- **After each player's turn ends**, every barbarian stack moves one
  tile toward the nearest player stack or town. Orthogonal only. If two targets
  are equally near, it moves toward the one with the lowest tile name (A1 before
  A2). Ties between two equally good steps go to the lower tile name too. The
  march is not limited to revealed stacks: fog hides where a hidden stack went,
  it does not freeze it (0392 iteration 8).
- If the stack enters a tile holding a player stack, it attacks it as the
  attacker under the assault rules. If it enters a town, it attacks the town's
  militia the same way.
- If barbarians wipe out a town's militia they **occupy** the town: it pays no
  income to anyone until a player stack destroys the occupying barbarians. Then
  the town is normal again with 0 militia and regrows. An occupied town has 0
  militia and never holds a stack, so the only thing defending it is the
  barbarian stack itself. If militia and barbarians are ever both present on one
  town, an attacker must clear both groups to take it.
- Attacking an occupied town with a stack means fighting the barbarians that
  hold it, and you take the town only if you destroy them. If your stack breaks
  off, the barbarians keep the town.
- Destroying a camp's stack **clears the camp**: the tile becomes an ordinary
  plain and can be claimed by walking in.
- Barbarian stacks never build, never research, never take income, and never
  move onto a capital tile. They do not fight one another.

On paper: roll the barbarian attacks like any other assault (they get no relic
and no tech bonus), and move one token per revealed camp after each player's
turn.

## Town growth

At the start of every third turn (turns 3, 6, 9, …) each town on the board gains
1 militia, up to a maximum of 4 — owned or neutral. A town occupied by
barbarians does not grow: it comes back with 0 militia and starts growing only
once a player stack has destroyed the occupying barbarians. On paper: add a
token or turn a die to show the militia, and skip a town with a barbarian token
on it.

## Winning

Occupy the enemy capital with any stack and you win immediately. There is no
other ending.

## Turn order

1. Do your turn's actions in any order: research (optional, at most one, any
   time before you end the turn), build at your capital or an owned town, and
   move stacks and fight assaults.
2. End your turn: collect income, then barbarian stacks move (fog and
   barbarians rules above), then the other side begins.
