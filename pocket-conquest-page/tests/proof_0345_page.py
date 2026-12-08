#!/usr/bin/env python3
"""0345 proof -- bridge addresses pre-filled from the page path, no pasting.

The page is served from two paths (live /pocket-conquest/, preview
/pocket-conquest-preview/) and must derive its bridge from the path:

  A  fresh profile, preview path: #onlineUrl and #junoUrl show the PREVIEW
     base, nothing is typed, Start online game creates a session on that base
  B  fresh profile, live path: both fields show the LIVE base, and Start
     creates on it
  C  a stored pc-online-base still wins: the field shows it and Start uses it
  D  visiting the preview path does not pin the derived preview base into
     localStorage (a live profile keeps its own default)
  E  the join link still carries &bridge=<the session's base>

The page is served locally under both paths. The tailnet host is never
contacted: every request to a derived base is intercepted and forwarded to a
local bridge (server.py) that acts as the stand-in, and each forwarded URL is
recorded -- that record is the evidence that the page used the derived base.

Usage: /usr/bin/python3 proof_0345_page.py
"""
import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE_DIR = HERE
BRIDGE_PORT = 8773
BRIDGE = "http://127.0.0.1:%d" % BRIDGE_PORT
STATE = "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0345/bridge-state.json"
BRIDGE_CWD = os.environ.get("PC_BRIDGE_CWD", "/home/astroboy/wt/0338/pocket-conquest-bridge")

PREVIEW_BASE = "https://home.tail2bff3f.ts.net/pocket-conquest-preview"
LIVE_BASE = "https://home.tail2bff3f.ts.net/pocket-conquest"
STORED_BASE = "https://stored.example.test/custom-bridge"

fails = []
seen = []  # every intercepted URL, in order
page_errors = []  # every uncaught page error, across all clients


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


class PageHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=PAGE_DIR, **kw)

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        # Serve index.html for the mount root and for any path that is not a
        # real file, so both mount points behave like the deployed installs.
        local = os.path.join(PAGE_DIR, path.lstrip("/"))
        if path in ("", "/") or not os.path.isfile(local):
            self.path = "/index.html"
        super().do_GET()


