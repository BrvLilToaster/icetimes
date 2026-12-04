"""One-off, read-only test of the West Vancouver reader (public activity search only; never signs in or books)."""
import os, sys, datetime as dt
os.environ["COLLECT_DEBUG"] = "debug"
sys.path.insert(0, os.path.dirname(__file__))
import collect
from playwright.sync_api import sync_playwright
today = dt.datetime.now(collect.TZ).date()
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(user_agent=collect.UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Vancouver")
    _, snap = collect.load_snapshot()
    try:
        rows, cover = collect.collect_westvan(page, snap, today)
        for r in sorted(rows, key=lambda r: (r["date"], r["start"])):
            print(r["date"], r["day"], r["start"], r["end"], r["type"], "|", r["session"], "|", r.get("ages"), "| full" if r.get("full") else "")
        print(len(rows), cover)
    except Exception as e:
        print("FAILED", repr(e))
    b.close()
