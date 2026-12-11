#!/usr/bin/env python3
"""0394: cache policy for the split preview. Scoped editor — refuses on an unexpected shape.

Adds, immediately BEFORE `location /pocket-conquest-preview/ {`:
  - ^~ /pocket-conquest-preview/art/   immutable (content-hashed filenames)
  - ^~ /pocket-conquest-preview/css/   immutable
  - ^~ /pocket-conquest-preview/js/    immutable
and inside the preview location, `add_header Cache-Control "no-cache" always;`
so the shell always revalidates.
"""
import os
import sys
import shutil

PATH = "/etc/nginx/sites-available/nordtronics.io"      # the real file; sites-enabled is a symlink
BACKUP = "/etc/nginx/backups/nordtronics.io.bak-0394"    # NEVER inside sites-enabled: nginx includes that dir
MARK = "0394: cache policy for the split preview page"
ANCHOR = "    location /pocket-conquest-preview/ {\n"

BLOCK = """    # 0394: cache policy for the split preview page. Every css/js/art URL the
    # shell names carries a content hash, so these are safe as immutable; the
    # shell and manifest themselves revalidate (no-cache) so a deploy is seen.
    # nginx does not inherit add_header into a location that sets its own, so the
    # security headers are restated here (a CSP on a stylesheet/script/image
    # response is inert, but nosniff is not).
    location ^~ /pocket-conquest-preview/art/ {
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
        try_files $uri =404;
    }
    location ^~ /pocket-conquest-preview/css/ {
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
        try_files $uri =404;
    }
    location ^~ /pocket-conquest-preview/js/ {
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
        try_files $uri =404;
    }

"""


def main():
    src = open(PATH).read()
    if MARK in src:
        print("already applied")
        return 0
    if src.count(ANCHOR) != 1:
        print("refusing: anchor count = %d for %r" % (src.count(ANCHOR), ANCHOR))
        return 1
    i = src.index(ANCHOR)
    # the preview block: insert the cache header just before its try_files
    j = src.index("    location /pocket-conquest-preview/ {", i + 1) if src.count(ANCHOR) > 1 else None
    end = src.index("\n    }\n", i)
    block = src[i:end]
    if 'add_header Cache-Control "no-cache" always;' in block:
        print("refusing: the preview block already sets Cache-Control")
        return 1
    newblock = block.replace("\n        try_files $uri $uri/ =404;",
                             '\n        # 0394: the shell names content-hashed assets; it itself must revalidate.\n'
                             '        add_header Cache-Control "no-cache" always;\n'
                             "        try_files $uri $uri/ =404;")
    if newblock == block:
        print("refusing: try_files line not found in the preview block")
        return 1
    out = src[:i] + BLOCK + newblock + src[end:]
    os.makedirs(os.path.dirname(BACKUP), exist_ok=True)
    shutil.copyfile(PATH, BACKUP)
    open(PATH, "w").write(out)
    print("applied; backup at %s" % BACKUP)
    return 0


if __name__ == "__main__":
    sys.exit(main())
