"""One-off, read-only: Delta's public drop-in gym list (PerfectMind) for the next ~8 days, as text."""
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("debug"); OUT.mkdir(exist_ok=True)
URL = ("https://cityofdelta.perfectmind.com/24140/Clients/BookMe4BookingPages/Classes?"
       "calendarId=f9e93cc9-c2d9-4889-a755-d8a70d2faa42&widgetId=0da93182-93fb-4314-87bd-a8ba4ee9a4c9&embed=False")
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_selector("text=/\\d{2}:\\d{2} [ap]m - /", timeout=60000)
    for _ in range(12):
        if "Dec 6th" in pg.locator("body").inner_text() or "Dec 7th" in pg.locator("body").inner_text():
            break
        btn = pg.locator("button:has-text('Load More'), a:has-text('Load More')")
        if not btn.count():
            break
        btn.first.click()
        pg.wait_for_timeout(3000)
    (OUT / "delta_gym.txt").write_text(pg.locator("body").inner_text())
    b.close()
