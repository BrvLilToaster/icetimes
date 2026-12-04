"""One-off probe: saves what the Edmonton-area schedule sources look like from GitHub's servers,
so tools/collect_edmonton.py can be written against the real pages. Read-only: only loads public pages.

Run by .github/workflows/probe-alberta.yml (manual); output goes to debug/alberta/ and is kept as an artifact.
"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "debug" / "alberta"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {} if True else {
    "leduc_live_arena": "https://live.leduc.ca/Leduc/public/category/browse/PUBLICSKATE",
    "leduc_arenas": "https://www.leduc.ca/community/parks-recreation/leduc-recreation-centre/arenas",
    "sprucegrove_ice": "https://www.sprucegrove.org/community/sports-recreation/public-ice-programs/",
    "strathcona_dropin": "https://strathcona.ca/recreation-events/activities/drop-in-recreation-calendar",
    "edmonton_dropin": "https://www.edmonton.ca/activities_parks_recreation/drop-in-programs-activities",
    "edmonton_mlp": "https://movelearnplay.edmonton.ca/COE/public/category/browse/ARENAFREE",
}
GDOCS = {  # City of Edmonton printable schedules (Google Docs) as HTML
    "edm_skate": "1KI8ZRDv1ndxhYJu9QaqRIjZRTg-Q_BA7tAKMHCnaY3Q",
    "edm_dca": "1tw7iuoTRpPQOhqzPdijCx0Q_Wax4wkheabShGVeGLK0",
    "edm_shinny": "1XDuZbUwk7HkIjsx87Wvs4wzxF5DBxEOQRPD8S93tBoI",
}
LEDUC_LIST = "https://live.leduc.ca/Leduc/public/Category/ClassList?CategoryGUID=bc7e0d80-3a19-45f6-97af-7b663b8f39f3&StartDate={d}&Participant=00000000-0000-0000-0000-000000000000"
PDFS = {} if True else {
    "leduc_pdf": "https://www.leduc.ca/wp-content/uploads/2026/08/Drop-In-Arena-Schedule.pdf",
    "strathcona_winter_pdf": "https://storagecdn.strathcona.ca/files/files/rpc-018656-winter-dropin-schedule-2027-web-revised2.pdf",
    "strathcona_fall_pdf": "https://storagecdn.strathcona.ca/files/files/rpc-018387-fall-dropin-schedule-2026-web.pdf",
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1600}, timezone_id="America/Edmonton")
        page = ctx.new_page()
        for name, url in PAGES.items():
            try:
                r = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(6000)
                (OUT / f"{name}.html").write_text(page.content(), encoding="utf-8")
                txt = page.locator("body").inner_text()
                (OUT / f"{name}.txt").write_text(txt, encoding="utf-8")
                page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
                pdfs = sorted(set(re.findall(r'href="([^"]+\.pdf[^"]*)"', page.content(), re.I)))
                print(f"{name}: HTTP {r.status if r else '?'} title={page.title()!r} text={len(txt)} chars pdf links={pdfs[:12]}")
            except Exception as e:
                print(f"{name}: FAILED {e}", file=sys.stderr)
        import datetime as dt
        for i in range(7):
            d = (dt.date.today() + dt.timedelta(days=i)).isoformat()
            try:
                page.goto(LEDUC_LIST.format(d=d), wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                (OUT / f"leduc_day_{d}.html").write_text(page.content(), encoding="utf-8")
                (OUT / f"leduc_day_{d}.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
                print(f"leduc {d}: ok")
            except Exception as e:
                print(f"leduc {d}: FAILED {e}", file=sys.stderr)
        got = []
        def on(resp):
            if "json" in resp.headers.get("content-type", ""):
                try:
                    got.append({"url": resp.url, "method": resp.request.method, "post": resp.request.post_data, "body": resp.text()[:200000]})
                except Exception as e:
                    got.append({"url": resp.url, "err": str(e)})
        page.on("response", on)
        for name, url in {"strathcona_cal": "https://strathcona.ca/RecCalendar", "strathcona_skating": "https://strathcona.ca/skating"}.items():
            try:
                page.goto(url, wait_until="networkidle", timeout=60000)
                page.wait_for_timeout(5000)
                (OUT / f"{name}.html").write_text(page.content(), encoding="utf-8")
                (OUT / f"{name}.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
                page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
                print(f"{name}: {page.url} title={page.title()!r}")
            except Exception as e:
                print(f"{name}: FAILED {e}", file=sys.stderr)
        page.remove_listener("response", on)
        import json
        (OUT / "strathcona_json.json").write_text(json.dumps(got, indent=1), encoding="utf-8")
        print(f"strathcona json responses: {len(got)}")
        for name, gid in GDOCS.items():
            try:
                r = ctx.request.get(f"https://docs.google.com/document/d/{gid}/export?format=html", timeout=45000)
                (OUT / f"{name}.html").write_bytes(r.body())
                print(f"{name}: HTTP {r.status} {len(r.body())} bytes")
            except Exception as e:
                print(f"{name}: FAILED {e}", file=sys.stderr)
        for name, url in PDFS.items():
            try:
                r = ctx.request.get(url, timeout=45000)
                (OUT / f"{name}.pdf").write_bytes(r.body())
                print(f"{name}: HTTP {r.status} {len(r.body())} bytes {r.headers.get('content-type')}")
            except Exception as e:
                print(f"{name}: FAILED {e}", file=sys.stderr)
        b.close()


if __name__ == "__main__":
    main()
