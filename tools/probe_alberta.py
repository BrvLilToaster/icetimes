"""One-off probe: saves what Edmonton-area schedule sources look like from GitHub's servers (read-only).
Run by .github/workflows/probe-alberta.yml (manual); results go to the probe-alberta branch."""
import re, sys, json
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "debug" / "alberta"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {
    "fortsask_home": "https://recreation.fortsask.ca/CFS/public",
}
BEAUMONT = ["CMDIPS", "CMKAS", "CMKNRRCDIPS", "CMKNRRCDISP", "CMDISP", "CMKNRRCDIFSP"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1600}, timezone_id="America/Edmonton")
        page = ctx.new_page()
        for code in BEAUMONT:
            u = f"https://www.clickit.beaumont.ab.ca/BEAUMONT/public/booking/classes/{code}"
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=45000); page.wait_for_timeout(3000)
                (OUT / f"bm_{code}.html").write_text(page.content(), encoding="utf-8")
                (OUT / f"bm_{code}.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
                print(f"beaumont {code}: {page.title()!r}")
            except Exception as e:
                print(f"beaumont {code}: FAILED {e}", file=sys.stderr)
        seen = set()
        todo = ["https://recreation.fortsask.ca/CFS/public"]
        n = 0
        while todo and n < 14:
            u = todo.pop(0)
            if u in seen:
                continue
            seen.add(u); n += 1
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=45000); page.wait_for_timeout(2500)
                src = page.content()
                (OUT / f"fs_{n}.html").write_text(src, encoding="utf-8")
                (OUT / f"fs_{n}.txt").write_text(u + "\n\n" + page.locator("body").inner_text(), encoding="utf-8")
                print(f"fortsask {n}: {u} title={page.title()!r}")
                for l in re.findall(r'href="(/CFS/public/(?:category/browse|booking/classes|Category/ClassList)[^"]*)"', src):
                    l = "https://recreation.fortsask.ca" + l.replace("&amp;", "&")
                    if re.search(r"drop|arena|skat|ice|shinny|puck|DI", l, re.I) and l not in seen:
                        todo.append(l)
                        print("   ->", l)
            except Exception as e:
                print(f"fortsask {u}: FAILED {e}", file=sys.stderr)
        b.close()


if __name__ == "__main__":
    main()
