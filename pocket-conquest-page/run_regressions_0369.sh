#!/usr/bin/env bash
# Regenerate the regression suites for 0369 against the NEW page, with the 0364
# page as the comparison base (the drama suite's case 4g diffs the drama-off board
# markup against it, so "drama off renders exactly as before" stays falsifiable).
#
# 0369 adds tests/proof_0369_board.py: board zoom, the diamond label rule, the
# floater fog-gate and the 8x8 board (including its sim table and screenshots).
#
# Paths are relative to this script's own page directory; ports are claimed at
# runtime; the comparison base worktree is a single overridable variable.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0369}"
mkdir -p "$OUT"

BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0364/pocket-conquest-page}"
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
/usr/bin/python3 tests/proof_0354_undo.py "$NEW_PAGE" > "$OUT/suite-0354-undo.log" 2>&1; echo "undo rc=$?"
/usr/bin/python3 tests/proof_0364_code_validation.py "$NEW_PAGE" > "$OUT/suite-0364-validation.log" 2>&1; echo "0364 rc=$?"
PC_BASE_PAGE="$BASE_PAGE" /usr/bin/python3 tests/proof_0367_drama.py "$NEW_PAGE" > "$OUT/suite-drama-0368.log" 2>&1; echo "drama rc=$?"
PC_SHOTS_DIR="$OUT/shots" /usr/bin/python3 tests/proof_0369_board.py "$NEW_PAGE" > "$OUT/suite-board-0369.log" 2>&1; echo "board rc=$?"

grep -c "^PASS" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0364-validation.log "$OUT"/suite-drama-0368.log "$OUT"/suite-board-0369.log
# 0368 Part B: the movement-dot emitter must stay gone from the page's source.
echo "movement-dot emitters in index.html: $(grep -c 'fx(\"slide\"' index.html) (expected 0)"

grep -c "^FAIL" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0364-validation.log "$OUT"/suite-drama-0368.log "$OUT"/suite-board-0369.log
