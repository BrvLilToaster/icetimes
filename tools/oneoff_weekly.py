"""One-off, read-only weekly read (Monday refresh): lists every session for the next 7 days on the
booking pages below, with the spots-left / registered text, and writes them to debug/weekly.json.
It only loads public pages: it never signs in, registers, adds to a cart or joins a waitlist."""
import datetime as dt
import json
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402

OUT = Path("debug"); OUT.mkdir(exist_ok=True)
TODAY = dt.datetime.now(ZoneInfo("America/Vancouver")).date()
END = TODAY + dt.timedelta(days=6)
PM = "https://{host}/{path}/BookMe4BookingPages/Classes?calendarId={cal}&widgetId={wid}&embed=False"
PM_LISTS = {
    "surrey_hockey": PM.format(host="cityofsurrey.perfectmind.com", path="23615/Clients", cal="7333623a-774c-4e63-aaac-b85a2cfbd17d", wid="b4059e75-9755-401f-a7b5-d7c75361420d"),
    "surrey_skating": PM.format(host="cityofsurrey.perfectmind.com", path="23615/Clients", cal="5b599b6d-d54f-43c1-b86a-e962d9bf107b", wid="b4059e75-9755-401f-a7b5-d7c75361420d"),
    "richmond": PM.format(host="richmondcity.perfectmind.com", path="23650/Clients", cal="8bd697eb-ee1e-4067-b6bb-be1901a7753d", wid="15f6af07-39c5-473e-b053-96653f77a406"),
    "minoru": PM.format(host="richmondcity.perfectmind.com", path="23650/Clients", cal="5bc32e4a-6607-47f5-8513-53b2dbc4f83e", wid="15f6af07-39c5-473e-b053-96653f77a406"),
    "delta": PM.format(host="cityofdelta.perfectmind.com", path="24140/Clients", cal="c9b7ca71-56dc-43e3-aec7-d976239a5660", wid="0da93182-93fb-4314-87bd-a8ba4ee9a4c9"),
    "portmoody": PM.format(host="cityofportmoody.perfectmind.com", path="Contacts", cal="da287199-756a-422e-8fbc-b2e5063b77f8", wid="15f6af07-39c5-473e-b053-96653f77a406"),
    "newwest_skating": PM.format(host="cityofnewwestminster.perfectmind.com", path="23693/Clients", cal="db250b43-ef6b-43c5-979e-3f3d1dab2d67", wid="f19d5162-f4c6-4835-97cf-d921891a98a4"),
}
NEWWEST_WIDGET = "https://cityofnewwestminster.perfectmind.com/23693/Clients/BookMe4?widgetId=f19d5162-f4c6-4835-97cf-d921891a98a4"
TRE = re.compile(r"^(\d{1,2}:\d{2} [ap]m) - (\d{1,2}:\d{2} [ap]m)$", re.I)
DRE = re.compile(r"^(?:Events for )?\w{3}, (\w+) (\d+)\w*, (\d{4})$")


def pm_items(page, url, label):
    if url:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("text=/\\d{1,2}:\\d{2} [ap]m - /", timeout=60000)
    count = lambda: page.locator("text=/\\d{1,2}:\\d{2} [ap]m - /").count()
    for _ in range(20):
        ds = [dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
              for l in page.locator("body").inner_text().splitlines() if (m := DRE.match(l.strip()))]
        if ds and max(ds) > END:
            break
        btn = page.locator("button:has-text('Load More'), a:has-text('Load More')")
        if not btn.count():
            break
        n0 = count(); btn.first.scroll_into_view_if_needed(); btn.first.click()
        for _ in range(20):
            page.wait_for_timeout(500)
            if count() > n0:
                break
        else:
            break
    lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
    (OUT / f"{label}.txt").write_text("\n".join(lines))
    items, cur = [], None
    for i, l in enumerate(lines):
        if (m := DRE.match(l)):
            cur = dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date(); continue
        if not ((m := TRE.match(l)) and cur) or cur < TODAY or cur > END:
            continue
        j = i - 1
        while j >= 0 and (re.match(r"^#\d+$", lines[j]) or lines[j].lower() in ("register", "waitlist", "full", "more info")):
            j -= 1
        items.append({"date": cur.isoformat(), "start": m.group(1), "end": m.group(2), "name": lines[j],
                      "where": lines[i + 1] if i + 1 < len(lines) else "",
                      "spots": next((x for x in lines[i + 1:i + 5] if re.search(r"spots? left|\bfull\b|waitlist", x, re.I)), "")})
    return items


