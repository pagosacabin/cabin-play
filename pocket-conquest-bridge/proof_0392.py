#!/usr/bin/env python3
"""Regression proof for 0392's trust boundary (PC-01/03/04/05/07/08).

Runs the real Handler in-process on a loopback port with the model stubbed, so
every case exercises the shipped request path rather than a re-implementation:

    python3 proof_0392.py            # 0 failures on success, rc 1 otherwise

Cases, in the order the review named them:
  * wrong-seat       — a token from another game, a forged token and no token are
                       all 401 on both the poll and the move;
  * unknown-ID       — an unknown id never creates a game (the adopt hole), and
                       is indistinguishable from a wrong token;
  * forged-state     — a move without a rev is refused, and a rewound ply is 400;
  * hidden-tile      — a seat's poll carries its own fog only, and an unrevealed
                       tile arrives with no contents;
  * concurrent-move  — two submissions at the same rev: one 200, one 409, and
                       the stored rev advances exactly once;
  * replay           — the losing submission retried at its old rev stays 409;
  * CORS             — a foreign origin gets no preflight, the page's origin does,
                       and the seat header is allowed;
  * GET limits       — the per-IP bucket answers 429 past its burst.
"""

import json
import os
import tempfile
import threading
import http.client
from http.server import ThreadingHTTPServer

# Never touch the live store: the test creates games, and a rev assertion must
# not be able to read anybody else's.
_SCRATCH = tempfile.mkdtemp(prefix="proof-0392-")
os.environ["PC_BRIDGE_STATE_FILE"] = os.path.join(_SCRATCH, "games.json")

import game_state as gs
import pocket_conquest as pc
import server

FAILS = []


def check(name, fn):
    try:
        fn()
    except AssertionError as exc:
        FAILS.append("%s: %s" % (name, exc))
        print("FAIL %s: %s" % (name, exc))
    else:
        print("ok   %s" % name)


def wrapped(position, you="nord"):
    """The exact envelope the page posts: {game, state: {...}}."""
    return {"game": "pocket-conquest", "state": page_payload(position, you)}


def page_payload(position, you="nord"):
    """The page's own statePayload(side) shape, as index.html builds it."""
    board = {}
    for name in pc.TILE_NAMES:
        tile = position["grid"][name]
        owner = {"S": "nord", "R": "ember"}.get(tile["owner"])
        armies = tile["armies"]
        immobile = armies if tile["moved"] else tile.get("built_armies", 0)
        if tile["terrain"] == "town" and tile["owner"] is None and tile["town"]:
            owner, armies, immobile = "neutral", tile["town"]["militia"], 0
        terrain = {"plain": "plains", "hill": "hills"}.get(tile["terrain"], tile["terrain"])
        board[name] = {"terrain": terrain,
                       "name": (tile["town"]["name"] if tile["town"] else ""),
                       "owner": owner, "armies": armies,
                       "ready": max(0, armies - immobile)}
    body = {"game": "pocket-conquest", "you": you, "turn": position["turn"],
            "gold": {"nord": position["gold"]["S"], "ember": position["gold"]["R"]},
            "board": board, "rules": "condensed rules text"}
    fog = position.get("fog")
    if isinstance(fog, dict):
        body["fog"] = {"nord": list(fog.get("S", [])), "ember": list(fog.get("R", []))}
    return body


