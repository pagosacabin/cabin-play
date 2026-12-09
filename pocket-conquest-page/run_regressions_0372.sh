#!/usr/bin/env bash
# 0372 regression suites against the NEW page, with the 0371 page (0f5b46e) as the
# comparison base. 0372 is presentation-only, so the engine/undo/validation suites
# must be unchanged; the drama and board suites are run against the base page too,
# to show the one criterion that legitimately moved (the drama board cannot be
# byte-identical any more because Part D/F change the tile body on purpose).
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0372}"
mkdir -p "$OUT"

BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0371/pocket-conquest-page}"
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
/usr/bin/python3 tests/perf_0372_frames.py "$BASE_PAGE" --label base-0371 > "$OUT/perf-base.log" 2>&1; echo "perf-base rc=$?"
/usr/bin/python3 tests/perf_0372_frames.py "$NEW_PAGE" --label new-0372 > "$OUT/perf-new.log" 2>&1; echo "perf-new rc=$?"

for f in "$OUT"/suite-*.log; do
  printf '%-28s %4s PASS %4s FAIL\n' "$(basename "$f")" "$(grep -c '^PASS' "$f")" "$(grep -c '^FAIL' "$f")"
done
grep -h '^FAIL' "$OUT"/suite-*.log && echo "FAILURES ABOVE" || echo "no FAIL lines in any suite"