def canlan_items(page):
    out = []
    tre = re.compile(r"^(\d{1,2}:\d{2}\s*[ap]m)\s*-\s*(\d{1,2}:\d{2}\s*[ap]m)$", re.I)
    for fac in ("1", "2", "8"):
        for k in range(7):
            d = TODAY + dt.timedelta(days=k)
            page.goto(f"https://apps.daysmartrecreation.com/dash/x/canlan/event-registration?date={d.isoformat()}&facility_ids={fac}",
                      wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector("text=/\\d+ EVENTS?/i", timeout=45000)
                page.wait_for_selector("text=/Showing all results|Registered/", timeout=8000)
            except Exception:
                pass
            page.wait_for_timeout(2000)
            lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
            for i, l in enumerate(lines):
                if not (m := tre.match(l)) or i == 0:
                    continue
                j = i - 1
                while j > 0 and re.match(r"^\$?\d+(\.\d\d)?$|^free$", lines[j], re.I):
                    j -= 1
                out.append({"facility": fac, "date": d.isoformat(), "start": m.group(1), "end": m.group(2), "name": lines[j],
                            "registered": next((x for x in lines[i + 1:i + 6] if re.search(r"\d+/\d+ Registered", x)), "")})
    return out


def main():
    res, errors = {"read_at": dt.datetime.now(ZoneInfo("America/Vancouver")).isoformat(timespec="minutes")}, {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900}, locale="en-CA", timezone_id="America/Vancouver")
        for label, url in PM_LISTS.items():
            try:
                res[label] = pm_items(page, url, label)
            except Exception as e:
                errors[label] = f"{e.__class__.__name__}: {str(e)[:160]}"
        try:   # New West drop-in hockey: open it from the arenas widget
            page.goto(NEWWEST_WIDGET, wait_until="domcontentloaded", timeout=60000)
            page.get_by_text("Drop-in Hockey", exact=True).first.click(timeout=45000)
            res["newwest_hockey"] = pm_items(page, None, "newwest_hockey")
            res["newwest_hockey_url"] = page.url
        except Exception as e:
            errors["newwest_hockey"] = f"{e.__class__.__name__}: {str(e)[:160]}"
        try:
            res["canlan"] = canlan_items(page)
        except Exception as e:
            errors["canlan"] = f"{e.__class__.__name__}: {str(e)[:160]}"
        try:   # Burnaby: where is Friday's Family Hockey & Ringette?
            page.goto("https://anc.ca.apm.activecommunities.com/burnaby/activity/search?onlineSiteId=0&activity_keyword=ringette",
                      wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(9000)
            t = page.locator("body").inner_text()
            (OUT / "burnaby_ringette.txt").write_text(t)
            res["burnaby_ringette"] = [l.strip() for l in t.splitlines() if re.search(r"ringette|rosemary|kensington|friday|fri", l, re.I)][:60]
        except Exception as e:
            errors["burnaby_ringette"] = f"{e.__class__.__name__}: {str(e)[:160]}"
        b.close()
    res["errors"] = errors
    (OUT / "weekly.json").write_text(json.dumps(res, indent=1))
    print({k: (len(v) if isinstance(v, list) else v) for k, v in res.items()})


if __name__ == "__main__":
    main()