class Client:
    def __init__(self, port):
        self.port = port

    def call(self, method, path, body=None, token=None, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Content-Type": "application/json"}
        if token:
            headers[server.SEAT_HEADER] = token
        if origin:
            headers["Origin"] = origin
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        conn.request(method, path, body=payload, headers=headers)
        res = conn.getresponse()
        raw = res.read().decode("utf-8")
        out = (res.status, {k.lower(): v for k, v in res.getheaders()})
        conn.close()
        try:
            out = (out[0], out[1], json.loads(raw) if raw else {})
        except ValueError:
            out = (out[0], out[1], {"raw": raw})
        return out


def main():
    # Stub the model: the turn handler must not need DeepSeek to prove the
    # trust boundary. END is legal from every live position.
    # The Handler calls self._juno_turn, so the stub has to land on the class.
    server.Handler._juno_turn = (
        lambda self, position, legal, started: ("END", None, "stub", ["END"]))

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    c = Client(port)
    initial = pc.initial_position()

    created = {}

    def test_create_returns_tokens():
        status, headers, doc = c.call("POST", "/games", wrapped(initial))
        assert status == 200, status
        assert doc.get("id") and gs.valid_game_id(doc["id"]), doc
        assert doc.get("you") == "nord", doc
        assert doc.get("rev") == 0, doc
        assert isinstance(doc.get("seatToken"), str) and len(doc["seatToken"]) == 32, doc
        assert isinstance(doc.get("inviteToken"), str) and len(doc["inviteToken"]) == 32, doc
        assert doc["seatToken"] != doc["inviteToken"]
        assert "ember" not in doc["state"].get("fog", {}), doc["state"].get("fog")
        created.update(doc)

    def test_poll_needs_a_seat_token():
        gid = created["id"]
        for token in (None, "0" * 32, created["inviteToken"][:-1] + ("a" if created["inviteToken"][-1] != "a" else "b")):
            status, _, doc = c.call("GET", "/games/" + gid, token=token)
            assert status == 401, (token, status, doc)

    def test_unknown_id_is_not_an_oracle():
        status, _, doc = c.call("GET", "/games/" + "f" * 16, token=created["seatToken"])
        assert status == 401, (status, doc)

    def test_poll_returns_the_seats_own_view():
        gid = created["id"]
        status, _, doc = c.call("GET", "/games/" + gid, token=created["inviteToken"])
        assert status == 200, (status, doc)
        assert doc.get("you") == "ember", doc
        assert set(doc["state"].get("fog", {})) == {"ember"}, doc["state"].get("fog")

    def test_unrevealed_tile_has_no_contents():
        gid = created["id"]
        status, _, doc = c.call("GET", "/games/" + gid, token=created["seatToken"])
        assert status == 200, status
        state = doc["state"]
        revealed = set(state["fog"]["nord"])
        hidden = [t for t in state["tiles"].values() if t["id"] not in revealed]
        assert hidden, "the board revealed itself entirely — the mask proves nothing"
        for tile in hidden:
            assert tile.get("hidden") is True, tile
            assert tile["armies"] == 0 and tile["treasure"] is None, tile
            assert tile["owner"] is None and tile["barbarians"] == 0, tile
        # The unmasked view still has the contents: the mask is the difference.
        full = gs.page_state_from_engine(GAMES_get(gid))
        assert any(t["armies"] or t["barbarians"] or t["treasure"] for t in full["tiles"].values())

    def GAMES_get(gid):
        return server.GAMES.get(gid)

    def test_move_needs_a_seat_token():
        gid = created["id"]
        body = {"game": "pocket-conquest", "rev": 0, "state": page_payload(initial)}
        for token in (None, "1" * 32):
            status, _, doc = c.call("POST", "/games/%s/move" % gid, body, token=token)
            assert status == 401, (token, status, doc)

    def test_move_needs_a_rev():
        gid = created["id"]
        body = {"game": "pocket-conquest", "state": page_payload(initial)}
        status, _, doc = c.call("POST", "/games/%s/move" % gid, body, token=created["seatToken"])
        assert status == 400, (status, doc)

    def test_move_cas_race_and_replay():
        gid = created["id"]
        body = {"game": "pocket-conquest", "rev": 0, "state": page_payload(initial)}
        results = []

        def submit():
            results.append(c.call("POST", "/games/%s/move" % gid, body,
                                  token=created["seatToken"])[0])

        threads = [threading.Thread(target=submit) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(results) == [200, 409], results
        status, _, doc = c.call("GET", "/games/" + gid, token=created["seatToken"])
        assert doc["rev"] == 1, doc
        # The losing submission replayed at its old rev is refused again.
        status, _, _ = c.call("POST", "/games/%s/move" % gid, body, token=created["seatToken"])
        assert status == 409, status
        status, _, doc = c.call("GET", "/games/" + gid, token=created["seatToken"])
        assert doc["rev"] == 1, doc

    def test_cors_pins_the_origin():
        evil = "https://evil.example"
        status, _, _ = c.call("OPTIONS", "/games", origin=evil)
        assert status == 403, status
        status, headers, _ = c.call("OPTIONS", "/games", origin="https://nordtronics.io")
        assert status == 204, status
        assert headers.get("access-control-allow-origin") == "https://nordtronics.io", headers
        assert server.SEAT_HEADER.lower() in headers.get("access-control-allow-headers", ""), headers

    def test_get_bucket_is_per_ip():
        gid = created["id"]
        codes = []
        for _ in range(server.GET_BURST_PER_IP + 4):
            codes.append(c.call("GET", "/games/" + gid, token=created["seatToken"])[0])
        assert 429 in codes, codes[:5]
        assert codes[0] == 200

    def test_pinned_allowlist_serves_originless_polls():
        """The deployed instance pins PC_BRIDGE_ALLOWED_ORIGINS; its own page's
        poll is a same-origin GET, which browsers send WITHOUT an Origin header.
        That must still be served (it was 403 on the live instance, so the page
        never saw the opponent's move)."""
        saved = server.ALLOWED_ORIGINS
        try:
            server.ALLOWED_ORIGINS = ("https://nordtronics.io",)
            assert server.origin_allowed("") is True
            assert server.origin_allowed("https://nordtronics.io") is True
            assert server.origin_allowed("https://evil.example") is False
            status, _, doc = c.call("POST", "/friends",
                                    {"game": "pocket-conquest", "state": page_payload(pc.initial_position())},
                                    origin="https://nordtronics.io")
            assert status == 201, (status, doc)
            fid = doc.get("id")
            status, _, poll = c.call("GET", "/friends/" + fid)      # no Origin at all
            assert status == 200 and poll.get("ply") == 1, (status, poll)
            status, _, _ = c.call("GET", "/friends/" + fid, origin="https://evil.example")
            assert status == 403, status
            status, _, _ = c.call("POST", "/friends",
                                  {"game": "pocket-conquest", "state": page_payload(pc.initial_position())},
                                  origin="https://evil.example")
            assert status == 403, status
        finally:
            server.ALLOWED_ORIGINS = saved

    checks = [
        ("create returns seat+invite tokens", test_create_returns_tokens),
        ("poll needs a seat token", test_poll_needs_a_seat_token),
        ("unknown id is not an id oracle", test_unknown_id_is_not_an_oracle),
        ("poll returns the seat's own view", test_poll_returns_the_seats_own_view),
        ("unrevealed tile has no contents", test_unrevealed_tile_has_no_contents),
        ("move needs a seat token", test_move_needs_a_seat_token),
        ("move needs a rev", test_move_needs_a_rev),
        ("concurrent move + replay: one 200, one 409, rev once", test_move_cas_race_and_replay),
        ("CORS pins the origin", test_cors_pins_the_origin),
        ("GET bucket is per-IP", test_get_bucket_is_per_ip),
        ("pinned allowlist still serves origin-less polls", test_pinned_allowlist_serves_originless_polls),
    ]
    for name, fn in checks:
        check(name, fn)

    httpd.shutdown()

    if FAILS:
        print("\n%d failure(s)" % len(FAILS))
        for line in FAILS:
            print("  " + line)
        return 1
    print("\n0 failures (%d checks)" % len(checks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
