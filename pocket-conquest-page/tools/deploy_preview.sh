#!/usr/bin/env bash
# Deploy the built runtime tree to the preview directory on the VPS.
#
#   tools/deploy_preview.sh [--host deploy@89.117.21.105]
#
# Mechanism (0394 step 3): every asset URL is content-addressed, so a deploy only
# ADDS files. Assets are uploaded, then re-checked against manifest.json ON THE
# HOST; the shell goes up as a per-run temp file, its sha256 is verified against
# the manifest, and only then is it renamed over index.html — one atomic rename
# flips the version. No reader can see a shell that names files it has not got,
# and an in-flight old page keeps working because its files remain in place.
#
# Concurrency (Nova review, PR #12): every temp name is per-run (STAMP) and the
# whole deploy is serialized by a local flock, so two deploys cannot interleave a
# candidate and a promote, and a stale /tmp list from another run is impossible.
#
# The preview directory is root-owned, so the installs go through sudo; the
# staging copy under $HOME is unprivileged.
set -euo pipefail

HOST="deploy@89.117.21.105"
DEST="/var/www/nordtronics/pocket-conquest-preview"
PAGE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$PAGE/dist/runtime"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)-$$"
STAGE="/home/deploy/pc-0394-staging-$STAMP"
LOCK="/tmp/pc-0394-deploy.lock"

while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

[ -f "$SRC/index.html" ] || { echo "no build at $SRC — run tools/build_runtime.py" >&2; exit 1; }

exec 9>"$LOCK"
flock -w 600 9 || { echo "another deploy holds $LOCK" >&2; exit 1; }

cleanup() { ssh "$HOST" "rm -rf '$STAGE'" >/dev/null 2>&1 || true; rm -f "/tmp/pc-0394-$STAMP-assets.sha256" "/tmp/pc-0394-$STAMP-index.sha256"; }
trap cleanup EXIT

# manifest -> two checksum lists (everything-but-shell, and the shell alone)
/usr/bin/python3 - "$SRC/manifest.json" "$STAMP" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
stamp = sys.argv[2]
with open("/tmp/pc-0394-%s-assets.sha256" % stamp, "w") as a, \
     open("/tmp/pc-0394-%s-index.sha256" % stamp, "w") as i:
    for path, digest in sorted(m["files"].items()):
        (i if path == "index.html" else a).write("%s  %s\n" % (digest, path))
PY

echo "== staging on the host ($STAMP)"
rsync -az "$SRC/" "$HOST:$STAGE/"
rsync -az "/tmp/pc-0394-$STAMP-assets.sha256" "/tmp/pc-0394-$STAMP-index.sha256" "$HOST:$STAGE/"

echo "== installing assets (add-only; existing content-addressed names are never rewritten)"
ssh "$HOST" "sudo -n mkdir -p '$DEST/art' '$DEST/css' '$DEST/js' && \
  sudo -n rsync -a --ignore-existing '$STAGE/art/' '$DEST/art/' && \
  sudo -n rsync -a --ignore-existing '$STAGE/css/' '$DEST/css/' && \
  sudo -n rsync -a --ignore-existing '$STAGE/js/' '$DEST/js/' && \
  sudo -n chown -R root:root '$DEST/art' '$DEST/css' '$DEST/js' && \
  sudo -n chmod -R a+rX '$DEST/art' '$DEST/css' '$DEST/js'"

echo "== verifying every asset on the host against the manifest (the shell is checked separately)"
ssh "$HOST" "cd '$DEST' && sha256sum -c '$STAGE/pc-0394-$STAMP-assets.sha256' --quiet && echo ASSETS-OK"

echo "== staging the shell + manifest under per-run names and checking them"
ssh "$HOST" "sudo -n install -m 644 -o root -g root '$STAGE/index.html' '$DEST/index.html.tmp.$STAMP' && \
  sudo -n install -m 644 -o root -g root '$STAGE/manifest.json' '$DEST/manifest.json.tmp.$STAMP' && \
  cd '$DEST' && \
  test \"\$(sha256sum 'index.html.tmp.$STAMP' | cut -d' ' -f1)\" = \"\$(cut -d' ' -f1 '$STAGE/pc-0394-$STAMP-index.sha256')\" && echo SHELL-TMP-OK"

echo "== flipping the shell (atomic renames)"
ssh "$HOST" "cd '$DEST' && sudo -n mv -f 'index.html.tmp.$STAMP' index.html && \
  sudo -n mv -f 'manifest.json.tmp.$STAMP' manifest.json && ls -l index.html manifest.json"

echo "== deployed ($STAMP)"
