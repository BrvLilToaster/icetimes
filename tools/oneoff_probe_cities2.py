"""One-off, read-only probe #2: Abbotsford arena drop-in calendar, Chilliwack December skate PDFs, rate pages.
Only loads public pages and files; never signs in, registers, books or adds to a cart."""
import json, os, re
from playwright.sync_api import sync_playwright

OUT = "debug"
os.makedirs(OUT, exist_ok=True)

def grab(page, name, url, wait=8000):
    res = {"url": url}
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(wait)
        res["final"] = page.url
        res["links"] = sorted({(a.get_attribute("href") or "") + " | " + (a.inner_text() or "").strip()[:80]
                               for a in page.locator("a").all() if "calendarId" in (a.get_attribute("href") or "")})
        res["text"] = page.locator("body").inner_text()[:30000]
    except Exception as e:
        res["error"] = repr(e)
    json.dump(res, open(f"{OUT}/{name}.json", "w"), indent=1)
    return res

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
    page = ctx.new_page()
    r = grab(page, "abby_widget", "https://abbotsford.perfectmind.com/23852/Clients/BookMe4?widgetId=08e5b393-d274-4eb3-833b-b82514e6fa95")
    for i, l in enumerate(r.get("links", [])[:10]):
        href = l.split(" | ")[0]
        grab(page, f"abby_cal{i}", href if href.startswith("http") else "https://abbotsford.perfectmind.com" + href)
    grab(page, "mission_rates", "https://www.mission.ca/parks-recreation/skating-ice-sports", 4000)
    grab(page, "abby_admissions", "https://www.abbotsford.ca/admissions", 4000)
    for k, aid in (("chwk_coliseum_dec", 8708), ("chwk_sardis_dec", 8710)):
        try:
            resp = ctx.request.get(f"https://www.chilliwack.com/main/attachments/attachView.cfm?attachID={aid}", timeout=60000)
            open(f"{OUT}/{k}.pdf", "wb").write(resp.body())
        except Exception as e:
            open(f"{OUT}/{k}.err", "w").write(repr(e))
    b.close()
