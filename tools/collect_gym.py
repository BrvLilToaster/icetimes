"""Collector for the /sports/ finder's gym & court drop-ins (runs with collect.py, several times a day).

Read-only: it only loads public pages. It never signs in, registers, adds to a cart or joins a waitlist.

Sources (today + the next 13 days):
  Vancouver  - Park Board drop-in calendars (ActiveNet). The calendar page itself loads its events as JSON;
               we ask for the same JSON from inside that page, one request per sport calendar, all centres at once.
  Delta, Port Moody - drop-in sports lists (PerfectMind), the normal public lists with "Load More".

Each source that loads correctly "covers" its city's gym & court sports for the dates it read; the sports page
then shows those real dated sessions (so one-off changes, cancellations and holiday hours show) instead of the
weekly pattern. A source that fails covers nothing, so the page falls back to the weekly pattern for that city.

Writes the /*LIVE_GYM*/ ... /*/LIVE_GYM*/ block in sports/index.html.

Run:  python3 tools/collect_gym.py      (needs: pip install playwright; playwright install chromium)
Test the parsers offline:  python3 tools/collect_gym.py --from-dumps DIR   (DIR holds van_gym.json and/or delta_gym.txt)
"""
import datetime as dt
import json
import os
import re
import sys
import zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPORTS = ROOT / "sports" / "index.html"
TZ = zoneinfo.ZoneInfo("America/Vancouver")
DAYS_AHEAD = 14
DEBUG = Path(os.environ["COLLECT_DEBUG"]) if os.environ.get("COLLECT_DEBUG") else None
if DEBUG:
    DEBUG.mkdir(exist_ok=True)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
SPK = ["skate", "sp", "hockey", "basketball", "volleyball", "soccer", "floorhockey", "netball",
       "badminton", "pickleball", "tabletennis", "tennis", "opengym"]
ICE = {"skate", "sp", "hockey"}


# ---------------------------------------------------------------- shared
def sport_of(name):
    """Which tile a session belongs on. None = not a drop-in sport we list."""
    s = name.lower()
    if "table tennis" in s or "ping pong" in s: return "tabletennis"
    if "pickleball" in s: return "pickleball"
    if "badminton" in s: return "badminton"
    if "tennis" in s: return "tennis"
    if "volleyball" in s: return "volleyball"
    if "basketball" in s or "hoops" in s: return "basketball"
    if "soccer" in s or "futsal" in s: return "soccer"
    if re.search(r"ball hockey|floor hockey|gym hockey|floorball", s): return "floorhockey"
    if "netball" in s: return "netball"
    if "racquet sport" in s: return "badminton"
    if re.search(r"boccia|dodgeball|wheelchair sports|adapted|youth gym", s): return "opengym"
    if "open gym" in s: return "opengym"
    return None


# Registered programs, lessons and rentals that share the drop-in calendars. Not drop-ins: never listed.
NOT_DROPIN = re.compile(r"camp|clinic|lesson|class\b|course|program|development|academy|sportball|boxing|private|rental|"
                        r"league|tournament|tryout|team practice|skills|fundamentals|intro to|learn to|instruction|training|"
                        r"series|coached|ntrp|journey|ballers|future bounce|foamball|mini tennis|junior tennis|smash|"
                        r"court reservation|reserve court|classic|3 on 3|goalie|indoor tennis|micro|\btots?\b|preschool|parent\s*/\s*child|"
                        r"\bgr\.\s*\d", re.I)
KIDS_AGES = re.compile(r"\b\d{1,2}\s*-\s*(\d{1,2})\s*yrs?\b", re.I)     # "(5-8yrs)", "Tennis 7-10 yrs": children's programs


# Programs whose calendar titles look like drop-ins (age-group soccer slots, coached sessions). Venue prefix, title.
PROGRAMS = [("Renfrew", re.compile(r"^indoor soccer$", re.I)), ("Killarney", re.compile(r"^soccer$", re.I)),
            ("", re.compile(r"unglamorous reps", re.I))]


def is_dropin(name, venue=""):
    if NOT_DROPIN.search(name):
        return False
    m = KIDS_AGES.search(name)
    if m and int(m.group(1)) <= 12:
        return False
    return not any(venue.startswith(v) and rx.search(name.strip()) for v, rx in PROGRAMS)


