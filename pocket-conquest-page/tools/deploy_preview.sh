#!/usr/bin/env bash
# Deploy the built runtime tree to the preview directory on the VPS.
#
#   tools/deploy_preview.sh [--host deploy@89.117.21.105]
#
# Mechanism (0394 step 3): every asset URL is content-addressed, so a deploy only
# ADDS files. The shell is uploaded as index.html.tmp, its sha256 is checked on the
# host against manifest.json, and only then is it renamed over index.html — one
# atomic rename flips the version. No reader can see a shell that names files it
# has not got, and an in-flight old page keeps working because its files remain.
set -euo pipefail

HOST="deploy@89.117.21.105"
DEST="/var/www/nordtronics/pocket-conquest-preview"
PAGE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$PAGE/dist/runtime"

while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

[ -f "$SRC/index.html" ] || { echo "no build at $SRC — run tools/build_runtime.py" >&2; exit 1; }

echo "== uploading assets (content-addressed; existing names are never rewritten)"
rsync -az --ignore-existing \
  "$SRC/art/" "$HOST:$DEST/art/"
rsync -az --ignore-existing \
  "$SRC/css/" "$HOST:$DEST/css/"
rsync -az --ignore-existing \
  "$SRC/js/" "$HOST:$DEST/js/"

echo "== uploading the shell and manifest as .tmp"
rsync -az "$SRC/index.html"   "$HOST:$DEST/index.html.tmp"
rsync -az "$SRC/manifest.json" "$HOST:$DEST/manifest.json.tmp"

echo "== verifying every served file against the manifest (on the host)"
/usr/bin/python3 - "$SRC/manifest.json" > /tmp/pc-0394-manifest.sha256 <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
for path, digest in sorted(m["files"].items()):
    print("%s  %s" % (digest, path))
PY
rsync -az /tmp/pc-0394-manifest.sha256 "$HOST:$DEST/.manifest.sha256.tmp"
ssh "$HOST" "cd '$DEST' && sha256sum -c .manifest.sha256.tmp --quiet && echo MANIFEST-OK"

echo "== flipping the shell (atomic rename)"
ssh "$HOST" "cd '$DEST' && mv -f index.html.tmp index.html && mv -f manifest.json.tmp manifest.json && rm -f .manifest.sha256.tmp && ls -l index.html manifest.json"

echo "== deployed"
