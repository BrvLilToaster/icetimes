"""One-off, read-only: this week's Vancouver gym & court drop-ins from the Park Board's public drop-in calendars
(the same JSON the calendar page loads), plus a capture of what NVRC's drop-in schedule page loads."""
import json, time
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("debug"); OUT.mkdir(exist_ok=True)
BASE = "https://anc.ca.apm.activecommunities.com/vancouver"
CALS = {5: "Open Gym", 46: "Ball & Floor Hockey", 10: "Basketball", 49: "Sports: Other", 15: "Racquet", 11: "Soccer", 9: "Volleyball"}
JS = """async ([url, body]) => { const r = await fetch(url, {method: body ? 'POST' : 'GET',
  headers: {'Content-Type': 'application/json;charset=utf-8'}, body: body ? JSON.stringify(body) : undefined}); return await r.text(); }"""
res = {}
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto(f"{BASE}/calendars?onlineSiteId=0&defaultCalendarId=5&displayType=0&view=2", wait_until="networkidle", timeout=90000)
    for cid, name in CALS.items():
        f = json.loads(pg.evaluate(JS, [f"{BASE}/rest/onlinecalendar/filters?locale=en-US", {"calendar_id": cid}]))
        centers = [c["id"] for c in f["body"]["center"]]
        body = {"calendar_id": cid, "center_ids": centers, "display_all": 0, "search_start_time": "", "search_end_time": "",
                "facility_ids": [], "activity_category_ids": [], "activity_sub_category_ids": [], "activity_ids": [],
                "activity_min_age": None, "activity_max_age": None, "event_type_ids": []}
        ev = json.loads(pg.evaluate(JS, [f"{BASE}/rest/onlinecalendar/multicenter/events?locale=en-US", body]))
        for ce in ev["body"]["center_events"]:
            for e in ce["events"]:
                e.pop("description", None)
        res[cid] = {"name": name, "centers": f["body"]["center"], "events": ev["body"]["center_events"]}
        print(name, len(centers), "centres", sum(len(c["events"]) for c in ev["body"]["center_events"]), "events")
        time.sleep(2)
    (OUT / "van_gym.json").write_text(json.dumps(res, indent=0))

    got = []
    pg2 = b.new_page()
    pg2.on("response", lambda r: got.append({"url": r.url, "method": r.request.method, "post": r.request.post_data,
                                             "ct": r.headers.get("content-type", "")}) if r.request.resource_type in ("xhr", "fetch") else None)
    pg2.goto("https://www.nvrc.ca/drop-in-schedules", wait_until="networkidle", timeout=90000)
    try:
        pg2.select_option("select", label="Sports")
        pg2.wait_for_timeout(5000)
    except Exception as e:
        got.append({"err": str(e)})
    (OUT / "nvrc_capture.json").write_text(json.dumps(got, indent=1))
    (OUT / "nvrc_sports.txt").write_text(pg2.locator("main").inner_text())
    print("nvrc requests", len(got))
    b.close()
