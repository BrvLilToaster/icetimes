"""Daily collector for the Calgary page (icetimes.ca/calgary): the same idea as tools/collect.py and
tools/collect_edmonton.py. It writes into tools/regions/calgary.json; tools/build_region.py then builds the page.

Read-only: it only loads public pages. It never signs in, registers, books or adds to a cart.

Source
  City of Calgary drop-in schedules (calgary.ca), which list every dated session for the next 14 days and are
  refreshed by the City every morning at 6 a.m.:
    skating.html                      public skate, 50+ leisure skate, sticks pucks & rings (incl. family)
    hockey-and-sledge-shinny.html     adult shinny (players and goalies listed separately; merged here), sledge
  Holiday schedules, closures and one-off cancellations come through automatically, because the City's list is
  the real dated schedule. The sessions go into the LIVE block; the page shows nothing past the last date the
  City has posted (valid_to), so no regular weekly time shows over a holiday unless the City lists it.

Run:  python3 tools/collect_calgary.py      (needs: pip install playwright; playwright install chromium)
      COLLECT_DEBUG=debug python3 tools/collect_calgary.py   also saves what each page looked like.
"""
import datetime as dt, json, os, re, sys, zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "tools" / "regions" / "calgary.json"
TZ = zoneinfo.ZoneInfo("America/Edmonton")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
DEBUG = Path(os.environ["COLLECT_DEBUG"]) / "calgary" if os.environ.get("COLLECT_DEBUG") else None
BASE = "https://www.calgary.ca/parks-rec-programs/drop-in-schedules/"
PAGES = ["skating.html", "hockey-and-sledge-shinny.html"]
DAYS_AHEAD = 14          # the City lists 14 days ahead

# Rink name as the City lists it (" - Ice" removed) -> (name on our page, address, lat, lon)
ARENAS = {
    "Southland (Ed Whalen Arena)": ("Ed Whalen Arena (Southland)", "2000 Southland Dr SW, Calgary", 50.9630, -114.1050),
    "Southland (Joseph Kryczka Arena)": ("Joseph Kryczka Arena (Southland)", "2000 Southland Dr SW, Calgary", 50.9630, -114.1050),
    "Jimmie Condon Arena": ("Jimmie Condon Arena", "502 Heritage Dr SW, Calgary", 50.9875, -114.0800),
    "Rose Kohn Arena": ("Rose Kohn Arena", "502 Heritage Dr SW, Calgary", 50.9875, -114.0800),
    "George Blundun Arena": ("George Blundun Arena", "5020 26 Ave SW, Calgary", 51.0305, -114.1590),
    "Optimist Arena": ("Optimist Arena", "5020 26 Ave SW, Calgary", 51.0305, -114.1590),
    "Murray Copot Arena": ("Murray Copot Arena", "6727 Centre St NW, Calgary", 51.1105, -114.0640),
    "Village Square Wally Kozak Arena": ("Village Square (Wally Kozak Arena)", "2623 56 St NE, Calgary", 51.0745, -113.9570),
    "Village Square (Wally Kozak Arena)": ("Village Square (Wally Kozak Arena)", "2623 56 St NE, Calgary", 51.0745, -113.9570),
    "Henry Viney Arena": ("Henry Viney Arena", "814 13 Ave NE, Calgary", 51.0640, -114.0460),
    "Stew Hendry Arena": ("Stew Hendry Arena", "814 13 Ave NE, Calgary", 51.0640, -114.0460),
    "Ernie Starr Arena": ("Ernie Starr Arena", "4808 14 Ave SE, Calgary", 51.0390, -113.9700),
    "Max Bell Arena": ("Max Bell Arena", "1001 Barlow Trail SE, Calgary", 51.0420, -113.9990),
    "Max Bell Centre": ("Max Bell Arena", "1001 Barlow Trail SE, Calgary", 51.0420, -113.9990),
    "Shouldice Arena": ("Shouldice Arena", "1515 Home Rd NW, Calgary", 51.0740, -114.1460),
}
ADULT = "$6.30 adult / $4.50 senior / $3.20 youth"
SKATE_BK = "Drop-in; some spots can be reserved online up to 7 days ahead"
HOCKEY_BK = "Book a player or goalie spot online up to 7 days ahead; admission paid at the door"


def kind(title):
    """City activity name -> (type, session, ages, cost, booking), or None to skip."""
    t = title.lower()
    if "shinny" in t or "hockey" in t:
        if "sledge" in t:
            return ("Drop-in Hockey", "Sledge Hockey (Shinny)", "All ages", ADULT, HOCKEY_BK)
        return ("Drop-in Hockey", "Adult Hockey (Shinny) – players & goalies", "18+", "$6.30 adult admission at the door", HOCKEY_BK)
    if "stick" in t or "puck" in t:
        fam = "family" in t
        return ("Stick & Puck", "Family Sticks, Pucks and Rings" if fam else "Sticks, Pucks and Rings", "Families" if fam else "", ADULT, SKATE_BK)
    if "50+" in t or "leisure" in t or "senior" in t:
        return ("Adult Public Skate", "50+ Leisure Skate", "50+", "$4.50 senior / $6.30 adult", SKATE_BK)
    if "skate" in t or "skating" in t:
        ages = "Families" if "family" in t else ("Youth" if "youth" in t or "teen" in t else "All ages")
        return ("Public Skate", title.strip(), ages, ADULT, SKATE_BK)
    return None


def to_min(t, ap):
    h, m = (t.split(":") + ["0"])[:2]
    return int(h) % 12 * 60 + int(m) + (720 if ap == "pm" else 0)


