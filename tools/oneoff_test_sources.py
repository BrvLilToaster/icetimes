"""One-off, read-only test of new collector sources (North Vancouver skate list and ice courses) and a
look at why the Vancouver calendar stopped loading. Public pages only; never signs in or books."""
import datetime as dt, json, os, sys, traceback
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
    tests = [("North Vancouver", lambda: c.collect_pm(page, snap, today, next(s for s in c.PM_SOURCES if s["name"] == "North Vancouver"))),
             ("North Vancouver ice", lambda: c.collect_nvrc_ice(page, snap, today))]
    for name, fn in tests:
        try:
            r, cv = fn()
            res[name] = {"rows": [f"{x['date']} {x['start']//60}:{x['start']%60:02d}-{x['end']//60}:{x['end']%60:02d} {x['rink']} | {x['type']} | {x['session']}" for x in r], "cover": cv}
        except Exception:
            res[name] = {"error": traceback.format_exc()[-800:]}
    try:
        r, cv = c.collect_vancouver(page, snap, today)
        res["Vancouver collector"] = {"rows": [f"{x['date']} {x['start']//60}:{x['start']%60:02d} {x['rink']} | {x['type']} | {x['session']}" for x in r], "cover": cv}
    except Exception:
        res["Vancouver collector"] = {"error": traceback.format_exc()[-800:]}
    # Vancouver: what does the calendar page show from here?
    try:
        page.goto(c.VAN_CAL.format(id=24), wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(20000)
        txt = page.locator("body").inner_text()
        res["vancouver"] = {"url": page.url, "title": page.title(), "text": txt[:2500],
                            "week_buttons": page.get_by_role("button").all_inner_texts()[:40]}
        page.screenshot(path=str(OUT / "vancouver.png"))
    except Exception:
        res["vancouver"] = {"error": traceback.format_exc()[-800:]}
    b.close()
(OUT / "test_sources.json").write_text(json.dumps(res, indent=1, default=str))
print(json.dumps({k: (len(v.get("rows", [])) if "rows" in v else "see file") for k, v in res.items()}))
