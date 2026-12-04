"""One-off, read-only probe: find the public drop-in ice calendars for Mission and Abbotsford.
Only loads public pages and lists; never signs in, registers, books or adds to a cart."""
import json, os, re
from playwright.sync_api import sync_playwright

OUT = "debug"
os.makedirs(OUT, exist_ok=True)
PAGES = {
    "mission_widget": "https://cityofmission.perfectmind.com/23706/Clients/BookMe4?widgetId=e9bc752b-b25b-4016-9870-82f8248bce3a",
    "abby_arenas": "https://www.abbotsford.ca/Arenas",
    "abby_hours": "https://www.abbotsford.ca/prc-facilities-hours",
    "abby_pm": "https://abbotsford.perfectmind.com/23852/Clients/BookMe4",
    "mission_rec": "https://www.mission.ca/recreation-parks",
}

def grab(page, name, url, wait=6000):
    res = {"url": url}
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(wait)
        res["final"] = page.url
        res["title"] = page.title()
        res["links"] = sorted({(a.get_attribute("href") or "") + " | " + (a.inner_text() or "").strip()[:80]
                               for a in page.locator("a").all()
                               if re.search(r"perfectmind|calendarId|skat|arena|ice|drop", (a.get_attribute("href") or "") + (a.inner_text() or ""), re.I)})
        res["text"] = page.locator("body").inner_text()[:20000]
    except Exception as e:
        res["error"] = repr(e)
    json.dump(res, open(f"{OUT}/{name}.json", "w"), indent=1)
    return res

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
    for k, u in PAGES.items():
        grab(page, k, u)
    # every PerfectMind calendar the Mission and Abbotsford widgets point to: load and keep the week's text
    seen = set()
    for k in ("mission_widget", "abby_pm"):
        r = json.load(open(f"{OUT}/{k}.json"))
        for l in r.get("links", []):
            href = l.split(" | ")[0]
            m = re.search(r"calendarId=([0-9a-f-]{36})", href)
            if m and m.group(1) not in seen and len(seen) < 25:
                seen.add(m.group(1))
                url = href if href.startswith("http") else ("https://cityofmission.perfectmind.com" if k.startswith("mission") else "https://abbotsford.perfectmind.com") + href
                grab(page, f"cal_{k.split('_')[0]}_{m.group(1)[:8]}", url, 9000)
    b.close()