def span(text):
    """'12-1:30 PM', '10 AM-12 PM', '11:30 AM-1 PM', '9:30-11 AM' -> (start, end) minutes."""
    m = re.search(r"(\d{1,2}(?::\d{2})?)\s*(AM|PM)?\s*[-–]\s*(\d{1,2}(?::\d{2})?)\s*(AM|PM)", text, re.I)
    if not m:
        return None
    end_ap = m.group(4).lower()
    end = to_min(m.group(3), end_ap)
    start = to_min(m.group(1), (m.group(2) or end_ap).lower())
    if not m.group(2) and start >= end:          # '11-12:30 PM' starts in the morning
        start -= 720
    if end == 0:                                 # '10 PM-12 AM'
        end = 1440
    return (start, end) if 0 <= start < end else None


def parse_items(items, today, last, unknown):
    """items: [(href, innerText)] from the list view -> dated rows (players/goalies merged)."""
    rows = {}
    for href, text in items:
        d = re.search(r"[?&]day=(\d{4}-\d{2}-\d{2})", href or "")
        if not d:
            continue
        iso = d.group(1)
        if not (today.isoformat() <= iso <= last.isoformat()):
            continue
        lines = [l.strip() for l in (text or "").split("\n") if l.strip()]
        if len(lines) < 3:
            continue
        title = lines[0]
        sp = next((span(l) for l in lines[1:] if span(l)), None)
        loc = next((l for l in lines[1:] if l.endswith(" - Ice") or "Arena" in l or "Southland" in l), None)
        k = kind(title)
        if not (sp and loc and k):
            if title and not k:
                unknown.add(f"activity: {title}")
            continue
        loc = re.sub(r"\s+-\s+Ice$", "", loc).strip()
        a = ARENAS.get(loc)
        if not a:
            unknown.add(f"arena: {loc}")
            continue
        rink, addr = a[0], a[1]
        ty, se, ages, cost, bk = k
        notes = "Goalies book a separate goalie spot" if ty == "Drop-in Hockey" and "sledge" not in se.lower() else ""
        key = (iso, sp[0], sp[1], rink, ty, se)
        day = DAYS[dt.date.fromisoformat(iso).weekday()]
        rows[key] = {"date": iso, "day": day, "start": sp[0], "end": sp[1], "type": ty, "session": se, "rink": rink,
                     "city": "Calgary", "ages": ages, "cost": cost, "booking": bk, "notes": notes, "address": addr,
                     "priv": False, "link": ""}
    return list(rows.values())


def collect(ctx, today):
    last = today + dt.timedelta(days=DAYS_AHEAD - 1)
    items, seen_pages = [], 0
    page = ctx.new_page()
    for name in PAGES:
        for k in range(0, DAYS_AHEAD + 1, 7):
            start = today + dt.timedelta(days=k)
            url = f"{BASE}{name}?start={start.isoformat()}"
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector('a[href*="view=details"][href*="day="]', timeout=20000)
            except Exception:
                pass          # a week with nothing listed (or the last, empty week)
            got = page.eval_on_selector_all('a[href*="view=details"][href*="day="]',
                                            "els => els.map(e => [e.getAttribute('href'), e.innerText])")
            if DEBUG:
                DEBUG.mkdir(parents=True, exist_ok=True)
                (DEBUG / f"{name}_{start.isoformat()}.json").write_text(json.dumps(got, indent=1), encoding="utf-8")
            items += got
            seen_pages += 1 if got else 0
    page.close()
    unknown = set()
    rows = parse_items(items, today, last, unknown)
    if unknown:
        print(f"  Calgary: not on the page yet, skipped: {sorted(unknown)}", file=sys.stderr)
    return rows, last


def main():
    from playwright.sync_api import sync_playwright
    now = dt.datetime.now(TZ)
    today = now.date()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    old = cfg.get("live") or {"checked": "", "cover": [], "rows": []}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Edmonton")
            rows, last = collect(ctx, today)
            b.close()
        if len(rows) < 25:
            raise RuntimeError(f"only {len(rows)} sessions found (expected at least 25)")
    except Exception as e:
        keep = [r for r in old.get("rows", []) if r["date"] >= today.isoformat()]
        old["rows"] = keep
        old["cover"] = [dict(c, **{"from": max(c["from"], today.isoformat())}) for c in old.get("cover", []) if c["to"] >= today.isoformat()]
        cfg["live"] = old
        CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Calgary: FAILED ({e}); kept {len(keep)} sessions from the last good run", file=sys.stderr)
        sys.exit(1)
    # Every City rink and type is covered for the dates the City has posted: the dated list replaces the weekly pattern.
    rinks = sorted({r["rink"] for r in cfg["snapshot"]} | {r["rink"] for r in rows})
    types = ["Public Skate", "Adult Public Skate", "Stick & Puck", "Drop-in Hockey"]
    cover = [{"rink": rk, "types": types, "from": today.isoformat(), "to": last.isoformat()} for rk in rinks]
    rows.sort(key=lambda r: (r["date"], r["start"], r["rink"]))
    cfg["live"] = {"checked": now.strftime("%Y-%m-%dT%H:%M"), "cover": cover, "rows": rows}
    cfg.setdefault("valid_to", {})["Calgary"] = last.isoformat()
    cfg["checked"] = f"{MON[today.month - 1]} {today.day}, {today.year}"
    # keep coordinates for any rink the City added
    for loc, (rk, addr, lat, lon) in ARENAS.items():
        if any(r["rink"] == rk for r in rows):
            cfg["rinks"].setdefault(rk, [lat, lon])
    CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    by = {}
    for r in rows:
        by[r["type"]] = by.get(r["type"], 0) + 1
    print(f"Calgary: {len(rows)} dated sessions {today}..{last} {by}; {len(rinks)} rinks covered")


if __name__ == "__main__":
    main()
