"""Daily collector for the Calgary page (icetimes.ca/calgary): the same idea as tools/collect.py and
tools/collect_edmonton.py. It writes into tools/regions/calgary.json; tools/build_region.py then builds the page.

Read-only: it only loads public pages. It never signs in, registers, books or adds to a cart.

Source
  City of Calgary drop-in schedules (calgary.ca), which list every dated session for the next 14 days and are
  refreshed by the City every morning at 6 a.m.:
    skating.html                      public skate, 50+ leisure skate, sticks pucks & rings (incl. family)
    hockey-and-sledge-shinny.html     adult shinny (players and goalies listed separately; merged here), sledge
  Holiday schedules, free holiday skates, closures and one-off cancellations come through automatically, because
  the City's list is the real dated schedule. The sessions go into the LIVE block, which replaces the weekly
  pattern for every City rink up to the last date the City lists. Over the winter break (Dec 19 - Jan 4) the
  weekly pattern is switched off ("off"), so no regular time shows there unless the City lists it.

  Olympic Oval (University of Calgary): the public Recreational Skating schedule (public skating on the oval
    track, stick, puck & rings on the hockey rink), read from the schedule grid by column.
  Okotoks: the Town's arena drop-in list (skate & shinny), one page per day.
  A source that fails keeps the sessions its last good run found.

Run:  python3 tools/collect_calgary.py      (needs: pip install playwright; playwright install chromium)
      COLLECT_DEBUG=debug python3 tools/collect_calgary.py   also saves what each page looked like.
"""
import datetime as dt, json, os, re, sys, zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
CFG = ROOT / "tools" / "regions" / "calgary.json"
TZ = zoneinfo.ZoneInfo("America/Edmonton")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
DEBUG = Path(os.environ["COLLECT_DEBUG"]) / "calgary" if os.environ.get("COLLECT_DEBUG") else None
BASE = "https://www.calgary.ca/parks-rec-programs/drop-in-schedules/"
PAGES = ["skating.html", "hockey-and-sledge-shinny.html"]
DAYS_AHEAD = 14          # the City says 14 days ahead; its list often runs a few days further
MAX_AHEAD = 24           # never trust dates further out than this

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
        if "free" in title.lower():
            cost, bk = "Free", "Free drop-in"
        notes = "Goalies book a separate goalie spot" if ty == "Drop-in Hockey" and "sledge" not in se.lower() else ""
        key = (iso, sp[0], sp[1], rink, ty, se)
        day = DAYS[dt.date.fromisoformat(iso).weekday()]
        rows[key] = {"date": iso, "day": day, "start": sp[0], "end": sp[1], "type": ty, "session": se, "rink": rink,
                     "city": "Calgary", "ages": ages, "cost": cost, "booking": bk, "notes": notes, "address": addr,
                     "priv": False, "link": ""}
    return list(rows.values())


def collect(ctx, today):
    last = today + dt.timedelta(days=MAX_AHEAD)
    items, seen_pages = [], 0
    page = ctx.new_page()
    for name in PAGES:
        for k in range(0, MAX_AHEAD + 1, 7):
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
    # The list is complete only up to the last date it shows; never claim further than that.
    last = max([dt.date.fromisoformat(r["date"]) for r in rows] + [today + dt.timedelta(days=DAYS_AHEAD - 1)])
    return rows, last


# ---------- Olympic Oval (University of Calgary): public skating and stick, puck & rings ----------

OVAL_PAGE = "https://schedules.oval.ucalgary.ca/RecreationalSkating.aspx"
OVAL = ("Olympic Oval (University of Calgary)", "2500 University Dr NW, Calgary", 51.0765, -114.1345)
OVAL_DAYS = 21
OVAL_JS = """() => {
  const hdr = [...document.querySelectorAll('td, div, span')].filter(e => e.children.length === 0 &&
      /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) - [A-Z][a-z]{2} \\d{1,2}$/.test(e.textContent.trim()))
    .map(e => { const r = e.getBoundingClientRect(); return {t: e.textContent.trim(), x0: r.left, x1: r.right, y: r.top}; });
  const apts = [...document.querySelectorAll('.dxscApt')].map(e => { const r = e.getBoundingClientRect();
      return {t: e.innerText.trim(), x: (r.left + r.right) / 2, y: r.top}; });
  return {hdr, apts};
}"""


