"""Read-only UI/UX audit of the prod pages on desktop and phones (Playwright: Chromium for desktop
and Pixel 7, WebKit for iPhone SE and iPhone 15; light and dark; axe-core for accessibility).
It never presses a queue action. Writes screenshots and results.json to OUT_DIR.

Usage: uv run python scripts/ui_audit.py QUEUE_PAGE_TOKEN OUT_DIR [BASE_URL] [DEEP_DIVE_RG]
Once per laptop: uv run playwright install chromium webkit
"""

import json
import sys
import time
from pathlib import Path

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import sync_playwright

T = sys.argv[1]
OUT = Path(sys.argv[2])
BASE = sys.argv[3] if len(sys.argv) > 3 else "https://musicdata-prod.fly.dev"
OUT.mkdir(parents=True, exist_ok=True)
DOC_RG = int(sys.argv[4]) if len(sys.argv) > 4 else 28214

MEASURE = """() => {
  const vw = document.documentElement.clientWidth;
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const targets = [...document.querySelectorAll('a, button, input, [role=tab], summary')].filter(vis);
  const small = targets.map(el => { const r = el.getBoundingClientRect();
      return {t: (el.innerText || el.getAttribute('aria-label') || el.tagName).trim().slice(0, 30),
              w: Math.round(r.width), h: Math.round(r.height)}; })
    .filter(x => x.h < 32 || x.w < 32);
  const overflow = [...document.querySelectorAll('body *')].filter(vis)
    .filter(el => el.getBoundingClientRect().right > vw + 1)
    .slice(0, 8).map(el => el.tagName + '.' + el.className + ' ' + Math.round(el.getBoundingClientRect().right));
  const fonts = {};
  for (const el of document.querySelectorAll('body *')) {
    if (!vis(el) || !el.childNodes.length || ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const f = parseFloat(getComputedStyle(el).fontSize); fonts[f] = (fonts[f] || 0) + 1; }
  return { title: document.title, vw, docW: document.documentElement.scrollWidth,
           h: document.documentElement.scrollHeight, targets: targets.length,
           small_targets: small.length, small_sample: small.slice(0, 12), overflow, fonts,
           h1: [...document.querySelectorAll('h1')].map(h => h.innerText.slice(0, 60)),
           links: document.querySelectorAll('a').length };
}"""

DEVICES = [
    ("desktop", "chromium", {"viewport": {"width": 1440, "height": 900}}),
    ("iphone-se", "webkit", "iPhone SE"),
    ("iphone-15", "webkit", "iPhone 15"),
    ("pixel-7", "chromium", "Pixel 7"),
]

results = []


def shoot(page, name, full=True):
    if not full:
        page.screenshot(path=str(OUT / f"{name}.png"))
        return
    w = page.evaluate("document.documentElement.scrollWidth")
    h = page.evaluate("document.documentElement.scrollHeight")
    page.screenshot(
        path=str(OUT / f"{name}.png"),
        full_page=True,
        clip={"x": 0, "y": 0, "width": w, "height": min(h, 5000)},
    )


def audit(page, dev, name, run_axe=False):
    m = page.evaluate(MEASURE)
    m["device"], m["page"], m["url"] = dev, name, page.url.split("?")[0]
    if run_axe:
        try:
            r = Axe().run(page)
            m["axe"] = [
                {"id": v["id"], "impact": v["impact"], "n": len(v["nodes"]),
                 "sample": v["nodes"][0]["target"] if v["nodes"] else None}
                for v in r.response["violations"]
            ]  # fmt: skip
        except Exception as e:  # noqa: BLE001
            m["axe"] = f"ERR {e}"
    results.append(m)
    shoot(page, f"{dev}--{name}")
    shoot(page, f"{dev}--{name}--fold", full=False)