def tidy(name):
    n = re.sub(r"\s+", " ", name).strip(" -|")
    n = re.sub(r"\s*-?\s*\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s+\d{1,2}(:\d{2})?\s*[ap]m$", "", n, flags=re.I)  # "Basketball - Sun 2pm"
    n = re.sub(r"\s+\b(MON|TUE|WED|THU|FRI|SAT|SUN)$", "", n)                                                       # "... (40yrs+) SUN"
    n = re.sub(r"\s+-\s+(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*$", "", n)                                               # "Badminton - Sun"
    n = re.sub(r"(\w)- (\w)", r"\1 - \2", n)
    n = re.sub(r"\s*\((Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\)$", "", n, flags=re.I)                                   # "Badminton (Fri)"                                                                         # "Basketball- Beginner"
    return n.strip(" -")


def mins_24(hhmm):
    h, m = hhmm.split(":")[:2]
    return int(h) * 60 + int(m)


def mins_12(t):
    m = re.match(r"(\d{1,2}):(\d{2})\s*([ap])m", t.strip().lower())
    return (int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)) * 60 + int(m.group(2))


# ---------------------------------------------------------------- Vancouver (ActiveNet JSON, as the calendar page loads it)
VAN = "https://anc.ca.apm.activecommunities.com/vancouver"
VAN_CALS = {5: "Open Gym", 46: "Ball & Floor Hockey", 10: "Basketball", 49: "Sports: Other", 15: "Racquet", 11: "Soccer", 9: "Volleyball"}
FETCH_JS = """async ([url, body]) => { const r = await fetch(url, {method: body ? 'POST' : 'GET',
  headers: {'Content-Type': 'application/json;charset=utf-8'}, body: body ? JSON.stringify(body) : undefined});
  if (!r.ok) throw new Error('HTTP ' + r.status); return await r.text(); }"""


VAN_ALIAS = {"Roundhouse Community Arts and Recreation Centre": "Roundhouse Community Arts & Recreation Centre",
             "West Point Grey Community Centre - Aberthau": "West Point Grey Community Centre (Aberthau)"}


def van_centre(name):
    n = name.strip().lstrip("*").strip()
    return VAN_ALIAS.get(n, n)


def fetch_activenet(page, base, cals, dump, start_cal):
    """ActiveNet calendars, as the calendar page loads them: {cal id: {name, centers, events}}. cals=None tries ids 1-60
    (Burnaby's calendar ids aren't listed anywhere we can read, and most ids between are fitness, ice or empty)."""
    page.goto(f"{base}/calendars?onlineSiteId=0" + (f"&defaultCalendarId={start_cal}&displayType=0&view=2" if start_cal else ""),
              wait_until="networkidle", timeout=90000)
    res = {}
    for cid in (cals or range(1, 61)):
        try:
            f = json.loads(page.evaluate(FETCH_JS, [f"{base}/rest/onlinecalendar/filters?locale=en-US", {"calendar_id": cid}]))
            centres = [c["id"] for c in (f.get("body") or {}).get("center") or []]
        except Exception:
            if cals:
                raise
            continue
        if not centres:
            continue
        body = {"calendar_id": cid, "center_ids": centres, "display_all": 0, "search_start_time": "", "search_end_time": "",
                "facility_ids": [], "activity_category_ids": [], "activity_sub_category_ids": [], "activity_ids": [],
                "activity_min_age": None, "activity_max_age": None, "event_type_ids": []}
        ev = json.loads(page.evaluate(FETCH_JS, [f"{base}/rest/onlinecalendar/multicenter/events?locale=en-US", body]))
        for ce in ev["body"]["center_events"]:
            for e in ce["events"]:
                e.pop("description", None); e.pop("instructors", None); e.pop("price", None)
        if DEBUG:
            print(f"   {base.rsplit('/', 1)[1]} calendar {cid}: {sum(len(ce['events']) for ce in ev['body']['center_events'])} events,",
                  ", ".join(c.get("name", "") for c in f["body"]["center"])[:160])
        res[str(cid)] = {"name": (cals or {}).get(cid, str(cid)) if isinstance(cals, dict) else str(cid),
                         "centers": f["body"]["center"], "events": ev["body"]["center_events"]}
        page.wait_for_timeout(1500 if cals else 400)
    if not res:
        raise RuntimeError("no calendars read")
    if DEBUG:
        (DEBUG / dump).write_text(json.dumps(res))
    return res


