"""One-off probe (not part of the site), round 2: full HTML of the sources picked for collectors."""
import io, json, re
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("debug/probe2"); OUT.mkdir(parents=True, exist_ok=True)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {
 "oval_hockey": "https://schedules.oval.ucalgary.ca/HockeyIce.aspx",
 "oval_rec": "https://schedules.oval.ucalgary.ca/RecreationalSkating.aspx",
 "stalbert_day": "https://activity.stalbert.ca/COSA/public/Category/ClassList?CategoryGUID=8dc193c3-b775-4e3a-b093-ac5f3142901b&StartDate=2026-12-19&Participant=00000000-0000-0000-0000-000000000000",
 "stalbert_day2": "https://activity.stalbert.ca/COSA/public/Category/ClassList?CategoryGUID=8dc193c3-b775-4e3a-b093-ac5f3142901b&StartDate=2026-12-23&Participant=00000000-0000-0000-0000-000000000000",
 "airdrie_pubskate": "https://www.airdrie.ca/index.cfm?serviceID=1853",
 "airdrie_link": "https://www.airdrie.ca/getLink.cfm?ID=9707",
 "okotoks_dropin": "https://www.okotoks.ca/your-community/recreation-programs/drop-schedule",
 "strath_mp": "https://www.strathcona.ca/recreation-events/recreation-centres/millennium-place/",
 "strath_skating": "https://www.strathcona.ca/recreation-events/activities/skating-shinny-hockey/",
 "sls_arena": "https://anc.ca.apm.activecommunities.com/slsc/calendars?onlineSiteId=0&no_scroll_top=true&defaultCalendarId=13&locationId=3&displayType=0&view=1",
}
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Edmonton")
    for name, url in PAGES.items():
        pg = ctx.new_page()
        try:
            resp = pg.goto(url, wait_until="domcontentloaded", timeout=60000)
            ct = (resp.headers.get("content-type", "") if resp else "")
            if "pdf" in ct:
                import pdfplumber
                body = resp.body()
                with pdfplumber.open(io.BytesIO(body)) as pdf:
                    txt = "\n=== PAGE ===\n".join((x.extract_text(layout=True) or "") for x in pdf.pages)
                (OUT / f"{name}.pdf.txt").write_text(txt, encoding="utf-8"); print(name, "pdf", len(txt), pg.url); pg.close(); continue
            pg.wait_for_timeout(10000)
            if name == "sls_arena":
                for lbl in ["Week", "List"]:
                    try:
                        pg.get_by_text(lbl, exact=True).first.click(timeout=4000); pg.wait_for_timeout(5000)
                    except Exception as e:
                        print("sls click", lbl, e)
            (OUT / f"{name}.html").write_text(pg.content()[:900000], encoding="utf-8")
            (OUT / f"{name}.txt").write_text(pg.inner_text("body")[:200000], encoding="utf-8")
            links = pg.eval_on_selector_all("a[href]", "els => els.map(e => [e.innerText.trim().slice(0,120), e.href])")
            (OUT / f"{name}.links.json").write_text(json.dumps(links), encoding="utf-8")
            print(name, pg.url, len(pg.content()))
        except Exception as e:
            # a direct download (PDF) makes goto throw; fetch it instead
            try:
                r = ctx.request.get(url, timeout=60000)
                import pdfplumber
                with pdfplumber.open(io.BytesIO(r.body())) as pdf:
                    txt = "\n=== PAGE ===\n".join((x.extract_text(layout=True) or "") for x in pdf.pages)
                (OUT / f"{name}.pdf.txt").write_text(txt, encoding="utf-8"); print(name, "pdf via request", len(txt), r.url)
            except Exception as e2:
                print(name, "FAILED", e, e2)
        pg.close()
    b.close()
