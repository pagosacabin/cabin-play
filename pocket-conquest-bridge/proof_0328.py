#!/usr/bin/env python3
"""0328 proof -- the bridge game store survives a restart.

Part A, the store itself (no network):
  A1 create() persists; a new store loads the game back with its capital map
  A2 put() persists the moved position and the move count
  A3 the state file is mode 600
  A4 a corrupt state file is preserved aside (not overwritten) and the store
     starts empty
  A5 two stores with different paths never see each other's games (live vs preview)
  A6 atomic writes: kill -9 a writer mid-loop N times; the file always parses as
     a complete table (no torn file)

Part B, the real service (a systemd user unit, not a shell loop):
  B1 unit starts, /health ok
  B2 create a randomised-board (v1.1) game, play one move -- 200
  B3 `systemctl --user restart` the unit; GET /games/{id} still returns the game
     (the 0324 failure was a lost capital map, i.e. a 400 on the next move)
  B4 the next move succeeds and continues from the stored state
  B5 the state file lives in the unit's StateDirectory with mode 600

Usage: /usr/bin/python3 proof_0328.py [workdir] [port]
Exit 0 only when every check passes.
"""
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BRIDGE = os.path.dirname(os.path.abspath(__file__))
WORKDIR = sys.argv[1] if len(sys.argv) > 1 else BRIDGE
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8779
UNIT = "pc0328-test"
UNIT_PATH = os.path.expanduser("~/.config/systemd/user/%s.service" % UNIT)
STATE_DIR = os.path.expanduser("~/.local/state/%s" % UNIT)
BASE = "http://127.0.0.1:%d" % PORT

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


sys.path.insert(0, WORKDIR)
import game_state as gs  # noqa: E402
import pocket_conquest as pc  # noqa: E402


def as_request(page_state):
    """The page POSTs its tiles under `board`; the engine replies with `tiles`."""
    doc = dict(page_state)
    if "tiles" in doc:
        doc["board"] = doc.pop("tiles")
    ply = doc.get("ply")
    if isinstance(ply, int):
        doc["turn"] = (ply + 1) // 2   # the page sends turn = ceil(ply/2)
    doc.setdefault("you", "nord")
    return doc

# ------------------------------------------------------------------ Part A
print("== A. the store")

