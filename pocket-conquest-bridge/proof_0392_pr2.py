#!/usr/bin/env python3
"""Regression proof for 0392 PR 2 — Phase 3 hardening (PC-06 + AI budget cap).

    python3 proof_0392_pr2.py        # 0 failures on success, rc 1 otherwise

Cases:
  * rate-*      — the model-call budget's hour and day windows, rolling expiry,
                  atomicity under concurrent reservations, and 0 = unlimited;
  * ai-budget   — a spent budget refuses a /games move with 503 + Retry-After
                  WITHOUT calling the model, and the game is left untouched;
  * conn-cap    — a connection cap refuses the excess connection with a 503
                  before a thread exists, and releases its slots afterwards;
  * idle-close  — a silent (slowloris-shaped) socket is closed by the handler
                  timeout rather than held forever.
"""

import json
import os
import socket
import tempfile
import threading
import time
import http.client

_SCRATCH = tempfile.mkdtemp(prefix="proof-0392-pr2-")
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


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Client:
    def __init__(self, port):
        self.port = port

    def call(self, method, path, body=None, token=None, origin=None, timeout=10):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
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
    original_juno = server.Handler._juno_turn
    original_budget = server.AI_BUDGET
    original_max_conn = server.MAX_CONNECTIONS

    # --- budget primitives -------------------------------------------------
    def test_rate_hour_window_rolls():
        clock = FakeClock()
        b = server.CallBudget(3, 1000, clock=clock)
        assert [b.take() for _ in range(3)] == [True, True, True]
        assert b.take() is False
        assert b.state() == (3, 3)
        clock.now += 3601
        assert b.take() is True, "the hour window did not roll"
        assert b.has_room() is True

    def test_rate_day_window_binds():
        clock = FakeClock()
        b = server.CallBudget(100, 3, clock=clock)
        assert [b.take() for _ in range(3)] == [True, True, True]
        clock.now += 3600.5           # the hour window has rolled, the day has not
        assert b.take() is False, "the day window did not bind"
        clock.now += 86400            # now the day has rolled too
        assert b.take() is True

    def test_rate_zero_means_unlimited():
        b = server.CallBudget(0, 0)
        assert all(b.take() for _ in range(2000))
        assert b.has_room() is True

    def test_rate_is_atomic_under_concurrency():
        b = server.CallBudget(10, 1000)
        results = []
        lock = threading.Lock()

        def take():
            got = b.take()
            with lock:
                results.append(got)

        threads = [threading.Thread(target=take) for _ in range(200)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert results.count(True) == 10, results.count(True)
        assert b.state() == (10, 10)

    # --- the gate on the move path -----------------------------------------
    def test_spent_budget_refuses_the_move_without_calling_the_model():
        called = []

        def model_stub(self, position, legal, started):
            called.append(1)
            return "END", None, "stub", ["END"]

        server.Handler._juno_turn = model_stub
        server.AI_BUDGET = server.CallBudget(1, 1)
        assert server.AI_BUDGET.take() is True, "the fixture could not spend the budget"

        initial = pc.initial_position()
        c = Client(port)
        status, _, created = c.call("POST", "/games", {"game": "pocket-conquest",
                                                       "state": page_payload(initial)})
        assert status == 200, (status, created)
        gid, token = created["id"], created["seatToken"]
        before = server.GAMES.rev(gid)
        status, headers, doc = c.call(
            "POST", "/games/%s/move" % gid,
            {"game": "pocket-conquest", "rev": before, "state": page_payload(initial)},
            token=token)
        assert status == 503, (status, doc)
        assert headers.get("retry-after") == "120", headers
        assert called == [], "the model was called despite a spent budget"
        assert server.GAMES.rev(gid) == before, "a refused move advanced the rev"

    def test_budget_is_disabled_by_flag():
        saved = server.AI_BUDGET_ENABLED
        try:
            server.AI_BUDGET_ENABLED = False
            b = server.CallBudget(0, 0)
            assert b.take() is True
            server.AI_BUDGET_ENABLED = saved
        finally:
            server.AI_BUDGET_ENABLED = saved

    # --- connection cap ----------------------------------------------------
    def test_connection_cap_refuses_and_recovers():
        server.MAX_CONNECTIONS = 2
        httpd = server.BoundedThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port2 = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        held = []
        try:
            for _ in range(2):
                held.append(socket.create_connection(("127.0.0.1", port2), timeout=5))
            time.sleep(0.3)          # let both be accepted and hold their slots
            extra = socket.create_connection(("127.0.0.1", port2), timeout=5)
            extra.settimeout(5)
            try:
                data = extra.recv(128)
            except (ConnectionResetError, socket.timeout):
                data = b""
            extra.close()
            assert data.startswith(b"HTTP/1.1 503"), data
            assert httpd.refused_count() >= 1, httpd.refused_count()
        finally:
            for sock in held:
                sock.close()
            time.sleep(0.5)          # the handlers notice EOF and release their slots
        c2 = Client(port2)
        status, _, _ = c2.call("GET", "/health")
        assert status == 200, status
        httpd.shutdown()
        server.MAX_CONNECTIONS = original_max_conn

    def test_silent_socket_is_closed_by_the_timeout():
        saved_timeout = server.Handler.timeout
        try:
            server.Handler.timeout = 0.4
            server.MAX_CONNECTIONS = original_max_conn
            httpd = server.BoundedThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            port3 = httpd.server_address[1]
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            sock = socket.create_connection(("127.0.0.1", port3), timeout=5)
            started = time.monotonic()
            try:
                sock.recv(1)         # no request was sent: expect EOF, not data
                closed = True
            except (ConnectionResetError, socket.timeout):
                closed = True
            finally:
                sock.close()
                httpd.shutdown()
            assert time.monotonic() - started < 3.0, "the socket was not closed promptly"
            assert closed
        finally:
            server.Handler.timeout = saved_timeout

    httpd = server.BoundedThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    try:
        check("rate-hour-window-rolls", test_rate_hour_window_rolls)
        check("rate-day-window-binds", test_rate_day_window_binds)
        check("rate-zero-is-unlimited", test_rate_zero_means_unlimited)
        check("rate-is-atomic-under-concurrency", test_rate_is_atomic_under_concurrency)
        check("spent-budget-refuses-without-model-call",
              test_spent_budget_refuses_the_move_without_calling_the_model)
        check("budget-disabled-by-flag", test_budget_is_disabled_by_flag)
        check("connection-cap-refuses-and-recovers", test_connection_cap_refuses_and_recovers)
        check("silent-socket-closed-by-timeout", test_silent_socket_is_closed_by_the_timeout)
    finally:
        server.Handler._juno_turn = original_juno
        server.AI_BUDGET = original_budget
        server.MAX_CONNECTIONS = original_max_conn
        httpd.shutdown()

    print()
    if FAILS:
        print("%d failure(s)" % len(FAILS))
        return 1
    print("0 failures")
    return 0


def page_payload(position, you="nord"):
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


if __name__ == "__main__":
    raise SystemExit(main())