def oval_rows(data, today):
    """Appointments placed in the right day column: the header cell above them whose column contains them."""
    year_of = lambda mon: today.year + (1 if MON.index(mon) + 1 < today.month - 6 else 0)
    rows = []
    for a in data["apts"]:
        lines = [l.strip() for l in a["t"].split("\n") if l.strip()]
        if len(lines) < 2:
            continue
        name = lines[1]
        cols = [h for h in data["hdr"] if h["x0"] - 2 <= a["x"] <= h["x1"] + 2 and h["y"] <= a["y"]]
        if not cols:
            continue
        h = max(cols, key=lambda h: h["y"])
        m = re.match(r"\w{3} - (\w{3}) (\d{1,2})", h["t"])
        d = dt.date(year_of(m.group(1)), MON.index(m.group(1)) + 1, int(m.group(2)))
        sp = span(lines[0].replace("Noon", "12:00 PM").replace("Midnight", "12:00 AM"))
        if not sp or not (today <= d <= today + dt.timedelta(days=OVAL_DAYS)):
            continue
        n = name.lower()
        if "stick" in n or "puck" in n:
            ty, se, ages, cost = "Stick & Puck", "Stick, Puck & Rings (hockey rink)", "All ages", "Oval admission ($7.25 adult)"
        elif "public" in n or "skat" in n:
            mon_night = d.weekday() == 0 and sp[0] >= 17 * 60
            ty, se, ages = "Public Skate", ("Monday Night Toonie Skate (oval track)" if mon_night else "Public Skating (oval track)"), "All ages"
            cost = "$2" if mon_night else "$7.25 adult / $19.25 family"
        else:
            continue
        rows.append({"date": d.isoformat(), "day": DAYS[d.weekday()], "start": sp[0], "end": sp[1], "type": ty, "session": se,
                     "rink": OVAL[0], "city": "Calgary", "ages": ages, "cost": cost, "booking": "Drop-in; pay at the Oval front desk",
                     "bk": "ovDrop", "notes": "", "address": OVAL[1], "priv": False,
                     "link": "https://oval.ucalgary.ca/recreational-skating-running/skating"})
    return rows