tmp = tempfile.mkdtemp(prefix="pc0328-store-")
try:
    path = os.path.join(tmp, "one", "games.json")
    position = pc.initial_position("v1.1")
    capitals = gs.capital_mapping_from_page(as_request(gs.page_state_from_engine(position)))
    store = gs.GameStore(state_path=path)
    gid = store.create(position, capitals)
    check("A1a create() writes the state file", os.path.exists(path), path)
    check("A1b the state file is mode 600",
          stat.S_IMODE(os.stat(path).st_mode) == 0o600,
          oct(stat.S_IMODE(os.stat(path).st_mode)))
    again = gs.GameStore(state_path=path)
    check("A1c a new store loads the game back", again.get(gid) is not None)
    check("A1d the per-game capital map survives the restart",
          again.get_capitals(gid) == capitals, str(again.get_capitals(gid)))

    moved = pc.apply_move(pc.apply_move(position, "END"), "END")
    check("A2a put() succeeds", again.put(gid, moved) is True)
    third = gs.GameStore(state_path=path)
    reloaded = third.games[gid]
    check("A2b the moved position persists (turn/ply kept)",
          reloaded["position"].get("turn") == moved.get("turn")
          and reloaded["position"].get("side") == moved.get("side"),
          "turn=%s side=%s" % (reloaded["position"].get("turn"), reloaded["position"].get("side")))
    check("A2c the move count persists", reloaded["moves"] == 1, str(reloaded["moves"]))

    bad_path = os.path.join(tmp, "two", "games.json")
    os.makedirs(os.path.dirname(bad_path))
    with open(bad_path, "w") as fh:
        fh.write("{not json at all")
    corrupt = gs.GameStore(state_path=bad_path)
    asides = [n for n in os.listdir(os.path.dirname(bad_path)) if ".corrupt-" in n]
    check("A4a a corrupt state file starts the store empty", corrupt.count() == 0)
    check("A4b the corrupt file is preserved aside", len(asides) == 1, str(asides))
    if asides:
        kept = open(os.path.join(os.path.dirname(bad_path), asides[0])).read()
        check("A4c the preserved file still holds the bad bytes", kept == "{not json at all", kept[:40])
    newid = corrupt.create(position, capitals)
    check("A4d new games work after a corrupt start", corrupt.get(newid) is not None)

    live_path = os.path.join(tmp, "live", "games.json")
    prev_path = os.path.join(tmp, "preview", "games.json")
    live = gs.GameStore(state_path=live_path)
    preview = gs.GameStore(state_path=prev_path)
    live_id = live.create(position, capitals)
    prev_id = preview.create(position, capitals)
    check("A5a live and preview write different files", live_path != prev_path)
    check("A5b the preview never sees the live game",
          preview.get(live_id) is None and preview.get_capitals(live_id) is None)
    check("A5c the live store never sees the preview game", live.get(prev_id) is None)

    # A7: a write that cannot land must fail closed -- no in-memory success.
    blocked = os.path.join(tmp, "blocked")
    os.makedirs(blocked)
    blocked_path = os.path.join(blocked, "games.json")
    os.chmod(blocked, 0o500)    # read+execute only: every write inside fails
    failing = gs.GameStore(state_path=blocked_path)
    raised = False
    try:
        failing.create(position, capitals)
    except gs.StoreWriteError:
        raised = True
    check("A7a a create that cannot be persisted raises", raised)
    check("A7b and leaves no game in memory", failing.count() == 0, str(failing.count()))
    ok_dir = os.path.join(tmp, "failput")
    os.makedirs(ok_dir)
    ok_path = os.path.join(ok_dir, "games.json")
    ok_store = gs.GameStore(state_path=ok_path)
    gid_ok = ok_store.create(position, capitals)
    os.chmod(ok_dir, 0o500)     # make the next write fail
    raised = False
    try:
        ok_store.put(gid_ok, moved)
    except gs.StoreWriteError:
        raised = True
    check("A7c a put that cannot be persisted raises", raised)
    check("A7d and leaves the previous position in place",
          ok_store.get(gid_ok) is position or ok_store.games[gid_ok]["moves"] == 0,
          "moves=%s" % ok_store.games[gid_ok]["moves"])
    os.chmod(ok_dir, 0o700)
    os.chmod(blocked, 0o700)

    # A6: a writer killed mid-loop must never leave a torn file behind.
    killer_path = os.path.join(tmp, "killed", "games.json")
    writer = os.path.join(tmp, "writer.py")
    with open(writer, "w") as fh:
        fh.write(
            "import sys, json\n"
            "sys.path.insert(0, %r)\n"
            "import game_state as gs, pocket_conquest as pc\n"
            "s = gs.GameStore(state_path=%r)\n"
            "pos = pc.initial_position('v1.1')\n"
            "page = gs.page_state_from_engine(pos)\n"
            "page['board'] = page.pop('tiles')\n"
            "caps = gs.capital_mapping_from_page(page)\n"
            "while True:\n"
            "    s.create(pos, caps)\n" % (WORKDIR, killer_path))
    torn = 0
    parsed = 0
    for _ in range(12):
        proc = subprocess.Popen(["/usr/bin/python3", writer])
        time.sleep(0.25 + (_ % 5) * 0.11)
        proc.send_signal(signal.SIGKILL)
        proc.wait()
        if os.path.exists(killer_path):
            try:
                doc = json.load(open(killer_path))
                assert isinstance(doc.get("games"), dict)
                parsed += 1
            except Exception:
                torn += 1
    check("A6a the state file always parsed after %d kill -9 runs" % (parsed + torn),
          torn == 0 and parsed >= 8, "torn=%d parsed=%d" % (torn, parsed))
    killed_dir = os.path.dirname(killer_path)
    leftovers_before = [n for n in os.listdir(killed_dir) if ".tmp-" in n] if os.path.isdir(killed_dir) else []
    swept = gs.GameStore(state_path=killer_path)
    leftovers_after = [n for n in os.listdir(killed_dir) if ".tmp-" in n] if os.path.isdir(killed_dir) else []
    check("A6b a killed writer's temp files are swept on the next start",
          len(leftovers_before) > 0 and leftovers_after == [],
          "before=%d after=%d" % (len(leftovers_before), len(leftovers_after)))
    survivor = gs.GameStore(state_path=killer_path)
    check("A6c the surviving file loads a live table", survivor.count() >= 1, str(survivor.count()))
finally:
    shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ Part B
