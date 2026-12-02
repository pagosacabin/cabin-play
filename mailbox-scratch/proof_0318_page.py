#!/usr/bin/env python3
"""0318 regression proof — PAGE half (Chromium, real page, real functions).

Cases:
  A  growth skips a barbarian-held town across the ply 3/6/9 ticks while an
     unheld town grows on schedule
  B  once the barbarians are destroyed the town regrows
  C  co-occupied assault (militia 2 + barbarians 2): a strong attacker takes it
     with both groups cleared; a 1-army attacker is not guaranteed anything but
     a capture still clears both; no owned tile ever carries barbarians
  D  the Docs screen and the bridge-prompt rules string carry the new sentence

Usage: /usr/bin/python3 proof_0318_page.py [url]
"""
import json
import sys

from playwright.sync_api import sync_playwright

TARGET = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8985/index.html"
fails, errors = [], []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SETUP = r"""
() => {
  S = newState(fixedLayout(V11_SHAPE));
  S.winner = null;
  const towns = Object.keys(S.tiles).filter(id => S.tiles[id].terrain === "town").sort();
  const held = towns[0], free = towns[1];
  S.tiles[held].barbarians = 2; S.tiles[held].militia = 0;
  S.tiles[held].owner = null; S.tiles[held].armies = 0;
  S.tiles[free].barbarians = 0; S.tiles[free].militia = 1;
  S.tiles[free].owner = null; S.tiles[free].armies = 1;
  return {held: held, free: free};
}
"""

GROW = r"""
(ply) => {
  S.ply = ply;
  growTownsIfDue();
  return {ply: S.ply, barb: document.__barb || 0};
}
"""


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(TARGET)
        page.wait_for_timeout(600)
        # leave the splash out of the way; the state functions are global anyway
        page.evaluate("() => { try { document.querySelectorAll('.screen').forEach(s => s.classList.add('hidden')); } catch (e) {} }")

        ids = page.evaluate(SETUP)
        held, free = ids["held"], ids["free"]
        print("== A/B growth on a barbarian-held town vs a free town (%s, %s)" % (held, free))

        def grow(ply):
            return page.evaluate("""(args) => {
                S.ply = args.ply;
                growTownsIfDue();
                return {held: S.tiles[args.held].militia, free: S.tiles[args.free].militia,
                        heldBarb: S.tiles[args.held].barbarians};
            }""", {"ply": ply, "held": held, "free": free})

        g3 = grow(3)
        check("ply 3: held town stays 0 militia, free town grows to 2",
              g3["held"] == 0 and g3["free"] == 2, json.dumps(g3))
        g6 = grow(6)
        check("ply 6: held town still 0, free town 3", g6["held"] == 0 and g6["free"] == 3, json.dumps(g6))
        g9 = grow(9)
        check("ply 9: held town still 0, free town capped at 4", g9["held"] == 0 and g9["free"] == 4, json.dumps(g9))

        # B: the barbarians are destroyed -> the town regrows
        page.evaluate("""(held) => { S.tiles[held].barbarians = 0; }""", held)
        g12 = grow(12)
        check("after liberation the town regrows (0 -> 1)", g12["held"] == 1, json.dumps(g12))
        g15 = grow(15)
        check("and keeps growing (1 -> 2)", g15["held"] == 2, json.dumps(g15))

        print()
        print("== C co-occupied assault on the page")

        def cooccupied(armies):
            return page.evaluate("""(args) => {
                S = newState(fixedLayout(V11_SHAPE));
                S.winner = null; S.ply = 4;
                const ids = Object.keys(S.tiles);
                const towns = ids.filter(id => S.tiles[id].terrain === "town").sort();
                const target = towns[0];
                const nb = neighbors(target).filter(id => S.tiles[id].terrain !== "capital"
                                            && S.tiles[id].terrain !== "town")[0];
                S.tiles[target].barbarians = 2;
                S.tiles[target].militia = 2;
                S.tiles[target].owner = null;
                S.tiles[target].armies = 0;
                const f = S.tiles[nb];
                f.owner = "nord"; f.armies = args.armies; f.immobile = 0; f.spent = 0;
                // fixedLayout may seed a barbarian camp on the staging tile; clear it,
                // or the fixture itself owns a tile that carries barbarians.
                f.barbarians = 0; f.camp = false;
                const ok = doMove("nord", nb, target, args.armies);
                const t = S.tiles[target];
                const ownedWithBarb = Object.keys(S.tiles).filter(id => S.tiles[id].owner !== null
                                            && (S.tiles[id].barbarians || 0) > 0);
                return {ok: ok, from: nb, target: target, owner: t.owner,
                        armies: t.armies, militia: t.militia, barbarians: t.barbarians,
                        ownedWithBarb: ownedWithBarb};
            }""", {"armies": armies})

        strong = cooccupied(20)
        print("   strong attacker:", json.dumps(strong))
        check("strong attacker takes the town", strong["owner"] == "nord", json.dumps(strong))
        check("the captured tile has 0 militia and 0 barbarians",
              strong["militia"] == 0 and strong["barbarians"] == 0, json.dumps(strong))
        check("no owned tile carries barbarians", strong["ownedWithBarb"] == [], str(strong["ownedWithBarb"]))

        caps, bad = 0, []
        for _ in range(60):
            r = cooccupied(1)
            if r["owner"] == "nord":
                caps += 1
                if r["militia"] != 0 or r["barbarians"] != 0:
                    bad.append(r)
            if r["ownedWithBarb"]:
                bad.append(r)
        check("60 one-army assaults: every capture cleared both groups, no owned tile carried barbarians",
              not bad, "%d captures in 60; %d violations" % (caps, len(bad)))

        print()
        print("== D the sentence is on the Docs screen and in the bridge rules string")
        docs = page.inner_text("#screen-docs") if page.query_selector("#screen-docs") else ""
        sentence = "if militia and barbarians are ever both present, an attacker must clear both groups to take the town"
        check("Docs screen carries the both-defenders sentence",
              sentence.lower() in docs.lower(), "docs chars %d" % len(docs))
        check("Docs town-growth paragraph says an occupied town does not regrow",
              "does not regrow" in docs.lower(), "")
        rules = page.evaluate("() => statePayload('nord').rules")
        check("bridge-prompt rules string carries the sentence",
              "does not regrow until the barbarians are destroyed" in rules
              and "an attacker must clear both groups" in rules,
              "%d chars" % len(rules))

        check("no JS page errors", not errors, str(errors[:3]))
        browser.close()

    print()
    print("RESULT: " + ("ALL PASS" if not fails else "%d FAILURES" % len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