def fetch_vancouver(page):
    return fetch_activenet(page, VAN, VAN_CALS, "van_gym.json", 5)


# ---------------------------------------------------------------- Burnaby (ActiveNet too: every gym drop-in is a "Reserve In Advance" session)
BUR = "https://anc.ca.apm.activecommunities.com/burnaby"


AN_ALIAS = {"Rosemary Brown Recreation Centre": "Rosemary Brown Rec Centre",       # its name on the ice finder
            "Temporary Cameron Community Centre & Library": "Temporary Cameron Community Centre"}
# Venues with no weekly rows on the page to borrow an address from.
EXTRA_ADDR = {"Rosemary Brown Rec Centre": "7789 18th St, Burnaby",
              "Temporary Cameron Community Centre": "110-9855 Austin Ave (Lougheed mall), Burnaby"}


def bur_centre(name):
    n = re.sub(r"\s*\([A-Z]{2,5}\)\s*$", "", name.strip().lstrip("*")).strip()
    return AN_ALIAS.get(n, n)


def bur_room(fac, venue):
    return re.sub(r"^[A-Z]{2,5}\s+", "", fac).strip()


# ActiveNet cities read by trying calendar ids (see fetch_activenet). Both publish every gym drop-in there (Burnaby's as
# "Reserve In Advance" sessions, Port Coquitlam's on its "Drop-in Calendars"), so each covers its whole city.
AN_GYM = [
    {"city": "Burnaby", "base": BUR, "start": 1, "dump": "bur_gym.json"},
    {"city": "Port Coquitlam", "base": "https://anc.ca.apm.activecommunities.com/cityofportcoquitlam", "start": None, "dump": "poco_gym.json"},
]


def van_rows(res, first, last, city="Vancouver", centre=None, room_of=None):
    rows, seen = [], set()
    for cal in res.values():
        for ce in cal["events"]:
            venue = (centre or van_centre)(ce["center_name"])
            for e in ce["events"]:
                d = dt.date.fromisoformat(e["start_time"][:10])
                if not first <= d <= last:
                    continue
                raw = re.sub(r"^\s*Reserve In Advance\s*:\s*", "", e["title"], flags=re.I)
                sport = sport_of(raw)
                if not sport or sport in ICE or not is_dropin(raw, venue):
                    if DEBUG:
                        print(f"   skipped {d} {venue[:22]:22} {raw}")
                    continue
                start, end = mins_24(e["start_time"][11:16]), mins_24(e["end_time"][11:16])
                if e["end_time"][:10] > e["start_time"][:10]:
                    end = 1440
                key = (d, start, venue, sport, raw)
                if key in seen:          # the same session can sit on two calendars (Racquet + Sports: Other)
                    continue
                seen.add(key)
                fac = (e.get("facilities") or [{}])[0].get("facility_name", "")
                room = room_of(fac, venue) if room_of else re.sub(r"\s*-\s*" + re.escape(venue.split()[0]) + r".*$", "", fac).strip()
                rows.append({"date": d.isoformat(), "start": start, "end": end, "sport": sport, "session": tidy(raw),
                             "venue": venue, "city": city, "room": room, "link": e.get("activity_detail_url", "")})
    return rows


