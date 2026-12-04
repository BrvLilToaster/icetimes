"""One-off probe: saves what Edmonton-area schedule sources look like from GitHub's servers (read-only).
Run by .github/workflows/probe-alberta.yml (manual); results go to the probe-alberta branch."""
import re, sys, json
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "debug" / "alberta"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
PAGES = {
    "beaumont_dropin": "https://www.clickit.beaumont.ab.ca/BEAUMONT/public/category/browse/DROPINPROGRAM",
    "beaumont_resource": "https://www.beaumont.ab.ca/resource/drop-in-sports-schedule/",
    "fortsask_dropin": "https://www.fortsask.ca/recreation-parks/program-registrations-drop-in-classes/",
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
                page.wait_for_timeout(5000)
                src = page.content()
                (OUT / f"{name}.html").write_text(src, encoding="utf-8")
                (OUT / f"{name}.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
                links = sorted(set(re.findall(r'href="([^"]+)"', src)))
                keep = [l for l in links if re.search(r"pdf|ClassList|category/browse|schedule|skat|arena", l, re.I)]
                print(f"{name}: HTTP {r.status if r else '?'} title={page.title()!r}")
                for l in keep[:40]:
                    print("   link", l)
                # follow category / class-list links on the booking site
                if name == "beaumont_dropin":
                    for i, l in enumerate([l for l in keep if "category/browse" in l or "ClassList" in l][:12]):
                        u = l if l.startswith("http") else "https://www.clickit.beaumont.ab.ca" + l.replace("&amp;", "&")
                        page.goto(u, wait_until="domcontentloaded", timeout=45000); page.wait_for_timeout(2500)
                        (OUT / f"beaumont_sub{i}.html").write_text(page.content(), encoding="utf-8")
                        (OUT / f"beaumont_sub{i}.txt").write_text(u + "\n\n" + page.locator("body").inner_text(), encoding="utf-8")
                        print(f"   sub{i}: {u} title={page.title()!r}")
                if name in ("fortsask_dropin", "beaumont_resource"):
                    for i, l in enumerate([l for l in keep if ".pdf" in l.lower()][:6]):
                        u = l if l.startswith("http") else re.match(r"https://[^/]+", url).group(0) + l
                        rr = ctx.request.get(u.replace("&amp;", "&"), timeout=45000)
                        (OUT / f"{name}_pdf{i}.pdf").write_bytes(rr.body())
                        print(f"   pdf{i}: {u} HTTP {rr.status} {len(rr.body())} bytes")
            except Exception as e:
                print(f"{name}: FAILED {e}", file=sys.stderr)
        b.close()


if __name__ == "__main__":
    main()
