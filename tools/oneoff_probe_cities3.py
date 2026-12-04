"""One-off, read-only probe #3: two weeks of the public Abbotsford (ARC, MRC) and Mission drop-in ice lists.
Only loads public lists and presses "Load More"; never signs in, registers, books or adds to a cart."""
import os
from playwright.sync_api import sync_playwright

OUT = "debug"
os.makedirs(OUT, exist_ok=True)
PM = "https://{host}/23{n}/Clients/BookMe4BookingPages/Classes?calendarId={cal}&widgetId={wid}&embed=False"
CALS = {
    "abby_arc": PM.format(host="abbotsford.perfectmind.com", n="852", cal="87abcb53-e439-4d2a-9082-f2b11d4ac7c4", wid="08e5b393-d274-4eb3-833b-b82514e6fa95"),
    "abby_mrc": PM.format(host="abbotsford.perfectmind.com", n="852", cal="994b53c6-3d75-4da9-a077-43f76a42e2a1", wid="08e5b393-d274-4eb3-833b-b82514e6fa95"),
    "mission": PM.format(host="cityofmission.perfectmind.com", n="706", cal="e60f49ff-02da-4eb1-8551-55b956cc8ed4", wid="e9bc752b-b25b-4016-9870-82f8248bce3a"),
}
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
    for k, url in CALS.items():
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector("text=/\\d{2}:\\d{2} [ap]m - /", timeout=60000)
            for _ in range(6):
                btn = page.locator("button:has-text('Load More'), a:has-text('Load More')")
                if not btn.count():
                    break
                try:
                    btn.first.click(timeout=8000); page.wait_for_timeout(3500)
                except Exception:
                    break
            open(f"{OUT}/{k}.txt", "w").write(page.locator("body").inner_text())
        except Exception as e:
            open(f"{OUT}/{k}.err", "w").write(repr(e))
    b.close()
