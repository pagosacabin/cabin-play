"""0351 screenshots at 412px: Tier 3 open, with the Logistics worked example and the
barbarian-herding paragraph each in frame. Also measures horizontal overflow at 412,
390 and 360 px and prints the two new blocks' text so the visual claim is checkable
against the source.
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

    adv = page.locator("#tier-advanced")
    print("tier 3 headings:", adv.evaluate(
        "el => Array.from(el.querySelectorAll('h3')).map(h => h.textContent)"), flush=True)

    # the logistics block
    logi = adv.locator("h3", has_text="Logistics in practice")
    logi.scroll_into_view_if_needed()
    page.evaluate("window.scrollBy(0, -60)")
    page.wait_for_timeout(200)
    print("logistics text:", " ".join(logi.evaluate(
        "el => [el.textContent, el.nextElementSibling.textContent, el.nextElementSibling.nextElementSibling.textContent]"))[:1200], flush=True)
    shot(page, "0351-docs-logistics-412")

    # the barbarian-herding paragraph
    herd = adv.locator("p", has_text="Herding is a tactic")
    herd.scroll_into_view_if_needed()
    page.evaluate("window.scrollBy(0, -120)")
    page.wait_for_timeout(200)
    print("herding text:", herd.inner_text()[:1200], flush=True)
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
