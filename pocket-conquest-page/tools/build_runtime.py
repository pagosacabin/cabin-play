#!/usr/bin/env python3
"""Build the deployable runtime tree from the split sources.

    python3 tools/build_runtime.py [--out dist/runtime]

Source (committed, readable):
    index.html   shell referencing css/app.css and js/<name>.js
    css/app.css  styles, art at ../art/<name>.<hash>.webp
    js/*.js      ordered code modules
    art/*.webp   content-hashed art files

Output (generated, what gets deployed):
    index.html                     the same shell with content-hashed css/js URLs
    css/app.<hash>.css
    js/<name>.<hash>.js
    art/<name>.<hash>.webp         copied unchanged
    manifest.json                  path -> sha256 for every served file

Why hashed names: every URL the shell names is immutable, so an old shell and a
new shell can be served from the same directory at the same time and no reader
can ever get a mixed-version game. A deploy only adds files and then swaps
index.html with one atomic rename.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.dirname(HERE)
CSS_LINK = '<link rel="stylesheet" href="css/app.css" />'
SCRIPT_RE = re.compile(r'<script src="(js/[A-Za-z0-9._-]+)\.js"></script>')


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(PAGE, "dist", "runtime"))
    a = ap.parse_args()
    out = a.out
    if os.path.isdir(out):
        shutil.rmtree(out)
    for d in ("css", "js", "art"):
        os.makedirs(os.path.join(out, d))

    files = {}

    def emit(rel_dst, src_path):
        dst = os.path.join(out, rel_dst)
        shutil.copyfile(src_path, dst)
        files[rel_dst] = sha(dst)
        return rel_dst

    # art: names already carry a content hash; copy as-is
    for f in sorted(os.listdir(os.path.join(PAGE, "art"))):
        if f.endswith(".webp"):
            emit("art/" + f, os.path.join(PAGE, "art", f))

    # css: content-hashed copy, same bytes (its art URLs already point at art/)
    css_src = os.path.join(PAGE, "css", "app.css")
    css_name = "css/app.%s.css" % sha(css_src)[:10]
    emit(css_name, css_src)

    # js: content-hashed copies
    js_map = {}
    for f in sorted(os.listdir(os.path.join(PAGE, "js"))):
        if f.endswith(".js"):
            stem = f[:-3]
            name = "js/%s.%s.js" % (stem, sha(os.path.join(PAGE, "js", f))[:10])
            emit(name, os.path.join(PAGE, "js", f))
            js_map[stem] = name

    # shell: rewrite the css link and every script src to the hashed names
    with open(os.path.join(PAGE, "index.html"), encoding="utf-8") as fh:
        shell = fh.read()
    # NIT (review round 3): refuse instead of silently emitting an unhashed URL
    # if the shell's <link> or <script> markup stops matching these patterns.
    if CSS_LINK not in shell:
        sys.exit("refusing: css link not found in index.html: %s" % CSS_LINK)
    if not SCRIPT_RE.search(shell):
        sys.exit("refusing: no <script src=\"js/...\"> tags found in index.html")
    shell = shell.replace(CSS_LINK, '<link rel="stylesheet" href="%s" />' % css_name)
    shell = SCRIPT_RE.sub(lambda m: '<script src="%s"></script>' % js_map[m.group(1)[3:]], shell)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(shell)
    files["index.html"] = sha(os.path.join(out, "index.html"))

    manifest = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_sha": os.environ.get("SOURCE_SHA", ""),
        "files": dict(sorted(files.items())),
    }
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
        fh.write("\n")

    total = sum(os.path.getsize(os.path.join(out, p)) for p in files)
    print("runtime -> %s" % os.path.relpath(out, PAGE))
    print("files=%d bytes=%d shell_bytes=%d css_bytes=%d js_bytes=%d art_bytes=%d" % (
        len(files), total, files and os.path.getsize(os.path.join(out, "index.html")),
        os.path.getsize(os.path.join(out, css_name)),
        sum(os.path.getsize(os.path.join(out, p)) for p in js_map.values()),
        sum(os.path.getsize(os.path.join(out, p)) for p in files if p.startswith("art/"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
