"""One-off, read-only probe: how NVRC's public "Ice Arena" booking page (stick & puck, hockey, figure skating)
lists its dates and times. Loads public pages only; never signs in, registers or books."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path("debug"); OUT.mkdir(exist_ok=True)
ICE = ("https://nvrc.perfectmind.com/23734/Clients/BookMe4BookingPages/BookingCoursesPage?"
       "calendarId=a1213731-2476-4eb7-9546-31627d57fd70&widgetId=a28b2c65-61af-407f-80d1-eaa58f30a94a&embed=False")
res = {}
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 900}, locale="en-CA", timezone_id="America/Vancouver")
    pg.goto(ICE, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    shows = pg.get_by_text("Show", exact=True)
    res["shows"] = shows.count()
    for i in range(shows.count()):
        try:
            shows.nth(i).click(timeout=10000); pg.wait_for_timeout(3000)
        except Exception as e:
            res[f"err{i}"] = str(e)[:120]
    pg.wait_for_timeout(4000)
    body = [l.strip() for l in pg.locator("body").inner_text().splitlines() if l.strip()]
    (OUT / "nvrc_ice.txt").write_text("\n".join(body))
    res["lines"] = len(body)
    res["links"] = pg.eval_on_selector_all("a", "els => els.map(e => [e.innerText.trim(), e.href]).filter(x => /courseId|eventId|classId|Details/i.test(x[1]))")[:40]
    # open the first course's details page to see how sessions are listed
    if res["links"]:
        pg.goto(res["links"][0][1], wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
        (OUT / "nvrc_course1.txt").write_text(pg.locator("body").inner_text())
    b.close()
(OUT / "nvrc_probe2.json").write_text(json.dumps(res, indent=1))
print(json.dumps({k: v for k, v in res.items() if k != "links"}))
