#!/usr/bin/env bash
# 0371 regression suites against the NEW page, with the 0370 page (d72ddb2) as the
# comparison base. 0371 changes only the Advanced bot's movement fallback, so the
# engine/undo/validation/drama/board suites must be unchanged, and the new
# tests/proof_0371_bot_deadlock.py pins the deadlock: R1 (the ten pre-fix stall
# seeds resolve) and R2 (a refused plan never abandons a stack's turn), with the
# base page run as the negative control (both are expected to FAIL there).
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0371}"
mkdir -p "$OUT"

BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0370/pocket-conquest-page}"
if [ ! -f "$BASE_PAGE_DIR/index.html" ]; then
  echo "comparison base not found: $BASE_PAGE_DIR/index.html (set PC_BASE_PAGE_DIR)" >&2
  exit 2
fi

read -r NP_PORT BP_PORT <<EOF
$(/usr/bin/python3 -c '
import socket
socks = []
for _ in range(2):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    socks.append(s)
print(*[s.getsockname()[1] for s in socks])
for s in socks:
    s.close()
')
EOF

/usr/bin/python3 -m http.server "$NP_PORT" --bind 127.0.0.1 >/dev/null 2>&1 &
NP=$!
/usr/bin/python3 -m http.server "$BP_PORT" --bind 127.0.0.1 --directory "$BASE_PAGE_DIR" >/dev/null 2>&1 &
BP=$!
trap 'kill $NP $BP 2>/dev/null' EXIT
sleep 1

NEW_PAGE="http://127.0.0.1:$NP_PORT/index.html"
BASE_PAGE="http://127.0.0.1:$BP_PORT/index.html"
echo "new page  : $NEW_PAGE"
echo "base page : $BASE_PAGE"

/usr/bin/python3 tests/proof_0351_engine.py "$NEW_PAGE" > "$OUT/suite-engine.log" 2>&1; echo "engine rc=$?"
/usr/bin/python3 tests/proof_0354_undo.py "$NEW_PAGE" > "$OUT/suite-undo.log" 2>&1; echo "undo rc=$?"
/usr/bin/python3 tests/proof_0364_code_validation.py "$NEW_PAGE" > "$OUT/suite-validation.log" 2>&1; echo "validation rc=$?"
PC_BASE_PAGE="$BASE_PAGE" /usr/bin/python3 tests/proof_0367_drama.py "$NEW_PAGE" > "$OUT/suite-drama.log" 2>&1; echo "drama rc=$?"
PC_SHOTS_DIR="$OUT/shots" /usr/bin/python3 tests/proof_0369_board.py "$NEW_PAGE" > "$OUT/suite-board.log" 2>&1; echo "board rc=$?"
/usr/bin/python3 tests/proof_0371_bot_deadlock.py "$NEW_PAGE" --base "$BASE_PAGE" > "$OUT/suite-deadlock-0371.log" 2>&1; echo "deadlock0371 rc=$?"

grep -c "^PASS" "$OUT"/suite-*.log
grep -c "^FAIL" "$OUT"/suite-*.log
