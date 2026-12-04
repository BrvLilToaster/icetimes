"""Daily collector for the Edmonton region page (icetimes.ca/edmonton): the same idea as tools/collect.py,
for the Edmonton-area sources. It writes into tools/regions/edmonton.json; tools/build_region.py then builds the page.

Read-only: it only loads public pages and documents. It never signs in, registers, books or adds to a cart.

Sources:
  Weekly patterns (rebuilt each run from the published schedule; kept as they were if a source fails or looks wrong)
    City of Edmonton - the City's printable drop-in schedules, which are public Google Docs linked from
                       edmonton.ca/drop-in-programs-activities (skate, shinny, Downtown Community Arena month)
    Spruce Grove     - the Public Ice Programs page
  Dated sessions (next 7 days, the LIVE block, like the Lower Mainland collector)
    Leduc            - the Live Leduc arena activity list, one page per day. Where it has checked a rink and
                       type, the page shows those real sessions instead of the weekly pattern; if it fails, the
                       weekly pattern from Leduc's PDF (already in edmonton.json) shows instead.

Run:  python3 tools/collect_edmonton.py      (needs: pip install playwright; playwright install chromium)
      COLLECT_DEBUG=debug python3 tools/collect_edmonton.py   also saves what each source looked like.
"""
import datetime as dt, html as htmllib, json, os, re, sys, zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "tools" / "regions" / "edmonton.json"
TZ = zoneinfo.ZoneInfo("America/Edmonton")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 icetimes.ca-collector (+https://icetimes.ca)"
DEBUG = Path(os.environ["COLLECT_DEBUG"]) / "edmonton" if os.environ.get("COLLECT_DEBUG") else None


def dump(name, text):
    if DEBUG:
        DEBUG.mkdir(parents=True, exist_ok=True)
        (DEBUG / name).write_text(text, encoding="utf-8")


# ---------- shared helpers ----------

def to_min(t, ampm):
    t = t.strip().lower().replace(".", "")
    if t == "noon":
        return 12 * 60
    h, m = (t.split(":") + ["0"])[:2]
    h = int(h) % 12 + (12 if ampm == "p" else 0)
    return h * 60 + int(m)


def span(text):
    """'6:45 - 8:15 am', '11:00 - 12:00 pm', '9:15 p.m. - 10:45 p.m.', 'Noon - 1 p.m.' -> (start, end) minutes."""
    m = re.search(r"(noon|\d{1,2}(?::\d{2})?)\s*([ap])?\.?\s*m?\.?\s*[-–]\s*(noon|\d{1,2}(?::\d{2})?)\s*([ap])?\.?\s*m?\.?",
                  text, re.I)
    if not m:
        return None
    end_ap = (m.group(4) or m.group(2) or "p").lower()
    end = to_min(m.group(3), end_ap) if m.group(3).lower() != "noon" else 720
    start = to_min(m.group(1), (m.group(2) or end_ap).lower()) if m.group(1).lower() != "noon" else 720
    if not m.group(2) and start >= end:      # '11:00 - 12:00 pm' starts in the morning
        start -= 12 * 60
    if start < 0 or end <= start:
        return None
    return start, end


def paras(cell_html):
    """Text of each paragraph (or line) in an HTML table cell."""
    ps = re.findall(r"<p[^>]*>(.*?)</p>", cell_html, re.S) or re.split(r"<br\s*/?>", cell_html)
    return [re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", p))).replace("​", "").strip() for p in ps]


def cells(row_html):
    return re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S)


def future_omits(text, today):
    """'OMIT Sep 7, Oct 12, Dec 21, 28' -> 'Cancelled Dec 21 & 28' (only dates still to come)."""
    out, mon = [], None
    for tok in re.findall(r"[A-Z][a-z]{2}|\d{1,2}", text.split("OMIT", 1)[-1]):
        if tok in MON:
            mon = tok
        elif mon:
            yr = today.year + (1 if MON.index(mon) + 1 < today.month - 6 else 0)
            try:
                d = dt.date(yr, MON.index(mon) + 1, int(tok))
            except ValueError:
                continue
            if d >= today:
                out.append(d)
    return cancel_note(out)


def cancel_note(dates):
    by = {}
    for d in sorted(set(dates)):
        by.setdefault(MON[d.month - 1], []).append(str(d.day))
    return ("Cancelled " + ", ".join(f"{m} {' & '.join(ds)}" for m, ds in by.items())) if by else ""


# ---------- City of Edmonton (weekly pattern from the City's schedule docs) ----------

EDM_DOCS = {"skate": "1KI8ZRDv1ndxhYJu9QaqRIjZRTg-Q_BA7tAKMHCnaY3Q", "shinny": "1XDuZbUwk7HkIjsx87Wvs4wzxF5DBxEOQRPD8S93tBoI",
            "dca": "1tw7iuoTRpPQOhqzPdijCx0Q_Wax4wkheabShGVeGLK0"}
EDM_PAGE = "https://www.edmonton.ca/activities_parks_recreation/drop-in-programs-activities"
EDM_RINKS = {  # name in the City's docs -> rink name on the page
    "Clareview": "Clareview Arena", "Glengarry": "Glengarry Arena", "Londonderry": "Londonderry Arena",
    "Russ Barnes": "Russ Barnes Arena", "Westwood": "Westwood Arena", "Bill Hunter": "Bill Hunter Arena",
    "Callingwood": "Callingwood Twin Arena", "Castledowns": "Castle Downs Twin Arena", "Crestwood": "Crestwood Arena",
    "Grand Trunk": "Grand Trunk Arena", "Wîhkwêntôwin (Oliver) Arena": "Wîhkwêntôwin (Oliver) Arena",
    "Donnan": "Donnan Arena", "Kenilworth": "Kenilworth Arena", "Millwoods": "Mill Woods Arena",
    "Michael Cameron": "Michael Cameron Arena", "The Meadows": "The Meadows Arena", "Confederation": "Confederation Arena",
    "George S Hughes": "George S. Hughes South Side Arena", "Kinsmen": "Kinsmen Arena", "Tipton": "Tipton Arena",
    "Terwillegar Arena": "Terwillegar Arena", "Terwillegar": "Terwillegar Arena",
}
FREE, ADM = "Free", "Free for members; $13.25 adult / $10.50 youth / $8.50 child"
REG = "Register online at MoveLearnPlay, then get a wristband at the front desk"
EDM_KINDS = {  # label in the City's docs -> (type, session, ages, cost, booking)
    "Public Skate": ("Public Skate", "Public Skate", "All ages", FREE, "Free drop-in, no wristband"),
    "Early Skate": ("Public Skate", "Early Skate", "All ages", FREE, "Free drop-in, no wristband"),
    "Adult Fitness": ("Adult Public Skate", "Adult Fitness Skate", "18+", FREE, "Free drop-in, no wristband"),
    "Older Adult": ("Adult Public Skate", "Older Adult Skate", "55+", FREE, "Free drop-in, no wristband"),
    "Parent & Tot": ("Family Skate", "Parent & Tot", "Ages 0–6 with an adult", FREE, "Free drop-in, no wristband"),
    "Parents & Tots": ("Family Skate", "Parents & Tots / toddler sticks & pucks", "Ages 0–6 with an adult", FREE, "Free drop-in, no wristband"),
    "Figure Skating": ("Figure Skating", "Public Figure Skating", "All ages", FREE, "Free drop-in; figure skates required"),
    "Member Skate": ("Public Skate", "Member/Admission Skate", "All ages", ADM, REG),
    "Member Figure Skate": ("Figure Skating", "Member/Admission Figure Skate", "All ages", ADM, REG),
    "Adult Shinny": ("Drop-in Hockey", "Adult Shinny", "18+", "Free for members; $13.25 drop-in (goalies free)",
                     "Register online, opens 7 days ahead; max 26 players + 4 goalies"),
}
DAYCOLS = {"SUN": "Sun", "MON": "Mon", "TUES": "Tue", "TUE": "Tue", "WED": "Wed", "THU": "Thu", "THURS": "Thu", "FRI": "Fri", "SAT": "Sat"}


def edm_row(cfg, rink, day, label, sp, notes, date=None):
    ty, se, ag, co, bk = EDM_KINDS[label]
    r = {"day": day, "start": sp[0], "end": sp[1], "type": ty, "session": se, "rink": rink, "city": "Edmonton", "ages": ag,
         "cost": co, "booking": bk, "notes": notes, "address": address(cfg, rink), "priv": False, "link": ""}
    if date:
        r["date"] = date
    return r


def address(cfg, rink):
    return next((r["address"] for r in cfg["snapshot"] if r["rink"] == rink), "")


def cell_sessions(ps):
    """Paragraphs of one schedule cell -> [(label, (start, end), omit_text)]. A label without a time is skipped."""
    out, label = [], None
    for p in ps:
        if not p:
            continue
        if p.upper().startswith("OMIT"):
            if out and out[-1][2] == "" and label is None:
                out[-1] = (out[-1][0], out[-1][1], p)
            continue
        sp = span(p)
        inline = next((k for k in sorted(EDM_KINDS, key=len, reverse=True) if p.startswith(k + " ")), None)
        if sp and inline:     # 'Member Skate 6:00 - 7:00 pm' in one paragraph
            out.append((inline, sp, "")); label = None
        elif sp and label:
            out.append((label, sp, "")); label = None
        elif not sp:
            label = p if p in EDM_KINDS else None
    return out


def parse_edm_weekly(doc_html, cfg, today, unknown):
    rows = []
    for t in re.findall(r"<table.*?</table>", doc_html, re.S):
        head = None
        for tr in re.findall(r"<tr.*?</tr>", t, re.S):
            cs = cells(tr)
            txt = [" ".join(x for x in paras(c) if x) for c in cs]
            if len(cs) == 8 and [DAYCOLS.get(x.strip().upper()) for x in txt[1:]] == ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]:
                head = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
                continue
            if not head or len(cs) != 8:
                continue
            name = txt[0].strip()
            rink = EDM_RINKS.get(name)
            if not rink:
                if name:
                    unknown.add(name)
                continue
            for day, c in zip(head, cs[1:]):
                for label, sp, omit in cell_sessions(paras(c)):
                    rows.append(edm_row(cfg, rink, day, label, sp, future_omits(omit, today) if omit else ""))
    return rows


