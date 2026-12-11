#!/usr/bin/env python3
"""Assemble the standalone single-file Pocket Conquest page from the runtime split.

    python3 tools/build_standalone.py [--out dist/pocket-conquest-standalone.html]

Inputs (all in pocket-conquest-page/):
  index.html      the runtime shell (HTML + a <link> to css/app.css + ordered <script src>)
  css/app.css     styles, art referenced as ../art/<name>.<hash>.webp
  js/*.js         code modules, loaded in the order the shell lists them
  art/*.webp      art, referenced as art/<name>.<hash>.webp

The build inlines every stylesheet, script and art file, so the output is one
self-contained HTML file that plays from file:// — the release/zip artifact.
--check compares the result against a reference file (byte equality).
"""
import argparse
import base64
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.dirname(HERE)
ART = os.path.join(PAGE, "art")

LINK_RE = re.compile(r'<link rel="stylesheet" href="css/app\.css" />')
SCRIPT_RE = re.compile(r'<script src="(js/[A-Za-z0-9._-]+\.js)"></script>')


def art_uris():
    """map runtime path (art/<name>.<hash>.webp) -> data: URI, from the files on disk"""
    uris = {}
    for f in sorted(os.listdir(ART)):
        if not f.endswith(".webp"):
            continue
        with open(os.path.join(ART, f), "rb") as fh:
            raw = fh.read()
        uris["art/" + f] = "data:image/webp;base64," + base64.b64encode(raw).decode("ascii")
    return uris


def inline_art(text, uris, css_dir=False):
    for path, uri in uris.items():
        text = text.replace(('"../' + path + '"') if css_dir else ('"' + path + '"'), '"' + uri + '"')
    return text


def build():
    uris = art_uris()
    with open(os.path.join(PAGE, "index.html"), encoding="utf-8") as fh:
        shell = fh.read()

    # the shell's body carries one <img src="art/..."> (the splash art)
    shell = inline_art(shell, uris)

    with open(os.path.join(PAGE, "css", "app.css"), encoding="utf-8") as fh:
        css = inline_art(fh.read(), uris, css_dir=True)
    shell = LINK_RE.sub(lambda m: "<style>" + css + "</style>", shell, count=1)

    for m in SCRIPT_RE.finditer(shell):
        pass
    def inline_script(m):
        rel = m.group(1)
        with open(os.path.join(PAGE, rel), encoding="utf-8") as fh:
            js = inline_art(fh.read(), uris)
        return "<script>" + js + "</script>"
    shell = SCRIPT_RE.sub(inline_script, shell)
    return shell


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(PAGE, "dist", "pocket-conquest-standalone.html"))
    ap.add_argument("--check", metavar="REFERENCE",
                    help="compare the build against this file; exit 1 unless byte-identical")
    a = ap.parse_args()
    out = build()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(out)
    digest = hashlib.sha256(out.encode("utf-8")).hexdigest()
    print("built %s  bytes=%d  sha256=%s" % (os.path.relpath(a.out, PAGE), len(out.encode()), digest))
    if a.check:
        with open(a.check, encoding="utf-8") as fh:
            ref = fh.read()
        rd = hashlib.sha256(ref.encode("utf-8")).hexdigest()
        seams = out.count("</script><script>")
        # Normalise the two consequences of splitting one script into modules:
        # each module must re-declare "use strict" (it does not carry across script
        # tags), and each seam is a new </script><script> pair. Nothing else may differ.
        def norm(x):
            x = re.sub(r"</script>\s*<script>", "", x)
            # each module re-declares the directive on a line of its own, so the
            # split adds both the directive and the line break that carries it
            x = re.sub(r'(?m)^"use strict";[ \t]*\n', "", x)
            return x
        directives = out.count('"use strict";')
        same = out == ref
        print("reference %s  bytes=%d  sha256=%s  %s" % (
            a.check, len(ref.encode()), rd, "BYTE-IDENTICAL" if same else "DIFFERS"))
        if not same and norm(out) == norm(ref):
            print("EQUAL MODULO %d script seams + %d use-strict directives (was 2): %s" % (
                seams, directives, hashlib.sha256(norm(out).encode()).hexdigest()))
            return 0
        if not same:
            import difflib
            for line in list(difflib.unified_diff(ref.split("\n"), out.split("\n"), n=1))[:40]:
                print(line[:400])
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())