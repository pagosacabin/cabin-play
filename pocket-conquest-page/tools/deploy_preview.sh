#!/usr/bin/env bash
# Deploy the built runtime tree to the preview directory on the VPS.
#
#   tools/deploy_preview.sh [--host deploy@89.117.21.105]
#
# Mechanism (0394 step 3): every asset URL is content-addressed, so a deploy only
# ADDS files. Assets are uploaded, then re-checked against manifest.json ON THE
# HOST; the shell goes up as index.html.tmp, its sha256 is verified, and only then
# is it renamed over index.html — one atomic rename flips the version. No reader
# can see a shell that names files it has not got, and an in-flight old page keeps
# working because its files remain in place.
#
# The preview directory is root-owned, so the installs go through sudo; the
# staging copy under $HOME is unprivileged.
set -euo pipefail

HOST="deploy@89.117.21.105"
DEST="/var/www/nordtronics/pocket-conquest-preview"
STAGE="/home/deploy/pc-0394-staging"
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

# manifest -> two checksum lists (everything-but-shell, and the shell)
/usr/bin/python3 - "$SRC/manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
with open("/tmp/pc-0394-assets.sha256", "w") as a, open("/tmp/pc-0394-index.sha256", "w") as i:
    for path, digest in sorted(m["files"].items()):
        (i if path == "index.html" else a).write("%s  %s\n" % (digest, path))
PY

echo "== staging on the host"
rsync -az --delete "$SRC/" "$HOST:$STAGE/"
rsync -az /tmp/pc-0394-assets.sha256 /tmp/pc-0394-index.sha256 "$HOST:$STAGE/"

echo "== installing assets (add-only; existing content-addressed names are never rewritten)"
ssh "$HOST" "sudo -n mkdir -p '$DEST/art' '$DEST/css' '$DEST/js' && \
  sudo -n rsync -a --ignore-existing '$STAGE/art/' '$DEST/art/' && \
  sudo -n rsync -a --ignore-existing '$STAGE/css/' '$DEST/css/' && \
  sudo -n rsync -a --ignore-existing '$STAGE/js/' '$DEST/js/' && \
  sudo -n chown -R root:root '$DEST/art' '$DEST/css' '$DEST/js' && \
  sudo -n chmod -R a+rX '$DEST/art' '$DEST/css' '$DEST/js'"

echo "== verifying every asset on the host against the manifest"
ssh "$HOST" "cd '$DEST' && sha256sum -c '$STAGE/pc-0394-assets.sha256' --quiet && echo ASSETS-OK"

echo "== staging the shell as index.html.tmp and checking it"
ssh "$HOST" "sudo -n install -m 644 -o root -g root '$STAGE/index.html' '$DEST/index.html.tmp' && \
  test \"\$(sha256sum '$DEST/index.html.tmp' | cut -d' ' -f1)\" = \"\$(cut -d' ' -f1 '$STAGE/pc-0394-index.sha256')\" && echo SHELL-TMP-OK"

echo "== flipping the shell (atomic rename)"
ssh "$HOST" "cd '$DEST' && sudo -n mv -f index.html.tmp index.html && \
  sudo -n install -m 644 -o root -g root '$STAGE/manifest.json' manifest.json && \
  ls -l index.html manifest.json"

echo "== deployed"
