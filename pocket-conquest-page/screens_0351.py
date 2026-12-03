"""0351 screenshots at 412px: Tier 3 open, with the Logistics worked example and the
barbarian-herding paragraph each fully in frame. Also measures horizontal overflow at
412, 390 and 360 px, prints each new block's text and its viewport box (so the visual
claim is checkable against the source), and confirms all four tiers still render.
"""
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"
OUT = sys.argv[2] if len(sys.argv) > 2 else "."


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png", full_page=False)
    print("shot", name, flush=True)


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 412, "height": 915}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL + "#/docs")
    page.wait_for_timeout(600)
    print("tier order:", page.evaluate(
        "Array.from(document.querySelectorAll('.docs .tier')).map(e=>[e.id, e.open])"), flush=True)

    # open only Tier 3
    page.evaluate("""() => {
        document.querySelectorAll('.docs .tier').forEach(e => { e.open = (e.id === 'tier-advanced'); });
    }""")
    page.wait_for_timeout(250)
    print("tier 3 headings:", page.evaluate(
        "() => Array.from(document.querySelectorAll('#tier-advanced h3')).map(h => h.textContent)"), flush=True)

    # the logistics block: scroll the h3 + its two paragraphs to the top of the frame and
    # assert the whole block is inside the viewport before the shot
    page.evaluate("""() => {
        var h = Array.from(document.querySelectorAll('#tier-advanced h3')).find(x => x.textContent.indexOf('Logistics in practice') === 0);
        h.scrollIntoView(); window.scrollBy(0, -60);
    }""")
    page.wait_for_timeout(250)
    logi_box = page.evaluate("""() => {
        var h = Array.from(document.querySelectorAll('#tier-advanced h3')).find(x => x.textContent.indexOf('Logistics in practice') === 0);
        var p1 = h.nextElementSibling, p2 = p1.nextElementSibling;
        var top = h.getBoundingClientRect().top, bottom = p2.getBoundingClientRect().bottom;
        return { top: Math.round(top), bottom: Math.round(bottom), vh: window.innerHeight,
                 fullyInFrame: top >= 0 && bottom <= window.innerHeight,
                 text: [h.textContent, p1.textContent, p2.textContent].join(" ") };
    }""")
    print("logistics block box:", {k: logi_box[k] for k in ("top", "bottom", "vh", "fullyInFrame")}, flush=True)
    print("logistics text:", logi_box["text"][:1300], flush=True)
    shot(page, "0351-docs-logistics-412")

    # the barbarian-herding paragraph
    page.evaluate("""() => {
        var p = Array.from(document.querySelectorAll('#tier-advanced p')).find(x => x.textContent.indexOf('Herding is a tactic') === 0);
        p.scrollIntoView(); window.scrollBy(0, -120);
    }""")
    page.wait_for_timeout(250)
    herd_box = page.evaluate("""() => {
        var p = Array.from(document.querySelectorAll('#tier-advanced p')).find(x => x.textContent.indexOf('Herding is a tactic') === 0);
        var r = p.getBoundingClientRect();
        return { top: Math.round(r.top), bottom: Math.round(r.bottom), vh: window.innerHeight,
                 fullyInFrame: r.top >= 0 && r.bottom <= window.innerHeight, text: p.textContent };
    }""")
    print("herding box in frame:", {k: herd_box[k] for k in ("top", "bottom", "vh", "fullyInFrame")}, flush=True)
    print("herding text:", herd_box["text"][:1300], flush=True)
    shot(page, "0351-docs-herding-412")

    # whole Tier 3 in one tall capture
    page.evaluate("() => document.querySelector('#tier-advanced').scrollIntoView()")
    page.wait_for_timeout(150)
    page.locator("#tier-advanced").screenshot(path=f"{OUT}/0351-docs-tier3-full.png")
    print("shot 0351-docs-tier3-full", flush=True)

    # overflow at three widths, with tier 3 open
    for w, h in [(412, 915), (390, 844), (360, 740)]:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(200)
        m = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        print("width %d: scrollWidth=%d innerWidth=%d overflow=%s"
              % (w, m[0], m[1], m[0] > m[1]), flush=True)

    # every tier still opens and renders text
    for tid in ["tier-quickstart", "tier-basic", "tier-advanced", "tier-complete"]:
        page.set_viewport_size({"width": 412, "height": 915})
        page.evaluate("(id) => { document.querySelectorAll('.docs .tier').forEach(e => { e.open = (e.id === id); }); }", tid)
        page.wait_for_timeout(120)
        n = page.evaluate("(id) => document.getElementById(id).innerText.trim().length", tid)
        print("tier %s rendered chars: %d" % (tid, n), flush=True)

    print("page errors:", errors, flush=True)
    b.close()
