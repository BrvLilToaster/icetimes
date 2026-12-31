"""Collector (several times a day): reads public booking lists in a headless browser and writes the real,
dated sessions into index.html (the LIVE block), so one-off changes and cancellations show.

Read-only: it only loads public pages. It never signs in, registers, adds to a cart or joins a waitlist.
Canlan is read through its normal public page (never its JSON API directly).

Sources (next 7 days each):
  PerfectMind - Surrey (hockey list), Richmond Ice Centre, Minoru, Delta (hockey & stick & puck), Port Moody,
                Abbotsford (ARC & Matsqui, all drop-in ice), Mission Leisure Centre and White Rock Centennial Arena (all drop-in ice)
  ActiveNet   - Vancouver rinks (drop-in calendars), West Vancouver Ice Arena (activity search; each drop-in is a dated activity)
  Mindbody    - Richmond Olympic Oval drop-in ice
  DaySmart    - Canlan Scotia Barn, Langley Twin Rinks and North Shore

Each source that loads correctly "covers" its rinks and types for the dates it checked; the site then
shows the dated sessions there instead of the weekly pattern. A source that fails covers nothing,
so the site falls back to the weekly pattern for it.

Run:  python3 tools/collect.py            (needs: pip install playwright; playwright install chromium)
"""
import datetime as dt, json, os, re, sys, zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
TZ = zoneinfo.ZoneInfo("America/Vancouver")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
CANLAN_DAYS = 7
DEBUG = Path(os.environ["COLLECT_DEBUG"]) if os.environ.get("COLLECT_DEBUG") else None


def dump(page, name):
    """Debug runs: keep what the page looked like (text + screenshot) so parsing can be checked."""
    if not DEBUG:
        return
    DEBUG.mkdir(parents=True, exist_ok=True)
    try:
        txt = page.locator("body").inner_text()
        (DEBUG / f"{name}.txt").write_text(txt, encoding="utf-8")
        i = max(txt.find("Showing"), 0) if name.startswith("canlan") else 0
        print(f"===== DUMP {name} =====\n" + txt[i:i + 1800].replace("\n", " ⏎ ") + "\n===== END =====")
        page.screenshot(path=str(DEBUG / f"{name}.png"), full_page=False)
    except Exception as e:
        print(f"  (debug dump {name} failed: {e})", file=sys.stderr)

SURREY_URL = ("https://cityofsurrey.perfectmind.com/23615/Clients/BookMe4BookingPages/Classes?"
              "calendarId=7333623a-774c-4e63-aaac-b85a2cfbd17d&widgetId=b4059e75-9755-401f-a7b5-d7c75361420d&embed=False")
SURREY_RINKS = [("South Surrey Arena", "South Surrey Arena"), ("Cloverdale Sport and Ice Complex", "Cloverdale Sport & Ice Complex"),
                ("Cloverdale Arena", "Cloverdale Arena"), ("North Surrey Sport and Ice Complex", "North Surrey Sport & Ice Complex"),
                ("Surrey Sport and Leisure Complex", "Surrey Sport & Leisure Complex"), ("Newton Arena", "Newton Arena")]
CANLAN = {"1": "Canlan Sports Scotia Barn", "2": "Canlan Sports Langley Twin Rinks", "8": "Canlan Ice Sports North Shore"}
ICE_TYPES = ["Public Skate", "Adult Public Skate", "Family Skate", "Youth Skate", "Stick & Puck", "Drop-in Hockey", "Figure Skating"]


def mins(t):
    m = re.match(r"(\d{1,2}):(\d{2})\s*([ap])m", t.strip().lower())
    h = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)
    return h * 60 + int(m.group(2))


def load_snapshot():
    s = INDEX.read_text(encoding="utf-8")
    return s, json.loads(re.search(r"const SNAPSHOT = (\[.*?\]);", s, re.S).group(1))


def words(x):
    w = set(re.findall(r"[a-z0-9+]+", x.lower())) - {"and", "the", "drop", "in", "&", "a"}
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in w}


AGE_MARKS = [("children", r"\bchild(ren)?\b|\bkids?\b|\b(12|11|10) ?(and|&) ?under\b|\bu1[0-2]\b"),
             ("teen", r"\b13 ?\+|\bteens?\b|\b13 ?- ?18\b"), ("youth", r"\byouth\b"),
             ("adult", r"\badults?\b|\b(18|19) ?\+"), ("senior", r"\b(50|55|60|65) ?\+|\bseniors?\b|\bolder adult"),
             ("parent-tot", r"\bparent (and|&) tot\b|\btots?\b"), ("women", r"\bwomen\b|\bfemale\b")]


def age_marks(text):
    t = (text or "").lower()
    return {k for k, rx in AGE_MARKS if re.search(rx, t)}


def age_clash(live_name, tpl):
    """True when the booking page and a saved weekly row name different age groups (e.g. Children vs 13+):
    then the saved row's name and ages must not be borrowed."""
    a, b = age_marks(live_name), age_marks(tpl.get("session", "") + " " + tpl.get("ages", ""))
    return bool(a and b and a != b)


def ages_from_name(name):
    m = re.search(r"(?:-|–|\s)\s*(children|youth|teens?|adults?|seniors?|\d+\s*\+|\d+\s*-\s*\d+\s*(?:yrs?|years?)?)\s*$", name, re.I)
    if not m:
        return ""
    a = m.group(1).strip()
    return a.capitalize() if a[0].isalpha() else a + (" women" if re.search(r"\bwomen\b", name, re.I) else "")