def start_page_server():
    httpd = socketserver.TCPServer(("127.0.0.1", 0), PageHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


def start_bridge():
    env = {"PC_BRIDGE_PORT": str(BRIDGE_PORT), "PC_BRIDGE_STATE_FILE": STATE,
           "DEEPSEEK_API_KEY": "dummy", "PC_BRIDGE_RATE_PER_MIN": "600",
           "PATH": "/usr/bin:/bin:/usr/local/bin"}
    return subprocess.Popen([sys.executable, "server.py"], cwd=BRIDGE_CWD, env=env,
                            stdout=open("/tmp/bridge8773.log", "ab"), stderr=subprocess.STDOUT)


def stop_bridge(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def wait_until(fn, timeout=20.0, step=0.25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


def make_forward(base):
    """Forward an intercepted request for `base` to the local stand-in."""
    def forward(route):
        req = route.request
        url = req.url
        seen.append((req.method, url))
        if not url.startswith(base):
            route.fulfill(status=502, body=b'{"error":"unexpected base"}',
                          headers={"Content-Type": "application/json"})
            return
        path = url[len(base):] or "/"
        data = req.post_data.encode() if req.post_data else None
        fwd = urllib.request.Request(BRIDGE + path, data=data, method=req.method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(fwd, timeout=20) as r:
                body, status = r.read(), r.status
        except urllib.error.HTTPError as e:
            body, status = e.read(), e.code
        except Exception as e:  # stand-in unreachable -- surface it, do not hide it
            body, status = json.dumps({"error": "standin unreachable: %s" % e}).encode(), 502
        route.fulfill(status=status, body=body, headers={"Content-Type": "application/json"})
    return forward
    data = req.post_data.encode() if req.post_data else None
    fwd = urllib.request.Request(BRIDGE + path, data=data, method=req.method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(fwd, timeout=20) as r:
            body, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, status = e.read(), e.code
    except Exception as e:  # stand-in unreachable -- surface it, do not hide it
        body, status = json.dumps({"error": "standin unreachable: %s" % e}).encode(), 502
    route.fulfill(status=status, body=body, headers={"Content-Type": "application/json"})


def fields(p):
    return p.evaluate("""() => ({
        online: (document.getElementById('onlineUrl')||{}).value || '',
        juno: (document.getElementById('junoUrl')||{}).value || '',
        stored: localStorage.getItem('pc-online-base'),
        base: (window.ui && ui.online && ui.online.base) || '',
        status: (document.getElementById('onlineStatus')||{}).textContent || '',
        link: (document.getElementById('onlineLink')||{}).value || '',
        errs: window.__errs || [] })""")


def open_friend(p, url):
    p.on("pageerror", lambda e: page_errors.append(str(e)))
    p.goto(url + "#/play")
    p.wait_for_function("() => !!document.getElementById('mode-friend')", timeout=20000)
    p.evaluate("() => pickMode('friend')")
    p.wait_for_selector("#onlineStartBtn", state="visible", timeout=10000)


def start_online(p):
    p.click("#onlineStartBtn")
    ok = wait_until(lambda: "created" in (p.evaluate(
        "(document.getElementById('onlineStatus')||{}).textContent || ''")), timeout=25)
    return ok


def main():
    global PROC
    httpd, page_origin = start_page_server()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # --- A: fresh profile on the preview path ---------------------------
        ca = browser.new_context()
        pa = ca.new_page()
        pa.route("https://home.tail2bff3f.ts.net/**", make_forward(PREVIEW_BASE))
        open_friend(pa, page_origin + "/pocket-conquest-preview/")
        fa = fields(pa)
        check("A preview: #onlineUrl pre-filled with the preview base", fa["online"] == PREVIEW_BASE, fa["online"])
        check("A preview: #junoUrl uses the same derived preview base", fa["juno"] == PREVIEW_BASE, fa["juno"])
        check("A preview: nothing stored yet (pre-fill is not persistence)", fa["stored"] is None, str(fa["stored"]))
        ok = start_online(pa)
        fa = fields(pa)
        check("A preview: Start creates without any typing", bool(ok), fa["status"])
        check("A preview: the session lives on the preview base", fa["base"] == PREVIEW_BASE, fa["base"])
        check("A preview: the bridge call actually went to the preview base",
              any(u.startswith(PREVIEW_BASE + "/") for _m, u in seen), str(seen[-1] if seen else None))
        check("A preview: no live-base request was made", not any(u.startswith(LIVE_BASE + "/") for _m, u in seen))
        check("A preview: join link carries bridge=preview", ("bridge=" + PREVIEW_BASE.replace(":", "%3A").replace("/", "%2F")) in fa["link"]
              or "bridge=" + PREVIEW_BASE in fa["link"], fa["link"][:120])
        check("A preview: the derived default was NOT pinned into storage", fields(pa)["stored"] is None,
              str(fields(pa)["stored"]))
        ca.close()

        # --- B: fresh profile on the live path ------------------------------
        seen.clear()
        cb = browser.new_context()
        pb = cb.new_page()
        pb.route("https://home.tail2bff3f.ts.net/**", make_forward(LIVE_BASE))
        open_friend(pb, page_origin + "/pocket-conquest/")
        fb = fields(pb)
        check("B live: #onlineUrl pre-filled with the live base", fb["online"] == LIVE_BASE, fb["online"])
        check("B live: #junoUrl pre-filled with the live base", fb["juno"] == LIVE_BASE, fb["juno"])
        ok = start_online(pb)
        fb = fields(pb)
        check("B live: Start creates without typing", bool(ok), fb["status"])
        check("B live: the session lives on the live base", fb["base"] == LIVE_BASE, fb["base"])
        check("B live: the bridge call went to the live base",
              any(u.startswith(LIVE_BASE + "/") for _m, u in seen), str(seen[-1] if seen else None))
        check("B live: no preview-base request was made", not any(u.startswith(PREVIEW_BASE + "/") for _m, u in seen))
        cb.close()

        # --- C: a stored pc-online-base wins over the derived default -------
        seen.clear()
        cc = browser.new_context()
        pc = cc.new_page()
        pc.route("https://stored.example.test/**", make_forward(STORED_BASE))
        pc.goto(page_origin + "/pocket-conquest-preview/")  # set storage on one origin
        pc.evaluate("(v) => localStorage.setItem('pc-online-base', v)", STORED_BASE)
        pc.close()
        pc = cc.new_page()
        pc.route("https://stored.example.test/**", make_forward(STORED_BASE))
        open_friend(pc, page_origin + "/pocket-conquest-preview/")
        fc = fields(pc)
        check("C stored: the field shows the stored base, not the derived one", fc["online"] == STORED_BASE, fc["online"])
        ok = start_online(pc)
        fc = fields(pc)
        check("C stored: Start uses the stored base", bool(ok) and fc["base"] == STORED_BASE,
              "%s base=%s" % (fc["status"], fc["base"]))
        check("C stored: the bridge call went to the stored base",
              any(u.startswith(STORED_BASE + "/") for _m, u in seen), str(seen[-1] if seen else None))
        cc.close()

        # --- E: a typed value is remembered and wins over the derived one ---
        seen.clear()
        ce = browser.new_context()
        pe = ce.new_page()
        pe.route("https://typed.example.test/**", make_forward("https://typed.example.test/bridge"))
        open_friend(pe, page_origin + "/pocket-conquest/")
        pe.fill("#onlineUrl", "https://typed.example.test/bridge")
        ok = start_online(pe)
        fe = fields(pe)
        check("D typed: a typed base wins and is remembered",
              bool(ok) and fe["base"] == "https://typed.example.test/bridge"
              and fe["stored"] == "https://typed.example.test/bridge",
              "%s base=%s stored=%s" % (fe["status"], fe["base"], fe["stored"]))
        ce.close()

        # --- H: no page errors on any of the above --------------------------
        check("H no page errors", not page_errors, str(page_errors[:2]))

        browser.close()
    httpd.shutdown()

    print("\nFAILED: " + ", ".join(fails) if fails else "\nRESULT: ALL PASS", flush=True)
    return 1 if fails else 0


PROC = None

if __name__ == "__main__":
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    try:
        os.unlink(STATE)
    except FileNotFoundError:
        pass
    PROC = start_bridge()
    try:
        up = wait_until(lambda: "ok" in json.dumps(json.loads(urllib.request.urlopen(BRIDGE + "/health", timeout=5).read().decode())), timeout=20)
        if not up:
            print("FAIL  bridge stand-in did not come up on " + BRIDGE)
            sys.exit(1)
        rc = main()
    finally:
        stop_bridge(PROC)
    sys.exit(rc)