with sync_playwright() as p:
    for dev, engine, spec in DEVICES:
        for scheme in ("light", "dark") if dev in ("desktop", "iphone-15") else ("light",):
            tag = dev if scheme == "light" else f"{dev}-dark"
            kw = dict(p.devices[spec]) if isinstance(spec, str) else dict(spec)
            browser = getattr(p, engine).launch()
            ctx = browser.new_context(**kw, color_scheme=scheme)
            page = ctx.new_page()
            errs = []
            page.on("console", lambda m, e=errs: m.type == "error" and e.append(m.text[:200]))
            page.on("pageerror", lambda x, e=errs: e.append("pageerror " + str(x)[:200]))
            page.on("requestfailed", lambda r, e=errs: e.append(f"reqfail {r.url.split('?')[0]}"))
            page.on(
                "response",
                lambda r, e=errs: r.status >= 400 and e.append(f"{r.status} {r.url.split('?')[0]}"),
            )

            t0 = time.time()
            page.goto(f"{BASE}/queue?t={T}", wait_until="networkidle")
            page.wait_for_selector(".card", timeout=30000)
            load_s = round(time.time() - t0, 2)
            audit(page, tag, "queue-upnext", run_axe=(scheme == "light"))
            results[-1]["load_s"] = load_s
            album_href = page.locator(".card a.page").first.get_attribute("href")
            if scheme == "light":
                # More and the tag tray open locally only (no request until a tag is pressed)
                page.locator('.card [data-act="more"]').first.click()
                page.locator('.card [data-act="tags"]').first.click()
                shoot(page, f"{tag}--queue-tagtray", full=False)
                page.locator('.card [data-act="more"]').first.click()
                # scroll: header hides, infinite list loads more
                page.evaluate("window.scrollBy(0, 1200)")
                page.wait_for_timeout(300)
                page.evaluate("window.scrollBy(0, 1300)")
                page.wait_for_timeout(1500)
                shoot(page, f"{tag}--queue-scrolled", full=False)
                results[-1]["cards_after_scroll"] = page.locator(".card").count()
                page.evaluate("window.scrollTo(0,0)")
                # profile chips (switching profile only reads)
                chips = page.locator("#profiles [data-profile]")
                results[-1]["profiles"] = chips.all_inner_texts()
            for tab in ("heard", "shows", "progress"):
                page.locator(f'.tab[data-tab="{tab}"]').click()
                page.wait_for_timeout(2500)
                audit(page, tag, f"queue-{tab}", run_axe=(scheme == "light" and tab == "heard"))
            if scheme == "light":
                page.locator('.tab[data-tab="heard"]').click()
                g = page.locator("#heard .genre").first
                if g.count():
                    g.click()
                    page.wait_for_timeout(2500)
                    shoot(page, f"{tag}--queue-heard-filtered", full=False)
            page.locator('.tab[data-tab="upnext"]').click()
            # search with autocomplete
            box = page.locator("input[type=search]")
            box.fill("pavem")
            page.wait_for_timeout(2000)
            shoot(page, f"{tag}--search-suggest", full=False)
            box.press("Enter")
            page.wait_for_load_state("networkidle")
            audit(page, tag, "search-results")

            page.goto(BASE + album_href, wait_until="networkidle")
            audit(page, tag, "album", run_axe=(scheme == "light"))
            hub = page.locator('a[href*="/entities/"]').first
            if hub.count():
                page.goto(BASE + hub.get_attribute("href"), wait_until="networkidle")
                audit(page, tag, "hub", run_axe=(scheme == "light"))
            gl = page.locator('a[href*="/genres/"]').first
            page.goto(f"{BASE}/albums/{DOC_RG}/page?t={T}", wait_until="networkidle")
            audit(page, tag, "album-with-doc")
            if gl.count() == 0:
                gl = page.locator('a[href*="/genres/"]').first
            if gl.count():
                page.goto(BASE + gl.get_attribute("href"), wait_until="networkidle")
                audit(page, tag, "genre", run_axe=(scheme == "light"))
            page.goto(f"{BASE}/albums/{DOC_RG}/documents/deep_dive?t={T}", wait_until="networkidle")
            page.wait_for_timeout(1500)
            audit(page, tag, "deep-dive", run_axe=(scheme == "light"))
            results.append({"device": tag, "errors": sorted(set(errs))})
            browser.close()

(OUT / "results.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
print("done", len(results))