def parse_edm_month(doc_html, cfg, today):
    """Downtown Community Arena: a month calendar (date row, then a sessions row)."""
    text = " ".join(paras(re.sub(r"<table.*?</table>", "", doc_html, flags=re.S)))
    m = re.search(r"Downtown Community Arena \| (January|February|March|April|May|June|July|August|September|October|November|December) (\d{4})", text)
    if not m:
        return None
    month, year = MON.index(m.group(1)[:3]) + 1, int(m.group(2))
    rows, nums = [], None
    t = re.findall(r"<table.*?</table>", doc_html, re.S)[0]
    for tr in re.findall(r"<tr.*?</tr>", t, re.S):
        ps = [paras(c) for c in cells(tr)]
        flat = [" ".join(x for x in p if x) for p in ps]
        if len(flat) == 7 and all(re.fullmatch(r"\d{0,2}", x) for x in flat):
            nums = flat
            continue
        if nums and len(ps) == 7:
            for n, p in zip(nums, ps):
                if not n:
                    continue
                d = dt.date(year, month, int(n))
                for label, sp, _ in cell_sessions(p):
                    if label in ("Community League Skate",):
                        continue
                    r = edm_row(cfg, "Downtown Community Arena", DAYS[d.weekday()], label, sp, "Free skate & helmet rentals", d.isoformat())
                    rows.append(r)
            nums = None
    return [r for r in rows if r["date"] >= today.isoformat()]