def best_template(snap, rink, typ, name):
    w, best, score = words(name), None, 0.0
    for r in snap:
        if r["rink"] != rink or (typ and r["type"] != typ) or age_clash(name, r):
            continue
        o = words(r["session"])
        sc = len(w & o) / max(len(w | o), 1)
        if sc > score:
            best, score = r, sc
    return best, score


def tidy(name):
    n = name.strip()
    if n.isupper():
        n = n.title().replace(" And ", " and ")
    return n


def make_row(snap, date, start, end, typ, name, rink, extra_notes=""):
    day = DAYS[date.weekday()]
    exact = next((r for r in snap if r["rink"] == rink and r["type"] == typ and r["day"] == day and r["start"] == start
                  and not age_clash(name, r)), None)
    near, score = best_template(snap, rink, typ, name)
    named = exact or (near if score >= 0.5 else None)
    base = named or near or next((r for r in snap if r["rink"] == rink), {})
    row = {k: base.get(k, "") for k in ["city", "cost", "booking", "address", "priv", "link"]}
    row["priv"] = bool(row["priv"])
    notes = (named or {}).get("notes", "")
    notes = "" if re.search(r"cancel|time change|only|runs to|\b(nov|dec|jan)\b", notes, re.I) else notes
    row.update(date=date.isoformat(), day=day, start=start, end=end, type=typ,
               session=named["session"] if named else tidy(name), ages=(named or {}).get("ages") or ages_from_name(name),
               rink=rink, notes="; ".join(x for x in [notes, extra_notes] if x))
    return row


# ---------------------------------------------------------------- PerfectMind (Surrey, Richmond, Delta, Port Moody)
PM = "https://{host}/{path}/BookMe4BookingPages/Classes?calendarId={cal}&widgetId={wid}&embed=False"
PM_SOURCES = [
    {"name": "Surrey hockey", "url": PM.format(host="cityofsurrey.perfectmind.com", path="23615/Clients", cal="7333623a-774c-4e63-aaac-b85a2cfbd17d", wid="b4059e75-9755-401f-a7b5-d7c75361420d"),
     "rinks": SURREY_RINKS, "types": ["Stick & Puck", "Drop-in Hockey"]},
    # Surrey's "Drop In Skating" list: figure skating (Children / Youth / Adult) and adult skates; family and
    # everyone-welcome skates when Surrey lists them (otherwise those stay on the weekly pattern)
    {"name": "Surrey skating", "url": PM.format(host="cityofsurrey.perfectmind.com", path="23615/Clients", cal="5b599b6d-d54f-43c1-b86a-e962d9bf107b", wid="b4059e75-9755-401f-a7b5-d7c75361420d"),
     "rinks": SURREY_RINKS, "types": ["Figure Skating", "Adult Public Skate", "Public Skate", "Family Skate", "Youth Skate"], "cover_seen": True},
    {"name": "Richmond Ice Centre", "url": PM.format(host="richmondcity.perfectmind.com", path="23650/Clients", cal="8bd697eb-ee1e-4067-b6bb-be1901a7753d", wid="15f6af07-39c5-473e-b053-96653f77a406"),
     "rinks": [("", "Richmond Ice Centre")], "types": ["Stick & Puck", "Drop-in Hockey", "Figure Skating"]},
    {"name": "Minoru", "url": PM.format(host="richmondcity.perfectmind.com", path="23650/Clients", cal="5bc32e4a-6607-47f5-8513-53b2dbc4f83e", wid="15f6af07-39c5-473e-b053-96653f77a406"),
     "rinks": [("", "Minoru Arenas")], "types": ["Stick & Puck", "Figure Skating"]},
    {"name": "Delta", "url": PM.format(host="cityofdelta.perfectmind.com", path="24140/Clients", cal="c9b7ca71-56dc-43e3-aec7-d976239a5660", wid="0da93182-93fb-4314-87bd-a8ba4ee9a4c9"),
     "rinks": [("Ladner", "Ladner Leisure Centre"), ("North Delta", "North Delta Recreation Centre"), ("South Delta", "South Delta Recreation Centre"), ("Sungod", "Sungod Recreation Centre")],
     "types": ICE_TYPES},
    {"name": "Port Moody", "url": PM.format(host="cityofportmoody.perfectmind.com", path="Contacts", cal="da287199-756a-422e-8fbc-b2e5063b77f8", wid="15f6af07-39c5-473e-b053-96653f77a406"),
     "rinks": [("", "Port Moody Recreation Complex")], "types": ["Stick & Puck", "Drop-in Hockey"]},
    {"name": "Abbotsford ARC", "url": PM.format(host="abbotsford.perfectmind.com", path="23852/Clients", cal="87abcb53-e439-4d2a-9082-f2b11d4ac7c4", wid="08e5b393-d274-4eb3-833b-b82514e6fa95"),
     "rinks": [("Abbotsford Recreation Centre", "Abbotsford Recreation Centre")], "types": ICE_TYPES},
    {"name": "Abbotsford MRC", "url": PM.format(host="abbotsford.perfectmind.com", path="23852/Clients", cal="994b53c6-3d75-4da9-a077-43f76a42e2a1", wid="08e5b393-d274-4eb3-833b-b82514e6fa95"),
     "rinks": [("Matsqui Recreation Centre", "Matsqui Recreation Centre")], "types": ICE_TYPES},
    {"name": "Mission", "url": PM.format(host="cityofmission.perfectmind.com", path="23706/Clients", cal="e60f49ff-02da-4eb1-8551-55b956cc8ed4", wid="e9bc752b-b25b-4016-9870-82f8248bce3a"),
     "rinks": [("Mission Leisure Centre", "Mission Leisure Centre")], "types": ICE_TYPES},
    {"name": "White Rock", "url": PM.format(host="cityofwhiterock.perfectmind.com", path="23697/Clients", cal="7675472b-98d5-4a9e-ab16-3e271e85ecae", wid="15f6af07-39c5-473e-b053-96653f77a406"),
     "rinks": [("Centennial Park", "Centennial Arena")], "types": ICE_TYPES},
    # New West: the skating list only (its stick & puck / hockey sessions aren't reliably listed, so those stay on the weekly pattern)
    {"name": "New Westminster", "url": PM.format(host="cityofnewwestminster.perfectmind.com", path="23693/Clients", cal="db250b43-ef6b-43c5-979e-3f3d1dab2d67", wid="f19d5162-f4c6-4835-97cf-d921891a98a4"),
     "rinks": [("Moody Park Arena", "Moody Park Arena"), ("Queen's Park Arena", "Queen's Park Arena")],
     "types": ["Public Skate", "Adult Public Skate", "Family Skate", "Youth Skate", "Figure Skating"]},
    # Township of Langley: one "Skating" list for both arenas (public skates and stick & puck)
    {"name": "Langley Township", "url": "https://tol.perfectmind.com/23784/Clients/BookMe4BookingPages/Classes?calendarId=cf49c042-3bfa-4624-bcc9-2151e004d44a&widgetId=451eddfc-7548-4169-9d2b-35bd9ef50af6&embed=False&singleCalendarWidget=true",
     "rinks": [("Aldergrove Community Centre", "Aldergrove Community Centre"), ("George Preston", "George Preston Recreation Centre")], "types": ICE_TYPES},
    # North Vancouver (NVRC): the "Skate Schedules" list, Harry Jerome and Karen Magnussen
    {"name": "North Vancouver", "url": PM.format(host="nvrc.perfectmind.com", path="23734/Clients", cal="9290cb7e-d450-4972-b327-b89aa12b2a69", wid="a28b2c65-61af-407f-80d1-eaa58f30a94a"),
     "rinks": [("Harry Jerome", "Harry Jerome Rec Centre"), ("Karen Magnussen", "Karen Magnussen Rec Centre")],
     "types": ["Public Skate", "Adult Public Skate", "Family Skate", "Youth Skate"]},
]