# ---------------------------------------------------------------- PerfectMind drop-in sports lists (Delta, Port Moody)
PM = "https://{host}/{path}/BookMe4BookingPages/Classes?calendarId={cal}&widgetId={wid}&embed=False"
PM_GYM = [
    {"city": "Delta", "dump": "delta_gym.txt",
     "url": PM.format(host="cityofdelta.perfectmind.com", path="24140/Clients", cal="f9e93cc9-c2d9-4889-a755-d8a70d2faa42", wid="0da93182-93fb-4314-87bd-a8ba4ee9a4c9"),
     "venues": [("North Delta Recreation Centre", "North Delta Recreation Centre"), ("Sungod", "Sungod Recreation Centre"),
                ("South Delta Recreation Centre", "South Delta Recreation Centre"), ("Ladner Community Centre", "Ladner Community Centre"),
                ("Ladner Leisure Centre", "Ladner Leisure Centre")]},
    {"city": "Port Moody", "dump": "portmoody_gym.txt",      # "Drop-in Adult and Senior Sports"
     "url": PM.format(host="cityofportmoody.perfectmind.com", path="Contacts", cal="f0d6be4f-5434-4db5-961a-7f864c4b3265", wid="15f6af07-39c5-473e-b053-96653f77a406"),
     "venues": [("Port Moody Recreation Complex", "Port Moody Recreation Complex")]},
    # Surrey's "Drop In Sports" list. School gyms and youth-centre times aren't on it, so its cover names its venues
    # (cover_venues) and the other Surrey venues keep their weekly times.
    {"city": "Surrey", "dump": "surrey_gym.txt", "cover_venues": True,
     "url": PM.format(host="cityofsurrey.perfectmind.com", path="23615/Clients", cal="be083bfc-aeee-4c7a-aa26-07eb679e18a6", wid="b4059e75-9755-401f-a7b5-d7c75361420d"),
     "venues": [("Newton Recreation Centre", "Newton Recreation Centre"), ("Newton Seniors Centre", "Newton Seniors Centre"),
                ("Guildford Recreation Centre", "Guildford Recreation Centre"), ("Cloverdale Recreation Centre", "Cloverdale Recreation Centre"),
                ("South Surrey Recreation & Arts Centre", "South Surrey Recreation & Arts Centre"), ("Clayton Community Centre", "Clayton Community Centre"),
                ("Fraser Heights Recreation Centre", "Fraser Heights Recreation Centre"), ("Chuck Bailey Recreation Centre", "Chuck Bailey Recreation Centre"),
                ("Fleetwood Community Centre", "Fleetwood Community Centre"), ("Bridgeview Community Centre", "Bridgeview Community Centre")]},
]
# Coquitlam: its "Drop In (Pre-registration Recommended)" lists (Adult, All Ages, Youth). Walk-in youth and family times
# aren't on them, so the cover matches session by session (cover_match). Titles start with the centre ("Pinetree Pickleball").
COQ_VENUES = [("Pinetree Community Centre", "Pinetree Community Centre"), ("Centennial Activity Centre", "Centennial Activity Centre"),
              ("Maillardville Community Centre", "Maillardville Community Centre"), ("Poirier Forum", "Poirier Forum"),
              ("Poirier Sport", "Poirier Forum"), ("Smiling Creek", "Smiling Creek Activity Centre"), ("Summit Community Centre", "Summit Community Centre")]
COQ_STRIP = re.compile(r"^(Pinetree|Centennial|Maillardville|Forum|Poirier|Smiling Creek|Summit|Glen Pine|Dogwood)\s+", re.I)
for _cal, _dump in [("e827dd8f-aa12-4dcd-9cdb-5cf4fcf24c30", "coq_adult.txt"), ("755afede-4c5a-49f0-ba97-7daedfb1aa4b", "coq_allages.txt"),
                    ("318d5236-c907-4009-8e63-9221625dd015", "coq_youth.txt")]:
    PM_GYM.append({"city": "Coquitlam", "dump": _dump, "strip": COQ_STRIP, "venues": COQ_VENUES, "cover_match": True,
                   "url": PM.format(host="cityofcoquitlam.perfectmind.com", path="23902/Clients", cal=_cal, wid="15f6af07-39c5-473e-b053-96653f77a406")})
# Maple Ridge: its Sports "Drop In" list holds every gym drop-in (pre-registered or not) at both centres.
PM_GYM.append({"city": "Maple Ridge", "dump": "mapleridge_gym.txt",
               "url": PM.format(host="cityofmapleridge.perfectmind.com", path="23724/Reports", cal="c5a5eb17-a845-4e7e-aa66-6d436207c7de", wid="47fd20cf-24b1-4cbe-89a0-d25473cacb49"),
               "venues": [("Maple Ridge Leisure Centre", "Maple Ridge Leisure Centre"), ("Albion Community Centre", "Albion Community Centre")]})
