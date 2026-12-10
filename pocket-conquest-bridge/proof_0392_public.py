#!/usr/bin/env python3
"""0392 proof -- the PUBLIC friend-PvP path, over https, no Tailscale.

Drives the deployed VPS bridge exactly as the served page does: same-origin base
`https://nordtronics.io/pocket-conquest-preview/bridge`, `Origin:
https://nordtronics.io`, the page's own statePayload shape. Creates a friend
session, joins it from a second client with the single-use invite, exchanges
moves both ways, and checks the trust boundary around it.

    python3 proof_0392_public.py                  # full run
    python3 proof_0392_public.py --resume <json>  # after a service restart:
                                                  # re-read the saved session

The script never writes to the bridge except through POST /friends (a game it
creates itself), and it is safe to re-run: every run makes its own game.
"""
import json
import sys
import urllib.error
import urllib.request

import proof_friends as pf   # payload builders; its own main() only runs as __main__

BASE = "https://nordtronics.io/pocket-conquest-preview/bridge"
ORIGIN = "https://nordtronics.io"
# The site sits behind Cloudflare, which answers the bot-shaped default
# urllib User-Agent with 403 / "error code: 1010" before nginx sees the request.
# A browser-shaped UA is what the page itself sends; this is a client detail of
# the proof, not a bridge setting.
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  [%s]" % detail) if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def req(method, path, body=None, token=None, timeout=25):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Origin": ORIGIN, "User-Agent": UA,
               "Accept": "application/json, text/plain, */*"}
    if data:
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Seat-Token"] = token
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw or "{}")
        except ValueError:
            return e.code, {"raw": raw}


def main(resume=None):
    if resume:
        session = json.loads(resume)
        status, game = req("GET", "/friends/%s" % session["id"], token=session.get("token"), timeout=20)
        check("after the restart the same session still reads", status == 200, str(status))
        check("the stored ply survived the restart", game.get("ply") == session["ply"],
              "%s vs %s" % (game.get("ply"), session["ply"]))
        check("the board survived the restart", bool((game.get("state") or {}).get("tiles")))
        return 0 if not fails else 1

    status, health = req("GET", "/health", timeout=15)
    check("the public bridge answers /health over https", status == 200 and health.get("ok"), str(status))
    check("health reports the bridge version", isinstance(health.get("version"), str), str(health))

    status, created = req("POST", "/friends", {"game": "pocket-conquest",
                                               "state": pf.blank_state("nord")})
    check("POST /friends from a browser origin is accepted", status == 201, "%s %s" % (status, str(created)[:200]))
    gid = created.get("id")
    nord_token = (created.get("tokens") or {}).get("nord")
    invite = created.get("invite")
    check("create returns a game id, the creator's token and one invite",
          bool(gid) and bool(nord_token) and bool(invite))
    check("create withholds the opponent's token", "ember" not in (created.get("tokens") or {}))

    status, bad = req("POST", "/friends/%s/join" % gid, {"invite": "not-the-invite"})
    check("a wrong invite is refused", status == 403, str(status))

    status, joined = req("POST", "/friends/%s/join" % gid, {"invite": invite})
    check("the join link's invite exchanges for the opponent's token", status == 200, str(status))
    ember_token = joined.get("token")   # the joiner's own token; issued once, here
    check("the joiner is Ember, ply 1", joined.get("side") == "ember" and joined.get("ply") == 1,
          "%s/%s" % (joined.get("side"), joined.get("ply")))
    check("the joiner receives a board", bool((joined.get("state") or {}).get("tiles")))

    status, again = req("POST", "/friends/%s/join" % gid, {"invite": invite})
    check("the invite is single-use (a forwarded second join is refused)", status == 409, str(status))

    # Turn 1: Nord moves and posts ply 2. Each mover builds from its OWN view:
    # 0392 review fix makes a friend read per-seat, and the bridge keeps the
    # stored contents of any tile the poster has not revealed.
    status, nord_view = req("GET", "/friends/%s" % gid, token=nord_token)
    check("Nord's own view reads (per-seat read)", status == 200, str(status))
    moved = pf.payload_from(nord_view["state"], 2)
    pf.move_one(moved, "nord")
    status, body = req("POST", "/friends/%s/move" % gid,
                       {"token": nord_token, "ply": 2, "state": moved})
    check("Nord's turn posts (ply 2)", status == 200, "%s %s" % (status, str(body)[:160]))

    status, polled = req("GET", "/friends/%s" % gid, token=ember_token)
    check("Ember's poll sees Nord's move", status == 200 and polled.get("ply") == 2
          and polled.get("side_to_move") == "ember",
          "%s ply=%s side=%s" % (status, polled.get("ply"), polled.get("side_to_move")))

    status, refused = req("POST", "/friends/%s/move" % gid,
                          {"token": nord_token, "ply": 3, "state": moved})
    check("an out-of-turn post is refused", status == 409, str(status))
    status, refused = req("POST", "/friends/%s/move" % gid,
                          {"token": "wrong-token", "ply": 3, "state": moved})
    check("a wrong play token is refused", status == 403, str(status))

    # Turn 2: Ember replies at ply 3.
    reply = pf.payload_from(polled["state"], 3)
    pf.move_one(reply, "ember")
    status, body = req("POST", "/friends/%s/move" % gid,
                       {"token": ember_token, "ply": 3, "state": reply})
    check("Ember's reply posts (ply 3)", status == 200, "%s %s" % (status, str(body)[:160]))
    status, polled = req("GET", "/friends/%s" % gid, token=nord_token)
    check("Nord's poll sees the reply and the turn back", status == 200 and polled.get("ply") == 3
          and polled.get("side_to_move") == "nord",
          "%s ply=%s side=%s" % (status, polled.get("ply"), polled.get("side_to_move")))

    # Trust boundary around the Juno-mode game endpoints on the same base.
    status, _ = req("GET", "/games/0000000000000000")
    check("GET /games/{unknown id} is 401, not an id oracle", status == 401, str(status))
    status, _ = req("GET", "/games/%s" % gid)
    check("a friend id is not readable through the Juno game endpoint", status in (401, 404), str(status))
    status, _ = req("POST", "/games/%s/move" % gid, {"state": moved})
    check("POST /games/{id}/move without a seat token is 401", status == 401, str(status))

    print(json.dumps({"id": gid, "ply": 3, "token": nord_token}))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--resume" else None))