def collect_oval(ctx, today):
    page = ctx.new_page()
    page.goto(OVAL_PAGE, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(6000)
    data = page.evaluate(OVAL_JS)
    if DEBUG:
        DEBUG.mkdir(parents=True, exist_ok=True)
        (DEBUG / "oval.json").write_text(json.dumps(data, indent=0), encoding="utf-8")
    page.close()
    if not data["hdr"]:
        raise RuntimeError("no day headers on the schedule")
    rows = oval_rows(data, today)
    last = max([dt.date.fromisoformat(h_date) for h_date in [r["date"] for r in rows]] + [today])
    return rows, [{"rink": OVAL[0], "types": ["Public Skate", "Stick & Puck"], "from": today.isoformat(), "to": last.isoformat()}]


# ---------- Okotoks (dated sessions from the Town's arena drop-in list) ----------

OK_BROWSE = "https://recreation.okotoks.ca/TWNOKO/public/category/browse/SKATESHINNYSCHEDULE"
OK_DAYS = 14
OK_ADM = "Okotoks Recreation Centre drop-in admission or pass"
OK_PLACES = [("pason", ("Pason Centennial Arena", "Pason Centennial Arena, Okotoks", 50.7268, -113.9760)),
             ("centennial", ("Pason Centennial Arena", "Pason Centennial Arena, Okotoks", 50.7268, -113.9760)),
             ("piper", ("Piper Arena (Okotoks Recreation Centre)", "99 Okotoks Dr, Okotoks", 50.7213, -113.9662)),
             ("viking", ("Viking Rentals Centre", "Viking Rentals Centre, Okotoks", 50.7380, -113.9550)),
             ("arena", ("Okotoks Recreation Centre", "99 Okotoks Dr, Okotoks", 50.7213, -113.9662)),
             ("rink", ("Okotoks Recreation Centre", "99 Okotoks Dr, Okotoks", 50.7213, -113.9662))]


def ok_kind(name):
    n = name.lower()
    if "shinny" in n or "hockey" in n:
        ages = "18+" if "adult" in n else ("50+" if "50" in n else ("Youth" if "youth" in n else ""))
        return "Drop-in Hockey", name, ages
    if "stick" in n:
        return "Stick & Puck", name, ""
    if "parent" in n or "tot" in n or "family" in n and "puck" in n:
        return "Family Skate", name, "Preschool with an adult"
    if "senior" in n or "50+" in n or "55+" in n or "adult" in n and "skat" in n:
        return "Adult Public Skate", name, "Adults"
    if "skat" in n:
        return "Public Skate", name, "All ages"
    return None


def collect_okotoks(ctx, cfg, today):
    import cosa
    page = ctx.new_page()
    tpl = cosa.browse_to_list(page, OK_BROWSE)
    dumpf = (lambda n, t: (DEBUG.mkdir(parents=True, exist_ok=True), (DEBUG / f"okotoks_{n}").write_text(t, encoding="utf-8"))) if DEBUG else None
    got = cosa.collect_days(page, tpl, today, OK_DAYS, dump=dumpf)
    page.close()
    rows, unknown = {}, set()
    for d, items in got.items():
        for name, a, b, loc, avail in items:
            k = ok_kind(name)
            if not k:
                continue
            place = next((p for w, p in OK_PLACES if w in f"{loc} {name}".lower()), None)
            if not place:
                unknown.add(loc)
                continue
            ty, se, ages = k
            free = "free" in name.lower()
            rows[(d, a, b, place[0], ty, se)] = {
                "date": d.isoformat(), "day": DAYS[d.weekday()], "start": a, "end": b, "type": ty, "session": se,
                "rink": place[0], "city": "Okotoks", "ages": ages, "cost": "Free" if free else OK_ADM,
                "booking": "Drop-in; check the Town's list for any spots to book", "bk": "okFree" if free else "okDrop",
                "notes": "", "address": place[1], "priv": False, "link": OK_BROWSE, **({"full": True} if avail == "full" else {})}
            cfg["rinks"].setdefault(place[0], [place[2], place[3]])
    if unknown:
        print(f"  Okotoks: locations not matched, skipped: {sorted(unknown)}", file=sys.stderr)
    out = list(rows.values())
    last = (today + dt.timedelta(days=OK_DAYS - 1)).isoformat()
    types = ["Public Skate", "Adult Public Skate", "Family Skate", "Stick & Puck", "Drop-in Hockey"]
    return out, [{"rink": rk, "types": types, "from": today.isoformat(), "to": last} for rk in sorted({r["rink"] for r in out})]


def holiday_window(today):
    """Dec 19 - Jan 4 around this winter: regular weekly times are paused; only dated sessions the City lists show."""
    y = today.year if today.month >= 7 else today.year - 1
    return [f"{y}-12-19", f"{y + 1}-01-04"]


def main():
    from playwright.sync_api import sync_playwright
    now = dt.datetime.now(TZ)
    today = now.date()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    old = cfg.get("live") or {"checked": "", "cover": [], "rows": []}
    keep_old = lambda pick: ([r for r in old.get("rows", []) if pick(r) and r["date"] >= today.isoformat()],
                             [dict(c, **{"from": max(c["from"], today.isoformat())}) for c in old.get("cover", [])
                              if pick({"rink": c["rink"], "city": None}) and c["to"] >= today.isoformat()])
    live_rows, cover, failed = [], [], []
    city_rinks = {a[0] for a in ARENAS.values()}
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Edmonton")
        # City of Calgary: every City rink and type is covered up to the last date the City lists
        try:
            rows, last = collect(ctx, today)
            if len(rows) < 25:
                raise RuntimeError(f"only {len(rows)} sessions found (expected at least 25)")
            rinks = sorted({r["rink"] for r in cfg["snapshot"] if r["city"] == "Calgary"} | {r["rink"] for r in rows})
            types = ["Public Skate", "Adult Public Skate", "Stick & Puck", "Drop-in Hockey"]
            live_rows += rows
            cover += [{"rink": rk, "types": types, "from": today.isoformat(), "to": last.isoformat()} for rk in rinks]
            for loc, (rk, addr, lat, lon) in ARENAS.items():
                if any(r["rink"] == rk for r in rows):
                    cfg["rinks"].setdefault(rk, [lat, lon])
            print(f"City of Calgary: {len(rows)} dated sessions {today}..{last}")
        except Exception as e:
            failed.append("City of Calgary")
            r_, c_ = keep_old(lambda r: r["rink"] in city_rinks)
            live_rows += r_; cover += c_
            print(f"City of Calgary: FAILED ({e}); kept {len(r_)} sessions from the last good run", file=sys.stderr)
        for name, fn, pick in [("Olympic Oval", lambda: collect_oval(ctx, today), lambda r: r["rink"] == OVAL[0]),
                               ("Okotoks", lambda: collect_okotoks(ctx, cfg, today),
                                lambda r: r.get("city") == "Okotoks" or any(r["rink"] == p_[1][0] for p_ in OK_PLACES))]:
            try:
                rows, c = fn()
                live_rows += rows; cover += c
                print(f"{name}: {len(rows)} dated sessions, {len(c)} rinks covered")
            except Exception as e:
                failed.append(name)
                r_, c_ = keep_old(pick)
                live_rows += r_; cover += c_
                print(f"{name}: FAILED ({e}); kept {len(r_)} sessions from the last good run", file=sys.stderr)
        b.close()
    if len(failed) == 3:
        print("Nothing collected; leaving the Calgary page unchanged.", file=sys.stderr)
        sys.exit(1)
    cfg["rinks"].setdefault(OVAL[0], [OVAL[2], OVAL[3]])
    live_rows.sort(key=lambda r: (r["date"], r["start"], r["rink"]))
    cfg["live"] = {"checked": now.strftime("%Y-%m-%dT%H:%M"), "cover": cover, "rows": live_rows}
    off = holiday_window(today)
    for r in cfg["snapshot"]:
        if r["city"] == "Calgary":
            r["off"] = off
    if "City of Calgary" not in failed:
        cfg["checked"] = f"{MON[today.month - 1]} {today.day}, {today.year}"
    CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote tools/regions/calgary.json: {len(live_rows)} dated sessions. Failed sources: {failed or 'none'}")


if __name__ == "__main__":
    main()