# North Vancouver (NVRC): the "Open Gym Schedules" list. Its other sports aren't on a list we can read yet, so its cover
# names the one sport (cover_sports) and the city's other sports keep their weekly times. Titles carry the price, centre,
# weekday and time ("$3 Open Gym 8yrs+ Parkgate Thursday 2:15- 4:00pm"), which "strip" removes.
NV_VENUES = [("Parkgate Community Centre", "Parkgate Community Centre"), ("Delbrook Community Recreation Centre", "Delbrook Community Recreation Centre"),
             ("Harry Jerome Community Recreation Centre", "Harry Jerome Community Recreation Centre"),
             ("John Braithwaite Community Centre", "John Braithwaite Community Centre"),
             ("Lions Gate Community Recreation Centre", "Lions Gate Community Recreation Centre"),
             ("Lynn Creek Community Recreation Centre", "Lynn Creek Community Recreation Centre")]
NV_STRIP = re.compile(r"^\$\d+(\.\d\d)?\s+|\s+(-\s+)?(Parkgate|Delbrook|Harry Jerome|JBCC|John Braithwaite|Lions Gate|Lynn Creek|Ron Andrews|Mickey McDougall)?"
                      r"(\s+half gym)?\s*\b(Mon|Tues?|Wed(nes)?|Thu(rs)?|Fri|Sat(ur)?|Sun)(day)?\b.*$", re.I)
PM_GYM.append({"city": "North Vancouver", "dump": "nv_opengym.txt", "strip": NV_STRIP, "venues": NV_VENUES, "cover_sports": ["opengym"],
               "url": PM.format(host="nvrc.perfectmind.com", path="23734/Clients", cal="d313e7d8-0d72-4e0b-92c5-98d8017ab64e", wid="a28b2c65-61af-407f-80d1-eaa58f30a94a")})
DELTA_URL = PM_GYM[0]["url"]
DATE_LINE = re.compile(r"^(?:Events for )?\w{3}, (\w+) (\d+)\w*, (\d{4})$")
TIME_LINE = re.compile(r"^(\d{1,2}:\d{2} [ap]m) - (\d{1,2}:\d{2} [ap]m)$", re.I)