def collect_edmonton_city(ctx, cfg, today):
    page = ctx.new_page()
    page.goto(EDM_PAGE, wait_until="domcontentloaded", timeout=45000)
    links = re.findall(r'docs\.google\.com/document/d/([\w-]+)/export\?format=pdf"[^>]*>\s*(?:<[^>]+>\s*)*([^<]+)<', page.content())
    page.close()
    names = {t.strip(): gid for gid, t in links}
    ids = {"skate": names.get("Drop-in Skate Schedule", EDM_DOCS["skate"]),
           "shinny": names.get("Shinny Hockey Schedule", EDM_DOCS["shinny"]),
           "dca": names.get("Downtown Community Arena Drop-in Skate Schedule", EDM_DOCS["dca"])}
    docs = {}
    for k, gid in ids.items():
        r = ctx.request.get(f"https://docs.google.com/document/d/{gid}/export?format=html", timeout=45000)
        if r.status != 200:
            raise RuntimeError(f"{k} schedule: HTTP {r.status}")
        docs[k] = r.text()
        dump(f"edm_{k}.html", docs[k])
    head = " ".join(paras(re.sub(r"<table.*?</table>", "", docs["skate"], flags=re.S)))
    m = re.search(r"DROP-IN PROGRAM SCHEDULE \| (\w+ \d{4}).*?(\w+ \d{1,2}) to (\w+ \d{1,2}), (\d{4})", head)
    if not m:
        raise RuntimeError("skate schedule: no season dates found")
    season, d_from, d_to, year = m.groups()
    valid_to = dt.datetime.strptime(f"{d_to} {year}", "%B %d %Y").date()
    unknown = set()
    rows = parse_edm_weekly(docs["skate"], cfg, today, unknown) + parse_edm_weekly(docs["shinny"], cfg, today, unknown)
    if unknown:
        print(f"  City of Edmonton: arenas not on the page yet, skipped: {sorted(unknown)}", file=sys.stderr)
    dca = parse_edm_month(docs["dca"], cfg, today)
    if dca is None:
        dca = [r for r in cfg["snapshot"] if r["rink"] == "Downtown Community Arena" and r.get("date", "") >= today.isoformat()]
        print("  City of Edmonton: Downtown Community Arena month not found; kept its existing dates", file=sys.stderr)
    return rows + dca, {"valid_to": valid_to.isoformat(),
                        "note": f"City of Edmonton {season.split()[0].lower()} drop-in schedule ({d_from[:3]} {d_from.split()[1]} – {d_to[:3]} {d_to.split()[1]}, {year})"}


