#!/usr/bin/env bash
# Regenerate the regression suites for 0359 iteration 2 against the NEW page,
# with the 0354 page as the comparison base where a script takes one.
set -u
cd /home/astroboy/wt/0359/pocket-conquest-page
OUT=proof-logs/iteration-2
mkdir -p "$OUT"
/usr/bin/python3 -m http.server 8995 --bind 127.0.0.1 >/dev/null 2>&1 &
NP=$!
/usr/bin/python3 -m http.server 8996 --bind 127.0.0.1 --directory /home/astroboy/wt/0354/pocket-conquest-page >/dev/null 2>&1 &
BP=$!
sleep 1
/usr/bin/python3 proof_0351_engine.py http://127.0.0.1:8995/index.html > "$OUT/suite-engine.log" 2>&1; echo "engine rc=$?"
/usr/bin/python3 proof_0354_undo.py http://127.0.0.1:8995/index.html > "$OUT/suite-0354-undo.log" 2>&1; echo "undo rc=$?"
/usr/bin/python3 proof_0332.py http://127.0.0.1:8995/index.html http://127.0.0.1:8996/index.html > "$OUT/suite-0332.log" 2>&1; echo "0332 rc=$?"
kill $NP $BP 2>/dev/null
grep -c "^PASS" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0332.log
grep -c "^FAIL" "$OUT"/suite-engine.log "$OUT"/suite-0354-undo.log "$OUT"/suite-0332.log
