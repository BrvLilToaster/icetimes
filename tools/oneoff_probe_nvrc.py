"""One-off, read-only probe: which public NVRC PerfectMind booking lists carry the drop-in skates and
ice sessions shown on nvrc.ca/drop-in-schedules? Loads public pages only; never signs in or registers."""
import json, re
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path("debug"); OUT.mkdir(exist_ok=True)
WIDGET = "https://nvrc.perfectmind.com/23734/Clients/BookMe4?widgetId=a28b2c65-61af-407f-80d1-eaa58f30a94a"
res = {}
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 900}, locale="en-CA", timezone_id="America/Vancouver")
    pg.goto(WIDGET, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    (OUT / "nvrc_widget.txt").write_text(pg.locator("body").inner_text())
    links = pg.eval_on_selector_all("a", "els => els.map(e => [e.innerText.trim(), e.href])")
    res["widget_links"] = [l for l in links if l[0]][:200]
    cal = [l for l in links if "calendarId" in l[1]]
    res["calendar_links"] = cal
    texts = [t for t, _ in links if t]
    # widget tiles are often buttons/divs: click the ones that look like drop-in ice/skate lists
    cands = [t for t in dict.fromkeys(texts + [x.strip() for x in pg.locator("body").inner_text().splitlines()])
             if re.search(r"skat|ice|arena|hockey|stick|drop", t, re.I) and len(t) < 60]
    res["candidates"] = cands
    res["lists"] = {}
    for t in cands[:12]:
        try:
            pg.goto(WIDGET, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
            pg.get_by_text(t, exact=True).first.click(timeout=15000); pg.wait_for_timeout(8000)
            body = pg.locator("body").inner_text()
            res["lists"][t] = {"url": pg.url, "head": [l for l in body.splitlines() if l.strip()][:80]}
        except Exception as e:
            res["lists"][t] = {"error": str(e)[:150]}
    for t, u in cal[:10]:
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
            body = pg.locator("body").inner_text()
            res["lists"]["cal:" + t] = {"url": u, "head": [l for l in body.splitlines() if l.strip()][:80]}
        except Exception as e:
            res["lists"]["cal:" + t] = {"error": str(e)[:150]}
    b.close()
(OUT / "nvrc_probe.json").write_text(json.dumps(res, indent=1))
print(json.dumps({k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in res.items()}))
