"""One-off probe: saves what the Edmonton-area schedule sources look like from GitHub's servers,
so tools/collect_edmonton.py can be written against the real pages. Read-only: only loads public pages.

Run by .github/workflows/probe-alberta.yml (manual); output goes to debug/alberta/ and is kept as an artifact.
"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "debug" / "alberta"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {
    "leduc_live_arena": "https://live.leduc.ca/Leduc/public/category/browse/PUBLICSKATE",
    "leduc_arenas": "https://www.leduc.ca/community/parks-recreation/leduc-recreation-centre/arenas",
    "sprucegrove_ice": "https://www.sprucegrove.org/community/sports-recreation/public-ice-programs/",
    "strathcona_dropin": "https://strathcona.ca/recreation-events/activities/drop-in-recreation-calendar",
    "edmonton_dropin": "https://www.edmonton.ca/activities_parks_recreation/drop-in-programs-activities",
    "edmonton_mlp": "https://movelearnplay.edmonton.ca/COE/public/category/browse/ARENAFREE",
}
PDFS = {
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