def http(method, path, body=None, timeout=90, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Origin", "http://127.0.0.1")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}


def sc(*args):
    return subprocess.run(["systemctl", "--user"] + list(args), capture_output=True, text=True)


def wait_health(limit=40):
    for _ in range(limit):
        try:
            code, body = http("GET", "/health", timeout=3)
            if code == 200 and body.get("ok"):
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


print("== B. the real service under systemd")
os.makedirs(os.path.dirname(UNIT_PATH), exist_ok=True)
unit = """[Unit]
Description=0328 proof instance of the Pocket Conquest bridge
After=network-online.target

[Service]
Type=simple
WorkingDirectory={workdir}
Environment=PC_BRIDGE_PORT={port}
Environment=PC_BRIDGE_MOUNT_PREFIXES=/pocket-conquest
ExecStart={workdir}/run.sh
Restart=on-failure
RestartSec=2
StandardError=journal
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=read-only
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
StateDirectory={state}
[Install]
WantedBy=default.target
""".format(workdir=WORKDIR, port=PORT, state=UNIT)

state_file = os.path.join(STATE_DIR, "games.json")
shutil.rmtree(STATE_DIR, ignore_errors=True)
with open(UNIT_PATH, "w") as fh:
    fh.write(unit)
try:
    sc("daemon-reload")
    sc("stop", UNIT + ".service")
    out = sc("start", UNIT + ".service")
    check("B0 the test unit starts", out.returncode == 0, out.stderr.strip()[:120])
    check("B1 /health ok", wait_health(), "/health")

    pos = pc.initial_position("v1.1")
    page = as_request(gs.page_state_from_engine(pos))
    code, body = http("POST", "/pocket-conquest/games", {"state": page})
    gid = body.get("id") if code == 200 else None
    check("B2a a randomised-board game is created", code == 200 and bool(gid),
          "%s %s" % (code, str(body)[:120]))
    # 0392 PC-01/PC-07: the id alone is no longer a credential. The creator is
    # handed Nord's seat token once, and every read/move must carry it plus the
    # CAS revision it is moving from.
    seat = body.get("seatToken") if code == 200 else None
    headers = {"X-Seat-Token": seat} if seat else {}
    rev = body.get("rev", 0) if code == 200 else 0
    check("B2a2 the creator receives a seat token and a rev", bool(seat) and isinstance(rev, int),
          str(sorted(body))[:160])

    code2, body2 = (0, {})
    for attempt in range(3):
        code2, body2 = http("POST", "/pocket-conquest/games/%s/move" % gid,
                            {"state": page, "rev": rev}, timeout=120, headers=headers)
        if code2 == 200:
            break
        time.sleep(2)
    check("B2b the first move succeeds", code2 == 200, "%s %s" % (code2, str(body2)[:160]))
    rev = body2.get("rev", rev)
    state_after = body2.get("state")
    state_after_req = as_request(state_after) if isinstance(state_after, dict) else None

    st1 = sc("show", UNIT + ".service", "-p", "MainPID", "--value")
    pid1 = st1.stdout.strip()
    out = sc("restart", UNIT + ".service")
    check("B3a the unit restarts", out.returncode == 0, out.stderr.strip()[:120])
    check("B3b /health ok after the restart", wait_health())
    pid2 = sc("show", UNIT + ".service", "-p", "MainPID", "--value").stdout.strip()
    check("B3c the restarted service is a new process", pid1 and pid2 and pid1 != pid2,
          "%s -> %s" % (pid1, pid2))

    code3, body3 = http("GET", "/pocket-conquest/games/%s" % gid, headers=headers)
    same = (code3 == 200 and body3.get("state") == state_after)
    check("B3d the game is still there after the restart (GET 200, same state)",
          same, "GET %s" % code3)

    code4, body4 = (0, {})
    for attempt in range(3):
        code4, body4 = http("POST", "/pocket-conquest/games/%s/move" % gid,
                            {"state": state_after_req, "rev": rev}, timeout=120, headers=headers)
        if code4 == 200:
            break
        time.sleep(2)
    check("B4 the next move after the restart succeeds (no 400)", code4 == 200,
          "%s %s" % (code4, str(body4)[:160]))
    check("B4b the game advanced rather than restarting from scratch",
          isinstance(body4.get("state"), dict) and body4["state"].get("ply", 0) > 1,
          str((body4.get("state") or {}).get("ply")))

    check("B5a the state file exists in the unit's StateDirectory", os.path.exists(state_file), state_file)
    if os.path.exists(state_file):
        check("B5b the state file is mode 600",
              stat.S_IMODE(os.stat(state_file).st_mode) == 0o600,
              oct(stat.S_IMODE(os.stat(state_file).st_mode)))
        doc = json.load(open(state_file))
        check("B5c the file holds the live game and its capital map",
              gid in doc.get("games", {}) and bool(doc["games"][gid].get("capitals")))
    else:
        fails.extend(["B5b", "B5c"])
finally:
    sc("stop", UNIT + ".service")
    sc("disable", UNIT + ".service")
    try:
        os.unlink(UNIT_PATH)
    except OSError:
        pass
    sc("daemon-reload")
    journal = subprocess.run(["journalctl", "--user", "-u", UNIT + ".service", "--no-pager", "-n", "40"],
                             capture_output=True, text=True).stdout
    print("--- journal tail ---")
    print(journal[-1500:])

print()
print("RESULT:", "ALL PASS" if not fails else "FAILURES: " + ", ".join(fails))
sys.exit(0 if not fails else 1)
