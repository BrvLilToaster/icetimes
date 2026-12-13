"""One-off probe (not part of the site): saves what Alberta schedule sources look like from GitHub's runners."""
import json, os, re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("debug/probe"); OUT.mkdir(parents=True, exist_ok=True)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {
 "cal_skatehockey": "https://www.calgary.ca/parks-rec-programs/drop-in-schedules/skating-and-hockey.html",
 "cal_erniestarr": "https://www.calgary.ca/rec-locations/arenas/ernie-starr-hours.html",
 "cal_shouldice": "https://www.calgary.ca/rec-locations/arenas/shouldice-hours.html",
 "cal_optimist": "https://www.calgary.ca/rec-locations/arenas/optimist-hours.html",
 "cal_henryviney": "https://www.calgary.ca/csps/recreation/arenas/Henry-Viney-Arena/Facility-information-and-hours-Henry-Viney-Arena.html",
 "cal_arenas": "https://www.calgary.ca/rec-locations/arenas.html",
 "edm_dropin": "https://www.edmonton.ca/activities_parks_recreation/drop-in-programs-activities",
 "oval_hockey": "https://schedules.oval.ucalgary.ca/HockeyIce.aspx",
 "oval_skating": "https://oval.ucalgary.ca/recreational-skating-running/skating",
 "oval_toonie": "https://oval.ucalgary.ca/recreational-skating-running/jayman-built-monday-night-toonie-skate",
 "strath_cal": "https://strathcona.ca/recreation-events/activities/drop-in-recreation-calendar",
 "strath_holiday": "https://www.strathcona.ca/council-county/news/holiday-hours/",
 "strath_skating": "https://www.strathcona.ca/recreation-events/activities/skating-shinny-hockey/",
 "sls_arena": "https://anc.ca.apm.activecommunities.com/slsc/calendars?onlineSiteId=0&no_scroll_top=true&defaultCalendarId=13&locationId=3&displayType=0&view=1",
 "airdrie_arenas": "https://www.airdrie.ca/arenas",
 "airdrie_santa": "https://www.airdrie.ca/santaskate",
 "stalbert_recdi": "https://activity.stalbert.ca/cosa/public/category/browse/recdi",
 "stalbert_family": "https://activity.stalbert.ca/COSA/public/booking/classes/6c578701-bc59-4cc9-aecb-528fa0b9580b",
 "okotoks_getactive": "https://www.okotoks.ca/GetActive",
 "chestermere_search": "https://www.chestermere.ca/Search?searchPhrase=public%20skating",
}
PDFS = {
 "strath_winter": "https://storagecdn.strathcona.ca/files/files/rpc-018656-winter-dropin-schedule-2027-web-revised2.pdf",
 "strath_fall": "https://storagecdn.strathcona.ca/files/files/rpc-018387-fall-dropin-schedule-2026-web.pdf",
}
def save(name, page):
    try:
        text = page.inner_text("body")
    except Exception as e:
        text = f"(no body: {e})"
    links = page.eval_on_selector_all("a[href]", "els => els.map(e => [e.innerText.trim().slice(0,120), e.href])")
    (OUT / f"{name}.txt").write_text(text[:120000], encoding="utf-8")
    (OUT / f"{name}.links.json").write_text(json.dumps([l for l in links if l[1].startswith("http")], indent=0), encoding="utf-8")
    print(f"{name}: {len(text)} chars, {len(links)} links, title={page.title()!r}")
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Edmonton")
    for name, url in PAGES.items():
        pg = ctx.new_page()
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(9000)
            save(name, pg)
        except Exception as e:
            print(f"{name}: FAILED {e}")
        pg.close()
    # Edmonton: every linked Google Doc, as text
    try:
        links = json.loads((OUT / "edm_dropin.links.json").read_text())
        for t, h in links:
            m = re.search(r"docs\.google\.com/document/d/([\w-]+)", h)
            if m:
                r = ctx.request.get(f"https://docs.google.com/document/d/{m.group(1)}/export?format=txt", timeout=45000)
                (OUT / f"edmdoc_{re.sub(r'[^A-Za-z0-9]+','_',t)[:50]}_{m.group(1)[:8]}.txt").write_text(r.text()[:60000], encoding="utf-8")
                print("edm doc", t, r.status)
    except Exception as e:
        print("edm docs FAILED", e)
    import pdfplumber, io
    for name, url in PDFS.items():
        try:
            r = ctx.request.get(url, timeout=60000)
            (OUT / f"{name}.pdf").write_bytes(r.body())
            with pdfplumber.open(io.BytesIO(r.body())) as pdf:
                txt = "\n\n=== PAGE ===\n".join((pg.extract_text() or "") for pg in pdf.pages)
            (OUT / f"{name}.txt").write_text(txt, encoding="utf-8")
            print(name, r.status, len(txt))
        except Exception as e:
            print(name, "FAILED", e)
    b.close()
