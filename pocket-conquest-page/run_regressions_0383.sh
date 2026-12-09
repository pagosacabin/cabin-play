#!/usr/bin/env bash
# 0383 regression suites against the compact/dark orders sheet, with the 0382 tip
# (edf59a9) as the comparison base. 0383 is a sheet restyle plus an additive
# auto-pan, so the engine, undo, validation and board suites must be unchanged;
# the sheet, shell, icons, picks and layout suites run against the new geometry.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0383}"
mkdir -p "$OUT"

BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0382/pocket-conquest-page}"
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
/usr/bin/python3 tests/proof_0369_board.py "$NEW_PAGE" > "$OUT/suite-board.log" 2>&1; echo "board rc=$?"
/usr/bin/python3 tests/proof_0380_sheet.py "$NEW_PAGE" > "$OUT/suite-sheet0380.log" 2>&1; echo "sheet0380 rc=$?"
/usr/bin/python3 tests/proof_0379_icons.py "$NEW_PAGE" > "$OUT/suite-icons0379.log" 2>&1; echo "icons0379 rc=$?"
/usr/bin/python3 tests/proof_0378_merge.py "$NEW_PAGE" > "$OUT/suite-merge0378.log" 2>&1; echo "merge0378 rc=$?"
/usr/bin/python3 tests/proof_0375_shell.py "$NEW_PAGE" --base "$BASE_PAGE" > "$OUT/suite-shell0375.log" 2>&1; echo "shell0375 rc=$?"
/usr/bin/python3 tests/proof_0373_picks.py "$NEW_PAGE" --base "$BASE_PAGE" > "$OUT/suite-picks0373.log" 2>&1; echo "picks0373 rc=$?"
/usr/bin/python3 tests/proof_0381_shell.py "$NEW_PAGE" > "$OUT/suite-shell0381.log" 2>&1; echo "shell0381 rc=$?"
/usr/bin/python3 tests/proof_0382_fullviewport.py "$NEW_PAGE" --shots "$OUT/shots" > "$OUT/suite-0382.log" 2>&1; echo "fullviewport rc=$?"
/usr/bin/python3 tests/proof_0383_compact.py "$NEW_PAGE" --shots "$OUT/shots" > "$OUT/suite-0383.log" 2>&1; echo "compact rc=$?"

for f in "$OUT"/suite-*.log; do
  printf '%-28s %4s PASS %4s FAIL\n' "$(basename "$f")" "$(grep -c '^PASS' "$f")" "$(grep -c '^FAIL' "$f")"
done
if grep -qh '^FAIL' "$OUT"/suite-*.log; then
  grep -h '^FAIL' "$OUT"/suite-*.log | head -20; echo "FAILURES ABOVE"
else
  echo "no FAIL lines in any suite"
fi
