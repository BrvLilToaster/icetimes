"""One-off, read-only test of the Surrey skating list as a collector source. Public pages only; never signs in or books."""
import datetime as dt, json, os, sys, traceback, collections
from pathlib import Path
os.environ["COLLECT_DEBUG"] = "debug"
sys.path.insert(0, str(Path(__file__).parent))
import collect as c
from playwright.sync_api import sync_playwright

OUT = Path("debug"); OUT.mkdir(exist_ok=True)
res = {}
today = dt.datetime.now(c.TZ).date()
src, snap = c.load_snapshot()
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(user_agent=c.UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Vancouver")
    try:
        r, cv = c.collect_pm(page, snap, today, next(s for s in c.PM_SOURCES if s["name"] == "Surrey skating"))
        res["rows"] = [f"{x['date']} {x['start']//60}:{x['start']%60:02d}-{x['end']//60}:{x['end']%60:02d} {x['rink']} | {x['type']} | {x['session']} | {x['ages']} | {x.get('spots')} {x.get('full', '')}" for x in r]
        res["cover"] = cv
    except Exception:
        res["error"] = traceback.format_exc()[-1200:]
    b.close()
(OUT / "test_sources.json").write_text(json.dumps(res, indent=1, default=str))
print(len(res.get("rows", [])), res.get("error", "")[-300:])