def clean_name(raw):
    n = re.sub(r"\s+#\d+$", "", raw.strip())
    n = re.sub(r"^(Drop[- ]In|Registered Visit)\s*[-:]?\s*", "", n, flags=re.I)
    n = re.sub(r"\s*\((Player|Skater)\)", "", n, flags=re.I)
    n = re.sub(r"\s+\d{1,2}(:\d{2})?\s*(-\s*\d{1,2}(:\d{2})?)?\s*[ap]m\s+(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$", "", n, flags=re.I)
    # NVRC style: "Family Skate New Harry Jerome Monday 11:45am-1:15pm"
    n = re.sub(r"\s+(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\s+[\d:]+\s*[ap]?m?\s*-\s*[\d:]+\s*[ap]m$", "", n, flags=re.I)
    n = re.sub(r"\s+(New\s+)?(Harry Jerome|Karen Magnussen)$", "", n, flags=re.I)
    return re.sub(r"\s+-\s+", " ", n).strip()


def kind_of(name):
    n = name.lower()
    if re.search(r"goalie|camp|clinic|lesson|program", n):
        return None
    if "stick" in n or "ring" in n and "puck" in n:
        return "Stick & Puck"
    if "figure" in n or "freestyle" in n:
        return "Figure Skating"
    if "hockey" in n or "shinny" in n:
        return "Drop-in Hockey"
    if "skat" in n:
        return "Family Skate" if re.search(r"family|parent|\btots?\b|preschool", n) else "Youth Skate" if "youth" in n else \
               "Adult Public Skate" if re.search(r"adult|55\+|senior|toonie", n) else "Public Skate"
    return None


def pm_rink(loc, rinks):
    for prefix, rink in rinks:
        if loc.lower().startswith(prefix.lower()):
            return rink
    return None


