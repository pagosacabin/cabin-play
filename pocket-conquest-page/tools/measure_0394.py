#!/usr/bin/env python3
"""0394 measurement: what a browser actually downloads on first load and after a deploy.

    /usr/bin/python3 tools/measure_0394.py [url] [--profile DIR] [--label NAME]

Prints one line per network response (status + bytes) and a summary:
    total body bytes, request count, 304 count, and bytes by kind (doc/js/css/img).
Reusing --profile across runs is what proves the cache claim: run once cold, once
warm (same profile), then again after a deploy (same profile).
"""
import argparse
import collections
import json
import sys

from playwright.sync_api import sync_playwright

p = argparse.ArgumentParser()
p.add_argument("url", nargs="?", default="https://nordtronics.io/pocket-conquest-preview/")
p.add_argument("--profile", default="/tmp/pc0394-profile")
p.add_argument("--label", default="run")
a = p.parse_args()

resp = []
seen = []


def _collect(r):
    resp.append(r)


with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(a.profile, viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.on("response", _collect)
    page.goto(a.url, wait_until="networkidle", timeout=60000)
    page.wait_for_timeout(1500)
    # sizes are only final once the transfer finished, so read them after the load
    for r in resp:
        try:
            wire = r.request.sizes()["responseBodySize"]
        except Exception:
            wire = -1
        seen.append((r.request.resource_type, r.url, r.status, wire))
    ctx.close()

if not seen:
    print("no responses captured")
    sys.exit(1)

by_kind = collections.Counter()
for kind, url, status, wire in seen:
    if status == 200 and wire > 0:
        by_kind[kind] += wire
total = sum(by_kind.values())
for kind, url, status, wire in seen:
    if status == 200 and wire > 0:
        print("  %-10s %8d  %s" % (kind, wire, url.replace("https://nordtronics.io", "")))
print(json.dumps({
    "label": a.label,
    "requests": len(seen),
    "not_modified": sum(1 for s in seen if s[2] == 304),
    "cache_hits": sum(1 for s in seen if s[2] == 200 and s[3] == 0),
    "total_wire_bytes": total,
    "by_kind": dict(by_kind),
}, indent=1))
