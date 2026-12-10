#!/usr/bin/env bash
# 0375 regression suites against the NEW full-screen shell page, with the 0374 tip
# (81a6b24) as the comparison base. 0375 is layout-only, so the engine/undo/validation
# suites must be unchanged; the drama, board, picks, badge and piece suites run against
# both pages because the shell moves every panel.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0375}"
mkdir -p "$OUT"

BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0374/pocket-conquest-page}"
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
PC_SHOTS_DIR="$OUT/shots" /usr/bin/python3 tests/proof_0372_page.py "$NEW_PAGE" > "$OUT/suite-0372.log" 2>&1; echo "page0372 rc=$?"
/usr/bin/python3 tests/proof_0373_picks.py "$NEW_PAGE" --base "$BASE_PAGE" --shots "$OUT/shots" > "$OUT/suite-0373.log" 2>&1; echo "picks0373 rc=$?"
PC_SHOTS_DIR="$OUT/shots" /usr/bin/python3 tests/proof_0374_badges.py "$NEW_PAGE" > "$OUT/suite-0374.log" 2>&1; echo "badges0374 rc=$?"
PC_SHOTS_DIR="$OUT/shots" /usr/bin/python3 tests/proof_0374_pieces.py "$NEW_PAGE" > "$OUT/suite-0374-pieces.log" 2>&1; echo "pieces0374 rc=$?"
/usr/bin/python3 tests/proof_0375_shell.py "$NEW_PAGE" --base="$BASE_PAGE" --shots="$OUT/shots-shell" > "$OUT/suite-shell.log" 2>&1; echo "shell rc=$?"
/usr/bin/python3 tests/perf_0372_frames.py "$BASE_PAGE" --label base-0374 > "$OUT/perf-base.log" 2>&1; echo "perf-base rc=$?"
/usr/bin/python3 tests/perf_0372_frames.py "$NEW_PAGE" --label new-0375 > "$OUT/perf-new.log" 2>&1; echo "perf-new rc=$?"

for f in "$OUT"/suite-*.log; do
  printf '%-28s %4s PASS %4s FAIL\n' "$(basename "$f")" "$(grep -c '^PASS' "$f")" "$(grep -c '^FAIL' "$f")"
done
grep -h '^FAIL' "$OUT"/suite-*.log && echo "FAILURES ABOVE" || echo "no FAIL lines in any suite"