def collect_pm(page, snap, today, src):
    end_day = today + dt.timedelta(days=6)
    page.goto(src["url"], wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_selector("text=/\\d{2}:\\d{2} [ap]m - /", timeout=60000)
    finally:
        dump(page, "pm_" + src["name"].split()[0].lower())
    tre = re.compile(r"^(\d{1,2}:\d{2} [ap]m) - (\d{1,2}:\d{2} [ap]m)$", re.I)
    dre = re.compile(r"^(?:Events for )?\w{3}, (\w+) (\d+)\w*, (\d{4})$")
    count = lambda: page.locator("text=/\\d{2}:\\d{2} [ap]m - /").count()

    def last_date():
        ds = [dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
              for l in page.locator("body").inner_text().splitlines() if (m := dre.match(l.strip()))]
        return max(ds) if ds else None
    exhausted = False
    for _ in range(15):                       # "Load More" until the list reaches a full week
        ld = last_date()
        if ld and ld > end_day:
            break
        btn = page.locator("button:has-text('Load More'), a:has-text('Load More')")
        if not btn.count():
            exhausted = True
            break
        n0 = count()
        btn.first.scroll_into_view_if_needed()
        btn.first.click()
        for _ in range(20):                   # wait until more sessions appear
            page.wait_for_timeout(500)
            if count() > n0:
                break
        else:
            exhausted = True
            break
    lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
    rows, cur, last = [], None, None
    for i, l in enumerate(lines):
        m = dre.match(l)
        if m:
            cur = last = dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
            continue
        m = tre.match(l)
        if not (m and cur) or cur < today or cur > end_day:
            continue
        j = i - 1
        while j >= 0 and (re.match(r"^#\d+$", lines[j]) or lines[j].lower() in ("register", "waitlist", "full")):
            j -= 1
        rink = pm_rink(lines[i + 1], src["rinks"]) if i + 1 < len(lines) else None
        if not rink:
            continue
        name = clean_name(lines[j])
        if not kind_of(name):           # goalies, camps, anything that isn't open ice
            continue
        k = kind_of(name)
        mt = match_type(snap, rink, name)
        # "Figure Skating Youth" is not a youth skate, and "Drop In Skating - Adult" is not figure skating
        typ = k if k == "Figure Skating" or (mt == "Figure Skating" and "figure" not in name.lower()) else (mt or k)
        if typ not in src["types"]:
            continue
        spots = next((x for x in lines[i + 2:i + 5] if re.search(r"spots? left|full", x, re.I)), "")
        r = make_row(snap, cur, mins(m.group(1)), mins(m.group(2)), typ, name, rink)
        if re.search(r"\bfull\b", spots, re.I):
            r["full"] = True
        sm = re.search(r"(\d+)\s+spots?\s+left", spots, re.I)
        if sm:
            r["spots"] = int(sm.group(1))
        rows.append(r)
    if not last:
        raise RuntimeError("no dates found")
    upto = end_day if (exhausted or last > end_day) else last - dt.timedelta(days=1)
    if not rows or upto < today:
        raise RuntimeError(f"{len(rows)} sessions parsed, list reaches {last}; not trusting it")
    types = src["types"]
    if src.get("cover_seen"):   # a list that carries only some of these types: vouch only for the ones it showed
        types = [t for t in types if any(r["type"] == t for r in rows)]
    cover = [{"rink": rk, "types": types, "from": today.isoformat(), "to": min(upto, end_day).isoformat()}
             for rk in sorted({rk for _, rk in src["rinks"]})]
    return rows, cover


def match_type(snap, rink, name):
    """Use our own name for a session when it clearly is one we already list at this rink."""
    words = lambda x: set(re.findall(r"[a-z0-9+]+", x.lower())) - {"and", "the", "drop", "in", "&"}
    w = words(name)
    best, score = None, 0.0
    for r in snap:
        if r["rink"] != rink:
            continue
        o = words(r["session"])
        sc = len(w & o) / max(len(w | o), 1)
        if sc > score:
            best, score = r, sc
    return best["type"] if best and score >= 0.6 else None


# ---------------------------------------------------------------- Richmond Olympic Oval (Mindbody widget)
OVAL_URL = "https://richmondoval.ca/drop_ins/drop-in-ice/"


def collect_oval(page, snap, today):
    page.goto(OVAL_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4000)
    srcs = page.eval_on_selector_all("iframe", "els => els.map(e => e.src || '')")
    if DEBUG:
        print("  Oval iframes:", srcs)
    idx = next((i for i, u in enumerate(srcs) if re.search(r"mindbody|brandedweb|healcode|widgets", u, re.I)), 0)
    fr = page.frame_locator("iframe").nth(idx)
    fr.locator("text=Find a Class").wait_for(timeout=60000)
    fr.get_by_role("button", name=re.compile(r"^Today \d+$")).first.wait_for(timeout=45000)
    rows, seen = [], 0
    for k in range(7):
        d = today + dt.timedelta(days=k)
        lbl = "Today" if k == 0 else d.strftime("%a")
        btn = fr.get_by_role("button", name=re.compile(rf"^{lbl} {d.day}$"))
        if DEBUG and k == 0:
            print("  Oval day buttons:", fr.locator("button").all_inner_texts()[:20])
        if not btn.count():
            nxt = fr.get_by_role("button", name="Next")
            if nxt.count():
                nxt.first.click(); page.wait_for_timeout(1500)
                btn = fr.get_by_role("button", name=re.compile(rf"^{lbl} {d.day}$"))
        if not btn.count():
            break
        btn.first.click()
        fr.locator(f"text=/{d.strftime('%A')}, {d.strftime('%b')} {d.day}/").first.wait_for(timeout=20000)
        page.wait_for_timeout(1500)
        text = fr.locator("body").inner_text()
        if k == 1:
            if DEBUG:
                print("===== DUMP oval =====\n" + text[:1500].replace("\n", " ⏎ ") + "\n===== END =====")
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        # The widget can list several days under day headings ("Monday, Dec 7"); keep only the chosen day's block,
        # otherwise the same weekly session gets counted once for every day it runs.
        head = re.compile(r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), [A-Z][a-z]{2} \d{1,2}\b")
        want = f"{d.strftime('%A')}, {d.strftime('%b')} {d.day}"
        starts = [i for i, l in enumerate(lines) if l.startswith(want) and head.match(l)]
        if starts:
            a = starts[0]
            b = next((i for i in range(a + 1, len(lines)) if head.match(lines[i]) and not lines[i].startswith(want)), len(lines))
            lines = lines[a:b]
        day_seen = set()
        for i, l in enumerate(lines):
            m = re.match(r"^(\d{1,2}:\d{2}\s*[AP]M)$", l)
            if not m or i + 2 >= len(lines):
                continue
            dur = re.match(r"^(\d+) min$", lines[i + 1])
            name = lines[i + 2] if dur else lines[i + 1]
            typ = kind_of(name)
            if typ not in ("Stick & Puck", "Public Skate") or not dur:
                continue
            st = mins(m.group(1))
            if (st, dur.group(1), name) in day_seen:
                continue
            day_seen.add((st, dur.group(1), name))
            r = make_row(snap, d, st, st + int(dur.group(1)), typ, name, "Richmond Olympic Oval")
            r["notes"] = re.sub(r"\.?\s*Times vary week to week", "", r["notes"])
            rows.append(r)
        seen = k + 1
    if seen < 7:
        raise RuntimeError(f"only {seen} days read")
    return rows, [{"rink": "Richmond Olympic Oval", "types": ["Stick & Puck", "Public Skate"], "from": today.isoformat(),
                   "to": (today + dt.timedelta(days=6)).isoformat()}]


# ---------------------------------------------------------------- Canlan
def canlan_type(name):
    n = name.lower()
    if "goalie" in n:
        return None
    if "stick" in n:
        return "Stick & Puck"
    if "figure" in n or "freestyle" in n:
        return "Figure Skating"
    if "hockey" in n or "shinny" in n or "pick" in n:
        return "Drop-in Hockey"
    if "skat" in n:
        return "Family Skate" if "family" in n else "Public Skate"
    return None


def collect_canlan(page, snap, today):
    rows, cover = [], []
    tre = re.compile(r"^(\d{1,2}:\d{2}\s*[ap]m)\s*-\s*(\d{1,2}:\d{2}\s*[ap]m)$", re.I)
    for fac, rink in CANLAN.items():
        ok_days = []
        for k in range(CANLAN_DAYS):
            d = today + dt.timedelta(days=k)
            url = f"https://apps.daysmartrecreation.com/dash/x/canlan/event-registration?date={d.isoformat()}&facility_ids={fac}"
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_selector("text=/\\d+ EVENTS?/i", timeout=45000)
                try:
                    page.wait_for_selector("text=/Showing all results|Registered/", timeout=8000)
                except Exception:
                    pass
                page.wait_for_timeout(1500)
                if page.locator("text=Loading...").count() and page.locator("text=Loading...").first.is_visible():
                    page.wait_for_timeout(4000)
                text = page.locator("body").inner_text()
                if k in (2, 3):
                    dump(page, f"canlan_{fac}_{d.isoformat()}")
            except Exception as e:
                print(f"  Canlan {rink} {d}: {e.__class__.__name__}", file=sys.stderr)
                continue
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            if "Showing all results" not in text and not re.search(r"no (events|results)", text, re.I):
                # an empty day shows no list; make sure the selected day's tile really says 0
                pass
            for i, l in enumerate(lines):
                m = tre.match(l)
                if not m or i == 0:
                    continue
                j = i - 1
                while j > 0 and re.match(r"^\$?\d+(\.\d\d)?$|^free$", lines[j], re.I):
                    j -= 1
                name = lines[j]
                typ = canlan_type(name) if kind_of(name) else None
                if not typ:
                    continue
                reg = next((x for x in lines[i + 1:i + 6] if re.search(r"\d+/\d+ Registered", x)), "")
                r = make_row(snap, d, mins(m.group(1)), mins(m.group(2)), typ, name, rink)
                # the card's own name, price and ages win over the weekly template (a "Family Stick & Puck" in an
                # adult slot must not read "Adult Stick & Puck, 16+, $15")
                r["session"] = tidy(name)
                price = next((x for x in lines[j + 1:i] if re.match(r"^\$\d+(\.\d\d)?$", x)), None)
                if price:
                    r["cost"] = re.sub(r"\.00$", "", price)
                elif any(re.match(r"^free$", x, re.I) for x in lines[j + 1:i]):
                    r["cost"] = "Free"
                ag = next((re.match(r"^Ages\s+(\d+)\s*-\s*(\d+)$", x, re.I) for x in lines[i + 1:i + 6] if re.match(r"^Ages\s+\d+\s*-\s*\d+$", x, re.I)), None)
                if ag:
                    lo, hi = int(ag.group(1)), int(ag.group(2))
                    r["ages"] = ("All ages" if lo <= 3 else f"{lo}+") if hi >= 99 else f"{lo}-{hi}"
                elif not re.search(r"adult|teen|youth|kid|junior|senior|\d", name, re.I):
                    r["ages"] = ""   # no age line and none in the name: don't borrow one from another session
                mm = re.search(r"(\d+)/(\d+) Registered", reg)
                if mm:
                    r["_reg"], r["_cap"] = int(mm.group(1)), int(mm.group(2))
                if mm and int(mm.group(1)) >= int(mm.group(2)):
                    r["full"] = True
                elif mm:
                    r["spots"] = int(mm.group(2)) - int(mm.group(1))
                rows.append(r)
            ok_days.append(d)
        # cover only the unbroken run of days that loaded, starting today, and only if something was found
        if not any(r["rink"] == rink for r in rows):
            print(f"  Canlan {rink}: no sessions recognised in {len(ok_days)} days; not covering it", file=sys.stderr)
            continue
        run = 0
        while run < len(ok_days) and ok_days[run] == today + dt.timedelta(days=run):
            run += 1
        if run:
            # privOnly: the list only has Canlan's own sessions, so city-run sessions at the same rink (NVRC at North Shore) stay on the weekly pattern
            cover.append({"rink": rink, "types": ICE_TYPES, "from": today.isoformat(), "to": (today + dt.timedelta(days=run - 1)).isoformat(),
                          "privOnly": True})
        print(f"  Canlan {rink}: {run}/{CANLAN_DAYS} days read")
    return rows, cover


# ---------------------------------------------------------------- Vancouver (ActiveNet drop-in calendar, public week view)
VAN_CAL = ("https://anc.ca.apm.activecommunities.com/vancouver/calendars?onlineSiteId=0&no_scroll_top=true"
           "&defaultCalendarId=3&displayType=0&view=2&locationId={id}")
VAN_CENTRE = {"Britannia Rink": 24, "Hillcrest Rink": 22, "Kerrisdale Cyclone Taylor Arena": 23, "Killarney Rink": 25,
              "Kitsilano Rink": 26, "Sunset Rink": 27, "Trout Lake Rink": 28, "West End Rink": 9}
VAN_EVENT = re.compile(r"^Center (.+?) ([A-Z][a-z]{2} \d{1,2}, \d{4}) (\d{1,2}:\d{2} [AP]M) - (\d{1,2}:\d{2} [AP]M) Activity (.+?)(?: \1)?$")


def van_name(raw):
    n = raw.strip().strip("|").strip()
    parts = [x.strip() for x in n.split(" - ")]
    if len(parts) >= 3 and re.search(r"(day)\s+\d", parts[-1], re.I):
        n = " - ".join(parts[1:-1])
    elif len(parts) == 2 and re.search(r"arena|rink", parts[0], re.I):
        n = parts[1]
    n = re.sub(r"\s*-?\s*\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s+\d{1,2}(:\d{2})?\s*[ap]m$", "", n.strip("|").strip(), flags=re.I)
    return n.replace("Women+Gender", "Women + Gender").strip()


def van_type(name):
    n = name.lower()
    if re.search(r"goalie|camp|clinic|program|private|rental", n):
        return None
    if "stick" in n or "ring" in n and "puck" in n:
        return "Stick & Puck"
    if "figure" in n:
        return "Figure Skating"
    if "hockey" in n:
        return "Drop-in Hockey"
    if re.search(r"parent|preschool", n):
        return "Family Skate"
    if "skat" in n:
        return "Family Skate" if "family" in n else \
               "Adult Public Skate" if re.search(r"adult|50 and better|senior", n) else "Public Skate"
    return None


def collect_vancouver(page, snap, today):
    rows, cover, last = [], [], today + dt.timedelta(days=6)
    for rink, cid in VAN_CENTRE.items():
        try:
            page.goto(VAN_CAL.format(id=cid), wait_until="domcontentloaded", timeout=60000)
            labels, weeks = [], 0
            while True:
                # the week label ("Dec 20 - 26, 2026"); only a visible one counts (the page also keeps hidden copies)
                wk, texts = None, []
                for _ in range(40):
                    page.wait_for_timeout(1500)
                    texts = [t.strip() for t in page.get_by_role("button").all_inner_texts() if t]
                    wk = next((t for t in texts if re.match(r"^[A-Z][a-z]{2} \d{1,2}(, \d{4})? - ", t)), None)
                    if wk:
                        break
                if not wk:
                    raise RuntimeError(f"no week label; buttons: {texts[:25]}")
                try:
                    page.wait_for_selector('[role="gridcell"] [aria-label^="Center "]', timeout=20000)
                except Exception:
                    pass
                page.wait_for_timeout(1500)
                got = page.eval_on_selector_all('[role="gridcell"] [aria-label^="Center "]', "els => els.map(e => e.getAttribute('aria-label'))")
                if DEBUG and not got:
                    dump(page, f"vancouver_{cid}_{weeks}")
                labels += got
                weeks += 1
                dates = [dt.datetime.strptime(m.group(2), "%b %d, %Y").date() for m in map(VAN_EVENT.match, labels) if m]
                if weeks >= 2 or (dates and max(dates) >= last) or today.weekday() == 6:
                    break
                page.get_by_role("button", name="next Week").click()
                page.wait_for_function("w => !document.body.innerText.includes(w)", arg=wk, timeout=30000)
            if weeks < 2 and today.weekday() != 6:
                raise RuntimeError("next week not read")
        except Exception as e:
            print(f"  Vancouver {rink}: {e.__class__.__name__} {str(e)[:120]}", file=sys.stderr)
            continue
        found, seen = 0, set()
        for lab in labels:
            m = VAN_EVENT.match(lab)
            if not m:
                if DEBUG:
                    print("   unparsed:", lab[:160])
                continue
            d = dt.datetime.strptime(m.group(2), "%b %d, %Y").date()
            if not today <= d <= last:
                continue
            name = van_name(m.group(5))
            typ = van_type(name)
            key = (d, m.group(3), name)
            if DEBUG and not typ:
                print(f"   skipped {d} {m.group(3)} {name}")
            if not typ or key in seen:
                continue
            seen.add(key)
            rows.append(make_row(snap, d, mins(m.group(3)), mins(m.group(4)), typ, name, rink))
            found += 1
        if not found:
            print(f"  Vancouver {rink}: nothing recognised; not covering it", file=sys.stderr)
            continue
        cover.append({"rink": rink, "types": ICE_TYPES, "from": today.isoformat(), "to": last.isoformat()})
    return rows, cover


# ---------------------------------------------------------------- North Vancouver ice (NVRC "Ice Arena" course list)
NVRC_ICE = ("https://nvrc.perfectmind.com/23734/Clients/BookMe4BookingPages/BookingCoursesPage?"
            "calendarId=a1213731-2476-4eb7-9546-31627d57fd70&widgetId=a28b2c65-61af-407f-80d1-eaa58f30a94a&embed=False")
NVRC_RINKS = [("Harry Jerome", "Harry Jerome Rec Centre"), ("Karen Magnussen", "Karen Magnussen Rec Centre")]
NVRC_ICE_TYPES = ["Stick & Puck", "Drop-in Hockey", "Figure Skating"]


def collect_nvrc_ice(page, snap, today):
    """Stick & puck, drop-in hockey and figure skating at Harry Jerome and Karen Magnussen. The page lists
    each session as a "course" (name, date or date range, weekdays, time, location) under expandable activities."""
    end_day = today + dt.timedelta(days=6)
    page.goto(NVRC_ICE, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_function("() => /\\b(Show|Hide)\\b/.test(document.body.innerText)", timeout=60000)
    page.wait_for_timeout(2000)
    for _ in range(12):                       # expand every activity ("Show" turns into "Hide")
        btn = page.get_by_text("Show", exact=True)
        if not btn.count():
            break
        btn.first.click(timeout=15000)
        page.wait_for_timeout(2500)
    if page.get_by_text("Show", exact=True).count():
        raise RuntimeError("could not open every activity")
    dump(page, "nvrc_ice")
    lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
    tre = re.compile(r"^(\d{1,2}:\d{2} [ap]m) - (\d{1,2}:\d{2} [ap]m)$", re.I)
    dre = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2})(?:\s*-\s*(\d{1,2})/(\d{1,2})/(\d{2}))?$")
    dows = {d.lower(): i for i, d in enumerate(DAYS)}
    rows, seen = [], set()
    for i, l in enumerate(lines):
        m = tre.match(l)
        if not m or i + 1 >= len(lines):
            continue
        rink = pm_rink(lines[i + 1], NVRC_RINKS)
        if not rink:
            continue
        back = lines[max(0, i - 8):i]          # name, dates, (N Sessions), weekdays / Once, Age
        k = next((j for j in range(len(back) - 1, -1, -1) if dre.match(back[j])), None)
        if k is None or k == 0:
            continue
        name = clean_name(back[k - 1])
        dm = dre.match(back[k])
        d0 = dt.date(2000 + int(dm.group(3)), int(dm.group(1)), int(dm.group(2)))
        d1 = dt.date(2000 + int(dm.group(6)), int(dm.group(4)), int(dm.group(5))) if dm.group(4) else d0
        wd = {dows[w[:3].lower()] for x in back[k + 1:] for w in re.findall(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*", x)}
        typ = kind_of(name)
        if typ == "Stick & Puck" or "ringette" in name.lower():
            typ = "Stick & Puck"
        if typ not in NVRC_ICE_TYPES:
            continue
        typ = match_type(snap, rink, name) or typ
        d = max(d0, today)
        while d <= min(d1, end_day):
            if d0 == d1 or not wd or d.weekday() in wd:
                key = (d, m.group(1), rink, name)
                if key not in seen:
                    seen.add(key)
                    rows.append(make_row(snap, d, mins(m.group(1)), mins(m.group(2)), typ, name, rink))
            d += dt.timedelta(days=1)
    if not any(x for x in lines if dre.match(x)) and not any("no available classes" in x.lower() for x in lines):
        raise RuntimeError("no course dates found; not trusting it")
    cover = [{"rink": rk, "types": NVRC_ICE_TYPES, "from": today.isoformat(), "to": end_day.isoformat()} for _, rk in NVRC_RINKS]
    return rows, cover


# ---------------------------------------------------------------- sign-up counts -> data/busy_log.csv (tools/build_busy.py)
BUSY_LOG = ROOT / "data" / "busy_log.csv"
BUSY_FIELDS = ["date", "day", "start", "rink", "type", "spots_left", "registered", "capacity", "mins_before", "source"]


def log_readings(rows, now):
    """Saves the spots-left counts this run saw. Kept small: readings within 4 hours of the start (what the
    labels use), sessions already full, and the first reading of each session (shows its capacity)."""
    import csv
    seen = set()
    if BUSY_LOG.exists():
        with BUSY_LOG.open(encoding="utf-8") as f:
            seen = {(r["date"], r["start"], r["rink"], r["type"]) for r in csv.DictReader(f)}
    new = []
    naive = now.replace(tzinfo=None)
    for r in rows:
        spots, full = r.get("spots"), r.get("full")
        if spots is None and not full:
            continue
        if spots is not None and spots >= 100:       # placeholder counts on walk-in skates
            continue
        start = dt.datetime.fromisoformat(r["date"]) + dt.timedelta(minutes=r["start"])
        mb = int((start - naive).total_seconds() // 60)
        key = (r["date"], str(r["start"]), r["rink"], r["type"])
        if mb < 0 or not (mb <= 240 or full or key not in seen):
            continue
        seen.add(key)
        reg, cap = r.get("_reg"), r.get("_cap")
        new.append({"date": r["date"], "day": r["day"], "start": r["start"], "rink": r["rink"], "type": r["type"],
                    "spots_left": "" if reg is not None else (0 if full else spots),
                    "registered": "" if reg is None else reg, "capacity": "" if cap is None else cap,
                    "mins_before": mb, "source": r.get("_src", "")})
    if new and not DEBUG:
        BUSY_LOG.parent.mkdir(exist_ok=True)
        fresh = not BUSY_LOG.exists()
        with BUSY_LOG.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=BUSY_FIELDS)
            if fresh:
                w.writeheader()
            w.writerows(new)
    print(f"Busy log: {len(new)} readings{' (test run, not saved)' if DEBUG else ''}")


# ---------------------------------------------------------------- write
def write_live(src, rows, cover, checked):
    rows = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    rows.sort(key=lambda r: (r["date"], r["start"], r["rink"]))
    live = {"checked": checked, "cover": cover, "rows": rows}
    block = "/*LIVE*/const LIVE = " + json.dumps(live, ensure_ascii=False, separators=(",", ":")) + ";/*/LIVE*/"
    if "/*LIVE*/" in src:
        out = re.sub(r"/\*LIVE\*/.*?/\*/LIVE\*/", lambda m: block, src, flags=re.S)
    else:
        out = src.replace("let DATA = SNAPSHOT;", block + "\nlet DATA = SNAPSHOT;", 1)
    d = dt.datetime.fromisoformat(checked)
    out = re.sub(r"Last updated <b>[^<]*</b>", f"Last updated <b>{d.strftime('%b')} {d.day}, {d.year}</b>", out, count=1)
    INDEX.write_text(out, encoding="utf-8")


# ---------------------------------------------------------------- West Vancouver (ActiveNet activity search, public list view)
WV_SEARCH = ("https://anc.ca.apm.activecommunities.com/westvanrec/activity/search?onlineSiteId=0&activity_select_param=2"
             "&activity_keyword={kw}&viewMode=list")
WV_KEYWORDS = ["public skate", "stick and puck", "hockey", "adult skate", "family skate", "figure skating"]
WV_RINK = "West Vancouver Ice Arena"
WV_DATE = re.compile(r"^(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})$")
WV_TIME = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w* (\d{1,2}:\d{2} [AP]M) - (\d{1,2}:\d{2} [AP]M)$")


def collect_westvan(page, snap, today):
    """West Van lists each drop-in as its own dated activity. Only single-date sessions at the Ice Arena count;
    lessons and programs (which run over a date range) are skipped."""
    end_day = today + dt.timedelta(days=6)
    found, last_seen = {}, None
    for kw in WV_KEYWORDS:
        page.goto(WV_SEARCH.format(kw=kw.replace(" ", "%20")), wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_selector("text=/matching result|No results found/", timeout=45000)
        except Exception:
            continue
        page.wait_for_timeout(2500)
        for _ in range(15):                    # the list grows as it scrolls; keep going until it stops growing
            n0 = len(page.locator("body").inner_text())
            page.mouse.wheel(0, 20000)
            more = page.locator("button:has-text('Load more'), button:has-text('Show more')")
            if more.count():
                try:
                    more.first.click(timeout=5000)
                except Exception:
                    pass
            page.wait_for_timeout(2000)
            if len(page.locator("body").inner_text()) <= n0:
                break
        lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
        dump(page, "westvan_" + kw.split()[0])
        for i, l in enumerate(lines):
            m = WV_DATE.match(l)
            if not (m and i + 1 < len(lines)):
                continue
            t = WV_TIME.match(lines[i + 1])
            if not t:
                continue
            d = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").date()
            last_seen = max(last_seen or d, d)
            if lines[i - 1] != "Ice Arena" or not (today <= d <= end_day):
                continue
            head = lines[i - 2]                # "#225645/All ages/Openings Unlimited"
            if not re.match(r"^#\d+/", head):
                continue
            num, name = head.split("/")[0], lines[i - 3]
            status = lines[i - 4] if i >= 4 else ""
            am = re.search(r"(\d+)-(\d+)y\b|(\d+)y\+", name)
            ages = (f"{am.group(1)}-{am.group(2)}" if am.group(1) else f"{am.group(3)}+") if am else \
                   ("18+" if "Age at least 18" in head else "")
            num = (num, d)
            if num in found or re.search(r"cancel", status, re.I) or not kind_of(name) or "dance" in name.lower():
                continue
            typ = match_type(snap, WV_RINK, name) or kind_of(name)
            r = make_row(snap, d, mins(t.group(2)), mins(t.group(3)), typ, name, WV_RINK)
            if ages:
                r["ages"] = ages
            if status.lower() == "full":
                r["full"] = True
            om = re.search(r"Openings\s+(\d+)", head)
            if om and not r.get("full"):
                r["spots"] = int(om.group(1))
            found[num] = r
    if last_seen is None:
        raise RuntimeError("no dated sessions found")
    rows = list(found.values())
    if not rows:
        raise RuntimeError("no Ice Arena drop-ins parsed; not trusting it")
    return rows, [{"rink": WV_RINK, "types": ICE_TYPES, "from": today.isoformat(), "to": end_day.isoformat()}]


def main():
    from playwright.sync_api import sync_playwright
    now = dt.datetime.now(TZ)
    today = now.date()
    src, snap = load_snapshot()
    rows, cover, failed = [], [], []
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Vancouver")
        sources = [(src["name"], lambda pg, sn, td, src=src: collect_pm(pg, sn, td, src)) for src in PM_SOURCES]
        sources += [("Oval", collect_oval), ("Canlan", collect_canlan), ("Vancouver", collect_vancouver), ("West Vancouver", collect_westvan),
                    ("North Vancouver ice", collect_nvrc_ice)]
        for name, fn in sources:
            try:
                r, c = fn(page, snap, today)
                for x in r:
                    x["_src"] = name.split()[0].lower()
                rows += r; cover += c
                print(f"{name}: {len(r)} sessions, {len(c)} rinks covered")
                if DEBUG:
                    for cv in c:
                        print(f"   cover {cv['rink']}: {cv['from']} to {cv['to']}")
                    for x in r:
                        print(f"   {x['date']} {x['start']//60}:{x['start']%60:02d}-{x['end']//60}:{x['end']%60:02d} {x['rink'][:24]:24} {x['type']:15} {x['session']}")
            except Exception as e:
                failed.append(name)
                print(f"{name}: FAILED ({e})", file=sys.stderr)
        b.close()
    if not cover:
        print("Nothing collected; leaving the site unchanged.", file=sys.stderr)
        sys.exit(1)
    try:
        log_readings(rows, now)
    except Exception as e:
        print(f"Busy log: FAILED ({e})", file=sys.stderr)
    write_live(src, rows, cover, now.strftime("%Y-%m-%dT%H:%M"))
    print(f"Wrote {len(rows)} dated sessions. Failed sources: {failed or 'none'}")


if __name__ == "__main__":
    main()
