"""One-off, read-only: record the JSON the Vancouver drop-in calendar page loads (calendar list, centres, events)."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("debug"); OUT.mkdir(exist_ok=True)
URL = "https://anc.ca.apm.activecommunities.com/vancouver/calendars?onlineSiteId=0&no_scroll_top=true&defaultCalendarId=3&displayType=0&view=2&locationId=24"
got = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    def on(resp):
        if "json" in resp.headers.get("content-type", ""):
            try:
                got.append({"url": resp.url, "method": resp.request.method, "post": resp.request.post_data, "body": resp.text()[:80000]})
            except Exception as e:
                got.append({"url": resp.url, "err": str(e)})
    pg.on("response", on)
    pg.goto(URL, wait_until="networkidle", timeout=90000)
    pg.wait_for_timeout(4000)
    b.close()
(OUT / "van_discover.json").write_text(json.dumps(got, indent=1))
print(len(got), "json responses")