# ---------- Spruce Grove (weekly pattern from the Public Ice Programs page) ----------

SG_PAGE = "https://www.sprucegrove.org/community/sports-recreation/public-ice-programs/"
SG_RINKS = {"Stu Barnes": "Stu Barnes Arena (Agrena)", "Grant Fuhr": "Grant Fuhr Arena (Agrena)",
            "Brett Ryan": "Cst. Brett Ryan Community Arena (Heavy Metal Place)", "Thompson Family": "Thompson Family Arena (Heavy Metal Place)"}
SG_ADDR = {"Agrena": "Agrena, Spruce Grove", "Heavy Metal Place": "50 Westwind Dr, Spruce Grove"}
SG_DAYS = {"sunday": "Sun", "monday": "Mon", "tuesday": "Tue", "wednesday": "Wed", "thursday": "Thu", "friday": "Fri", "saturday": "Sat"}


def sg_kind(program):
    p = program.lower()
    if "shinny" in p:
        return "Drop-in Hockey", "Adult Shinny", "18+", "sgReg"
    if "stick" in p:
        return "Stick & Puck", "Stick & Puck", "All ages", "sgReg"
    if "senior" in p:
        return "Adult Public Skate", "Seniors Skate & Coffee", "60+", "sgSenior"
    if "skate" in p:
        return "Public Skate", "Public Skate" + (" (school PD day)" if "pd day" in p else ""), "All ages", "sgFree"
    return None


def parse_sprucegrove(table, text, today):
    """table: the program table as the browser sees it (a list of rows, each a list of cell texts); text: page text."""
    if len(table) < 3:
        raise RuntimeError("no program table")
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"pause during .*?from (\w+ \d{1,2}), (\d{4}),? through (\w+ \d{1,2}), (\d{4})", text)
    closure = []
    if m:
        a = dt.datetime.strptime(f"{m.group(1)} {m.group(2)}", "%B %d %Y").date()
        b = dt.datetime.strptime(f"{m.group(3)} {m.group(4)}", "%B %d %Y").date()
        closure = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
    season_start = dt.date(today.year if today.month >= 7 else today.year - 1, 10, 1)
    rows = []
    for tr in table[1:]:
        cs = [[re.sub(r"\s+", " ", x).replace("\u200b", "").strip() for x in c.split("\n") if x.strip()] for c in tr]
        if len(cs) < 4:
            continue
        program, surface, when = " ".join(cs[0]), " ".join(cs[1]), cs[2]
        fee = "; ".join(x.replace("GOALIES: FREE", "goalies free") for x in cs[3] if not re.search(r"regist|online", x, re.I))
        kind = sg_kind(program)
        rink = next((v for k, v in SG_RINKS.items() if k in surface), None)
        if not kind or not rink:
            continue
        ty, se, ages, bk = kind
        cost = "Free" if fee.lower().startswith("free") else fee
        addr = SG_ADDR["Agrena" if "Agrena" in rink else "Heavy Metal Place"]
        days, date = [], None
        for line in when:
            sp = span(line)
            dm = re.match(r"(\w+day),? (\w{3})\w*\.? (\d{1,2})", line)
            if dm:     # a single date ('Friday, Jan. 29')
                mo = MON.index(dm.group(2)[:3]) + 1
                date = dt.date(season_start.year + (1 if mo < 7 else 0), mo, int(dm.group(3)))
            else:      # 'Mondays, Tuesdays, Thursdays' (the time may be on the same line)
                days = [v for k, v in SG_DAYS.items() if k in line.lower()] or (days if sp else [])
            if sp and date:
                if date >= today:
                    rows.append(sg_row(DAYS[date.weekday()], sp, ty, se, rink, ages, cost, bk, addr, "", date.isoformat()))
                date = None
            elif sp and days:
                for d in days:
                    off = [c for c in closure if DAYS[c.weekday()] == d and c >= today]
                    rows.append(sg_row(d, sp, ty, se, rink, ages, cost, bk, addr, cancel_note(off)))
    return rows