def fetch_pm(page, src, last):
    page.goto(src["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("text=/\\d{2}:\\d{2} [ap]m - /", timeout=60000)
    count = lambda: page.locator("text=/\\d{2}:\\d{2} [ap]m - /").count()

    def last_date():
        ds = [dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
              for l in page.locator("body").inner_text().splitlines() if (m := DATE_LINE.match(l.strip()))]
        return max(ds) if ds else None
    exhausted = False
    for _ in range(30):
        ld = last_date()
        if ld and ld > last:
            break
        btn = page.locator("button:has-text('Load More'), a:has-text('Load More')")
        if not btn.count():
            exhausted = True
            break
        n0 = count()
        btn.first.scroll_into_view_if_needed()
        btn.first.click()
        for _ in range(20):
            page.wait_for_timeout(500)
            if count() > n0:
                break
        else:
            exhausted = True
            break
    txt = page.locator("body").inner_text()
    if DEBUG:
        (DEBUG / src["dump"]).write_text(txt)
    return txt, exhausted


def delta_rows(txt, first, last, exhausted=False):
    return pm_rows(txt, PM_GYM[0], first, last, exhausted)


def pm_rows(txt, src, first, last, exhausted=False):
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    rows, cur, seen_last = [], None, None
    for i, l in enumerate(lines):
        m = DATE_LINE.match(l)
        if m:
            cur = seen_last = dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
            continue
        m = TIME_LINE.match(l)
        if not (m and cur) or not first <= cur <= last or i == 0 or i + 1 >= len(lines):
            continue
        j = i - 1
        while j > 0 and (re.match(r"^#\d+$", lines[j]) or lines[j].lower() in ("register", "waitlist", "full", "more info")):
            j -= 1
        raw = re.sub(r"\s*#\d+$", "", lines[j]).strip()       # "Drop-in Pickleball  #62670"
        cancelled = bool(re.match(r"^cancell?ed\s*[-:]\s*", raw, re.I))
        raw = re.sub(r"^cancell?ed\s*[-:]\s*", "", raw, flags=re.I)
        loc = lines[i + 1]
        venue = next((v for p, v in src["venues"] if loc.lower().startswith(p.lower())), None)
        sport = sport_of(raw)
        if not venue or not sport or not is_dropin(raw, venue):
            if DEBUG:
                print(f"   skipped {cur} {raw} @ {loc}")
            continue
        name = re.sub(r"\s+\d{1,2}(:\d{2})?\s*[ap]m\s+(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$", "", raw, flags=re.I).strip()
        if src.get("strip"):
            name = src["strip"].sub("", name).strip() or name
        status = " ".join(lines[i + 2:i + 5])
        parts = [x.strip() for x in loc.split(" - ")]
        parts = [x for x in parts[1:] if x and x != venue and not x.isdigit()] or parts[1:]   # "X Centre - Gymnasium Full - X Centre"
        room = re.sub(r"^" + re.escape(venue.split()[0]) + r"\s+", "", parts[-1]) if parts else ""
        rows.append({"date": cur.isoformat(), "start": mins_12(m.group(1)), "end": mins_12(m.group(2)), "sport": sport,
                     "session": name, "venue": venue, "city": src["city"], "room": room, "link": src["url"],
                     "full": bool(re.search(r"\bfull\b|waitlist", status, re.I)), "cancelled": cancelled})
    if not seen_last:
        raise RuntimeError(f"no dates found on the {src['city']} list")
    upto = last if (exhausted or seen_last > last) else seen_last - dt.timedelta(days=1)
    return rows, upto


# ---------------------------------------------------------------- write
def load_page():
    s = SPORTS.read_text(encoding="utf-8")
    key = "const DATA = "
    data, _ = json.JSONDecoder().raw_decode(s, s.index(key) + len(key))
    return s, data


def venue_info(data):
    """Address, cost and booking text for each venue, and city defaults, from the page's weekly rows."""
    S = data["s"]
    by_venue, by_city = {}, {}
    for r in data["r"]:
        if SPK[r[3]] in ICE:
            continue
        info = {"cost": S[r[8]], "booking": S[r[9]], "address": S[r[11]]}
        by_venue.setdefault(S[r[5]], info)
        by_city.setdefault(S[r[6]], info)
    ages = {(S[r[5]], S[r[4]]): S[r[12]] for r in data["r"] if S[r[12]]}
    return by_venue, by_city, ages


def to_compact(rows, data):
    by_venue, by_city, ages = venue_info(data)
    S, out = data["s"], []
    # The weekly rows' own names for the same slot (e.g. "Drop-in Pickleball (int/adv)"), where the list's title is the same game.
    ours = {(r[0], r[1], S[r[5]], SPK[r[3]]): S[r[4]] for r in data["r"] if SPK[r[3]] not in ICE}
    for r in sorted(rows, key=lambda r: (r["date"], r["start"], r["venue"], r["session"])):
        base = by_venue.get(r["venue"]) or {**by_city.get(r["city"], {}), "address": EXTRA_ADDR.get(r["venue"], "")}
        d = dt.date.fromisoformat(r["date"])
        own = ours.get(((d.weekday() + 1) % 7, r["start"], r["venue"], r["sport"]))
        if own and own.lower().startswith(re.sub(r"\s*\(.*$", "", r["session"]).lower()[:8]):
            r = {**r, "session": own}
        notes = f"Cancelled {d.strftime('%b')} {d.day}" if r.get("cancelled") else "Full when last checked" if r.get("full") else ""
        out.append([r["date"], r["start"], r["end"], SPK.index(r["sport"]), r["session"], r["venue"], r["city"], r["room"],
                    base.get("cost", ""), base.get("booking", ""), notes, base.get("address", ""),
                    ages.get((r["venue"], r["session"]), ""), 0, r.get("link", "")])
    return out


def write_live(src, rows, cover, checked, data):
    strings, idx = [], {}

    def si(x):
        if x not in idx:
            idx[x] = len(strings); strings.append(x)
        return idx[x]
    rr = [[r[0], r[1], r[2], r[3]] + [si(x) for x in r[4:13]] + [r[13], si(r[14])] for r in to_compact(rows, data)]
    live = {"checked": checked, "cover": cover, "s": strings, "r": rr}
    block = "/*LIVE_GYM*/const LIVE_GYM = " + json.dumps(live, ensure_ascii=False, separators=(",", ":")) + ";/*/LIVE_GYM*/"
    if "/*LIVE_GYM*/" not in src:
        raise RuntimeError("sports/index.html has no /*LIVE_GYM*/ block")
    out = re.sub(r"/\*LIVE_GYM\*/.*?/\*/LIVE_GYM\*/", lambda m: block, src, flags=re.S)
    SPORTS.write_text(out, encoding="utf-8")
    missing = sorted({r["venue"] for r in rows} - set(data["c"]))
    if missing:
        print("  venues with no map point yet (shown, but left out of 'near me'):", ", ".join(missing))


def venue_cover(cover):
    """Sources with cover_venues / cover_sports cover only those venues / sports (the city's others keep their weekly times)."""
    for src in PM_GYM:
        if src["city"] not in cover:
            continue
        if src.get("cover_venues"):
            cover[src["city"]] = cover[src["city"]][:2] + [sorted({v for _, v in src["venues"]})]
        if src.get("cover_sports"):      # [from, to, venues or null, sports]
            c = cover[src["city"]]
            cover[src["city"]] = c[:2] + [c[2] if len(c) > 2 else None, src["cover_sports"]]
        if src.get("cover_match"):       # [from, to, venues, sports, 1]: weekly rows give way only to an overlapping live session
            c = cover[src["city"]] + [None, None]
            cover[src["city"]] = c[:2] + [c[2], c[3], 1]
    return cover


def collect(today, fetchers):
    last = today + dt.timedelta(days=DAYS_AHEAD - 1)
    rows, cover, failed = [], {}, []
    for city, fn in fetchers:
        try:
            r, upto = fn(today, last)
            if not r:
                raise RuntimeError("no sessions recognised")
            rows += r
            prev = cover.get(city)
            cover[city] = [today.isoformat(), min(upto.isoformat(), prev[1]) if prev else upto.isoformat()]
            print(f"{city}: {len(r)} gym & court sessions, {today} to {upto}")
        except Exception as e:
            failed.append(city)
            print(f"{city}: FAILED ({e.__class__.__name__}: {str(e)[:160]})", file=sys.stderr)
    for city in set(failed):        # a city read from several lists: if one failed, fall back to its weekly times
        cover.pop(city, None)
        rows = [r for r in rows if r["city"] != city]
    return rows, cover, failed


def main():
    now = dt.datetime.now(TZ)
    today = now.date()
    src, data = load_page()
    if len(sys.argv) > 2 and sys.argv[1] == "--from-dumps":
        d = Path(sys.argv[2])
        fetchers = []
        if (d / "van_gym.json").exists():
            fetchers.append(("Vancouver", lambda f, l: (van_rows(json.loads((d / "van_gym.json").read_text()), f, l), l)))
        for a in AN_GYM:
            if (d / a["dump"]).exists():
                fetchers.append((a["city"], lambda f, l, a=a: (van_rows(json.loads((d / a["dump"]).read_text()), f, l, a["city"], bur_centre, bur_room), l)))
        for src in PM_GYM:
            if (d / src["dump"]).exists():
                fetchers.append((src["city"], lambda f, l, src=src: pm_rows((d / src["dump"]).read_text(), src, f, l)))
        rows, cover, failed = collect(today, fetchers)
        venue_cover(cover)
        print(json.dumps(cover), f"{len(rows)} rows (dry run, nothing written)")
        return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Vancouver")

        def van(f, l):
            return van_rows(fetch_vancouver(page), f, l), l

        def an(a):
            def go(f, l):
                return van_rows(fetch_activenet(page, a["base"], None, a["dump"], a["start"]), f, l, a["city"], bur_centre, bur_room), l
            return a["city"], go

        def pm(src):
            def go(f, l):
                txt, exhausted = fetch_pm(page, src, l)
                return pm_rows(txt, src, f, l, exhausted)
            return src["city"], go
        rows, cover, failed = collect(today, [("Vancouver", van)] + [an(a) for a in AN_GYM] + [pm(src) for src in PM_GYM])
        b.close()
    venue_cover(cover)
    if DEBUG:
        for r in sorted(rows, key=lambda r: (r["city"], r["date"], r["start"])):
            print(f"   {r['date']} {r['start']//60}:{r['start']%60:02d} {r['city'][:9]:9} {r['venue'][:28]:28} {r['sport']:11} {r['session']}")
    if not cover:
        print("No gym source read; leaving the sports page's live block as it was.", file=sys.stderr)
        return
    write_live(src, rows, cover, now.strftime("%Y-%m-%dT%H:%M"), data)
    print(f"Wrote {len(rows)} dated gym & court sessions. Failed sources: {failed or 'none'}")


if __name__ == "__main__":
    main()
