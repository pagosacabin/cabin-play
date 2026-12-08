#!/usr/bin/env bash
# Regenerate the regression suites for 0361 against the NEW page, with the 0354
# page as the comparison base where a script takes one.
#
# 0364: paths are relative to this script's own page directory (no laptop-
# absolute checkout paths), ports are claimed at runtime, and the comparison
# base worktree is a single overridable variable at the top.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
OUT="${OUT:-proof-logs/0361}"
mkdir -p "$OUT"

# Comparison base used by the suites that diff against an older page.
# Override with PC_BASE_PAGE_DIR for a different worktree.
BASE_PAGE_DIR="${PC_BASE_PAGE_DIR:-/home/astroboy/wt/0354/pocket-conquest-page}"

# Claim two distinct free ports from the kernel (bind :0, read back, release).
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

# proof_0354_undo.py also reads page files from disk; point both at this page
# dir and the comparison base so its file-level checks track the page under test.
export PC_PAGE_FILE="${PC_PAGE_FILE:-$HERE/index.html}"
export PC_BASE_PAGE="${PC_BASE_PAGE:-$BASE_PAGE_DIR/index.html}"

/usr/bin/python3 tests/proof_0351_engine.py "$NEW_PAGE" > "$OUT/suite-engine.log" 2>&1; echo "engine rc=$?"
/usr/bin/python3 tests/proof_0354_undo.py "$NEW_PAGE" > "$OUT/suite-0354-undo.log" 2>&1; echo "undo rc=$?"
/usr/bin/python3 tests/proof_0332.py "$NEW_PAGE" "$BASE_PAGE" > "$OUT/suite-0332.log" 2>&1; echo "0332 rc=$?"
/usr/bin/python3 tests/proof_0364_code_validation.py "$NEW_PAGE" > "$OUT/suite-0364-validation.log" 2>&1; echo "0364 rc=$?"

grep -c "^PASS" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0332.log "$OUT"/suite-0364-validation.log
grep -c "^FAIL" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0332.log "$OUT"/suite-0364-validation.log