def sg_row(day, sp, ty, se, rink, ages, cost, bk, addr, notes, date=None):
    r = {"day": day, "start": sp[0], "end": sp[1], "type": ty, "session": se, "rink": rink, "city": "Spruce Grove", "ages": ages,
         "cost": cost, "booking": {"sgReg": "Register online (spots open a month at a time)", "sgFree": "Free, no registration",
                                    "sgSenior": "Pre-registration recommended"}[bk],
         "bk": bk, "notes": notes, "address": addr, "priv": False, "link": ""}
    if date:
        r["date"] = date
    return r


def collect_sprucegrove(ctx, cfg, today):
    page = ctx.new_page()
    page.goto(SG_PAGE, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(1500)
    table = page.eval_on_selector_all("table tr", "trs => trs.map(tr => [...tr.cells].map(td => td.innerText))")
    text = page.locator("body").inner_text()
    page.close()
    dump("sprucegrove.json", json.dumps({"table": table, "text": text}, ensure_ascii=False, indent=1))
    return parse_sprucegrove(table, text, today), {"valid_to": dt.date(today.year + (0 if today.month < 7 else 1), 3, 31).isoformat()}


# ---------- Leduc (dated sessions from the Live Leduc list) ----------

LEDUC_LIST = ("https://live.leduc.ca/Leduc/public/Category/ClassList?CategoryGUID=bc7e0d80-3a19-45f6-97af-7b663b8f39f3"
              "&StartDate={d}&Participant=00000000-0000-0000-0000-000000000000")
LEDUC_RINKS = {"Chemco Arena", "Wilhauk Beef Jerky Arena", "Aspen Custom Trailers Arena", "Alexandra Arena"}
LEDUC_ADM = "$9.75 adult drop-in admission (free with LRC membership)"


def leduc_kind(name):
    n = name.lower()
    if "shinny" in n:
        return "Drop-in Hockey", ("18+" if "adult" in n else "Youth"), "ldBook"
    if "stick" in n:
        ages = "18+" if "adult" in n else "Kids" if "child" in n else "Youth" if "youth" in n else "All ages"
        return "Stick & Puck", ages, "ldBook"
    if "free" in n or "everybody gets to play" in n:
        return "Public Skate", "All ages", "ldFree"
    if "preschool" in n or "parent" in n or "tot" in n:
        return "Family Skate", "Preschool with an adult", "ldDrop"
    if "adult" in n:
        return "Adult Public Skate", "18+", "ldDrop"
    if "figure" in n:
        return "Figure Skating", "All ages", "ldDrop"
    if "skate" in n:
        return "Public Skate", "All ages", "ldDrop"
    return None


def parse_leduc_day(page_html, day):
    """One day of the Live Leduc list -> rows. The desktop table has one <tr> per session."""
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", page_html, re.S):
        cs = [" ".join(x for x in paras(c) if x) for c in cells(tr)]
        if len(cs) < 4:
            continue
        sp, name, rink = span(cs[1]), cs[2].strip(), cs[3].strip()
        if not sp or rink not in LEDUC_RINKS:
            continue
        kind = leduc_kind(name)
        if not kind:
            continue
        ty, ages, bk = kind
        rows.append({"date": day.isoformat(), "day": DAYS[day.weekday()], "start": sp[0], "end": sp[1], "type": ty, "session": name,
                     "rink": rink, "city": "Leduc", "ages": ages, "cost": "Free" if bk == "ldFree" else LEDUC_ADM,
                     "booking": "Pre-book 73 hours ahead in the Live Leduc app or by phone" if bk == "ldBook" else "Drop-in with admission",
                     "bk": bk, "notes": "", "address": "4330 Black Gold Dr, Leduc" if rink != "Alexandra Arena" else "Alexandra Park, Leduc",
                     "priv": False, "link": ""})
    return rows


def collect_leduc(ctx, cfg, today):
    page = ctx.new_page()
    rows, seen = [], 0
    for i in range(7):
        d = today + dt.timedelta(days=i)
        page.goto(LEDUC_LIST.format(d=d.isoformat()), wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1200)
        src = page.content()
        dump(f"leduc_{d}.html", src)
        if "Date" not in src or "ClassList" not in src:
            raise RuntimeError(f"{d}: the list did not load")
        seen += 1
        rows += parse_leduc_day(src, d)
    page.close()
    types = sorted({r["type"] for r in cfg["snapshot"] if r["city"] == "Leduc"} | {r["type"] for r in rows})
    cover = [{"rink": rk, "types": types, "from": today.isoformat(), "to": (today + dt.timedelta(days=6)).isoformat()}
             for rk in sorted(LEDUC_RINKS | {"Leduc Recreation Centre"})]   # the PDF pattern doesn't say which LRC rink
    return rows, cover


# ---------- run ----------

def main():
    from playwright.sync_api import sync_playwright
    now = dt.datetime.now(TZ)
    today = now.date()
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    failed, live_rows, cover = [], [], []
    old_live = cfg.get("live", {"checked": "", "cover": [], "rows": []})
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 1000}, timezone_id="America/Edmonton")
        for city, fn, minimum in [("Edmonton", collect_edmonton_city, 60), ("Spruce Grove", collect_sprucegrove, 4)]:
            try:
                rows, meta = fn(ctx, cfg, today)
                if len(rows) < minimum:
                    raise RuntimeError(f"only {len(rows)} sessions found (expected at least {minimum})")
                cfg["snapshot"] = [r for r in cfg["snapshot"] if r["city"] != city] + rows
                cfg.setdefault("valid_to", {})[city] = meta["valid_to"]
                if meta.get("note"):
                    cfg["schedule_note"] = meta["note"]
                print(f"{city}: {len(rows)} weekly/dated sessions, schedule to {meta['valid_to']}")
            except Exception as e:
                failed.append(city)
                print(f"{city}: FAILED ({e}); kept the times already on the page", file=sys.stderr)
        try:
            rows, c = collect_leduc(ctx, cfg, today)
            live_rows += rows; cover += c
            print(f"Leduc: {len(rows)} dated sessions, {len(c)} rinks covered")
        except Exception as e:
            failed.append("Leduc")
            print(f"Leduc: FAILED ({e}); the weekly pattern shows instead", file=sys.stderr)
        b.close()
    if DEBUG:
        for r in sorted(live_rows, key=lambda r: (r["date"], r["start"])):
            print(f"   {r['date']} {r['start']//60}:{r['start']%60:02d}-{r['end']//60}:{r['end']%60:02d} {r['rink'][:24]:24} {r['type']:18} {r['session']}")
    if len(failed) == 3:
        print("Nothing collected; leaving the Edmonton page unchanged.", file=sys.stderr)
        sys.exit(1)
    live_rows.sort(key=lambda r: (r["date"], r["start"], r["rink"]))
    cfg["live"] = {"checked": now.strftime("%Y-%m-%dT%H:%M") if cover else old_live.get("checked", ""), "cover": cover, "rows": live_rows}
    cfg["snapshot"].sort(key=lambda r: (r["city"], r.get("date", ""), DAYS.index(r["day"]), r["start"], r["rink"]))
    if "Edmonton" not in failed:
        cfg["checked"] = f"{MON[today.month - 1]} {today.day}, {today.year}"
    CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote tools/regions/edmonton.json. Failed sources: {failed or 'none'}")


if __name__ == "__main__":
    main()
