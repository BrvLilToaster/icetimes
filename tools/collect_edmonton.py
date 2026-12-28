"""Daily collector for the Edmonton region page (icetimes.ca/edmonton): the same idea as tools/collect.py,
for the Edmonton-area sources. It writes into tools/regions/edmonton.json; tools/build_region.py then builds the page.

Read-only: it only loads public pages and documents. It never signs in, registers, books or adds to a cart.

Sources:
  Weekly patterns (rebuilt each run from the published schedule; kept as they were if a source fails or looks wrong)
    City of Edmonton - the City's printable drop-in schedules, which are public Google Docs linked from
                       edmonton.ca/drop-in-programs-activities (skate, shinny, Downtown Community Arena month)
    Spruce Grove     - the Public Ice Programs page
    Fort Saskatchewan - the Dow Centennial Centre arena page of the City's drop-in schedule PDF, read by word
                       position (weekday columns x activity rows); the season PDF is picked by its 'Effective' dates
  Dated sessions (next 7 days, the LIVE block, like the Lower Mainland collector)
    Leduc            - the Live Leduc arena activity list, one page per day. Where it has checked a rink and
                       type, the page shows those real sessions instead of the weekly pattern; if it fails, the
                       weekly pattern from Leduc's PDF (already in edmonton.json) shows instead.
    Beaumont         - the Click-it drop-in programs (public skate, adult shinny, stick & puck), one page per day.
  A dated source that fails keeps the sessions its last good run found.

Run:  python3 tools/collect_edmonton.py      (needs: pip install playwright pdfplumber; playwright install chromium)
      COLLECT_DEBUG=debug python3 tools/collect_edmonton.py   also saves what each source looked like.
"""
import datetime as dt, html as htmllib, json, os, re, sys, zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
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


def note_dates(note, today):
    """'Cancelled Dec 21 & 28, Jan 4' (or 'Sept 7, Dec  25, Dec 26') -> dates still to come."""
    out, mon = [], None
    for tok in re.findall(r"[A-Z][a-z]{2}|\d{1,2}", note.replace("Cancelled", "")):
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
    return out


def merge_cancel(note, dates, today):
    """Add dates to a row's 'Cancelled ...' note, keeping any other note text."""
    if not dates:
        return note
    m = re.match(r"(Cancelled [^;]*)(;.*)?$", note or "")
    if m:
        return cancel_note(note_dates(m.group(1), today) + dates) + (m.group(2) or "")
    return cancel_note(dates) + ("; " + note if note else "")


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
    # "PROGRAMMING IS NOT OFFERED ON STATUTORY HOLIDAYS (No programming on Sept 7, ..., Dec 25, Dec 26)": cancel every
    # City session on those days, plus New Year's Day (a statutory holiday the fall schedule ends just before).
    stat = re.search(r"no program(?:ming|s) on ([^)]*)\)", head, re.I)
    stat_days = note_dates(f"Cancelled {stat.group(1)}", today) if stat else []
    stat_days += [dt.date(today.year + (1 if today.month >= 7 else 0), 1, 1)]
    for r in rows:
        r["notes"] = merge_cancel(r.get("notes", ""), [d for d in stat_days if d >= today and DAYS[d.weekday()] == r["day"]], today)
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


# ---------- Beaumont (dated sessions from Click-it, one page per program and day) ----------

BM_BASE = "https://www.clickit.beaumont.ab.ca"
BM_PROGRAMS = {  # Click-it program code -> (type, session, ages, label)
    "CMDIPS": ("Public Skate", "Public Skate", "All ages", "bmDrop"),
    "CMKNRRCDIPS": ("Public Skate", "Public Skate", "All ages", "bmDrop"),
    "CMKAS": ("Drop-in Hockey", "Adult Shinny", "18+", "bmDrop"),
    "CMDISP": ("Stick & Puck", "Stick & Puck", "All ages", "bmDrop"),
    "CMKNRRCDISP": ("Stick & Puck", "Stick & Puck", "All ages", "bmDrop"),
    "CMKNRRCDIFSP": ("Stick & Puck", "Female Stick & Puck", "Women & girls", "bmDrop"),
}
BM_RINKS = {"Ken Nichol Regional Recreation Centre": ("Ken Nichol Regional Recreation Centre", "5303 50 St, Beaumont"),
            "Beaumont Sport and Recreation Centre": ("Beaumont Sport & Recreation Centre", "5001 Rue Eaglemont, Beaumont")}


def parse_beaumont_day(page_html, day, prog):
    ty, se, ages, bk = prog
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", page_html, re.S):
        cs = [" ".join(x for x in paras(c) if x) for c in cells(tr)]
        if len(cs) < 5:
            continue
        sp, venue = span(cs[0]), cs[4].strip()
        if not sp or venue not in BM_RINKS:
            continue
        rink, addr = BM_RINKS[venue]
        free = "public skate" in cs[1].lower() and "KNRRC" in cs[1]
        rows.append({"date": day.isoformat(), "day": DAYS[day.weekday()], "start": sp[0], "end": sp[1], "type": ty,
                     "session": se + (f" ({cs[3].replace('KNRRC ', '')})" if "Arena" in cs[3] and "KNRRC" in cs[3] else ""),
                     "rink": rink, "city": "Beaumont", "ages": ages,
                     "cost": "Free (community-sponsored)" if free else "BSRC/KNRRC daily admission or membership",
                     "booking": "Drop-in; check in at Guest Services", "bk": "bmFree" if free else bk, "notes": "",
                     "address": addr, "priv": False, "link": ""})
    return rows


def collect_beaumont(ctx, cfg, today):
    page = ctx.new_page()
    rows = []
    for code, prog in BM_PROGRAMS.items():
        page.goto(f"{BM_BASE}/BEAUMONT/public/booking/classes/{code}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)
        src = page.content()
        m = re.search(r'/BEAUMONT/public/booking/classes/([0-9a-f-]{36})\?StartDate=', src)
        if not m:
            raise RuntimeError(f"{code}: program page did not load")
        dump(f"beaumont_{code}_{today}.html", src)
        rows += parse_beaumont_day(src, today, prog)
        for i in range(1, 7):
            d = today + dt.timedelta(days=i)
            page.goto(f"{BM_BASE}/BEAUMONT/public/booking/classes/{m.group(1)}?StartDate={d}&EndDate={d}"
                      "&Participant=00000000-0000-0000-0000-000000000000", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(900)
            src = page.content()
            if "StartDate=" not in src:
                raise RuntimeError(f"{code} {d}: the list did not load")
            dump(f"beaumont_{code}_{d}.html", src)
            rows += parse_beaumont_day(src, d, prog)
    page.close()
    cover = [{"rink": rk, "types": ["Public Skate", "Drop-in Hockey", "Stick & Puck"], "from": today.isoformat(),
              "to": (today + dt.timedelta(days=6)).isoformat()} for rk, _ in BM_RINKS.values()]
    return rows, cover


# ---------- Fort Saskatchewan (weekly pattern from the Dow Centennial Centre arena schedule PDF) ----------

FS_PAGE = "https://www.fortsask.ca/recreation-parks/program-registrations-drop-in-classes/"
FS_RINK, FS_ADDR = "Dow Centennial Centre (Sherritt-CEP Arena)", "8700 84 St, Fort Saskatchewan"
FS_ADM = "DCC daily admission or membership"
FS_KINDS = {  # activity label in the PDF -> (type, session, ages, label)
    "FREE Public Skating": ("Public Skate", "FREE Public Skate", "All ages", "fsFree"),
    "Public Skate": ("Public Skate", "Public Skate", "All ages", "fsDrop"),
    "Preschool Puck & Play": ("Family Skate", "Preschool Puck & Play", "Ages 7 & under with an adult", "fsDrop"),
    "Child Shinny": ("Drop-in Hockey", "Child Shinny", "Ages 8–12", "fsDrop"),
    "Youth Shinny": ("Drop-in Hockey", "Youth Shinny", "Ages 13–17", "fsDrop"),
    "Adult Shinny": ("Drop-in Hockey", "Adult Shinny", "18+", "fsDrop"),
    "Family Skills & Drills": ("Stick & Puck", "Family Skills & Drills", "Families, kids 14 & under", "fsDrop"),
    "Stick & Puck": ("Stick & Puck", "Stick & Puck", "Ages 8+", "fsDrop"),
    "Spontaneous Use (no shinny)": ("Stick & Puck", "Spontaneous Use (sticks & pucks optional)", "All ages", "fsDrop"),
    "Figure Skating": ("Figure Skating", "Figure Skating", "All ages", "fsDrop"),
}
FS_DAYS = {"SUNDAY": "Sun", "MONDAY": "Mon", "TUESDAY": "Tue", "WEDNESDAY": "Wed", "THURSDAY": "Thu", "FRIDAY": "Fri", "SATURDAY": "Sat"}
DATE_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b")


def fs_season(text, today):
    """'Effective September 1 - December 31' -> (start, end) dates around today (the PDF gives no year)."""
    m = re.search(r"Effective (\w+ \d{1,2}) - (\w+ \d{1,2})", text)
    if not m:
        return None
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        a = dt.datetime.strptime(f"{m.group(1)} {y}", "%B %d %Y").date()
        b = dt.datetime.strptime(f"{m.group(2)} {y + (1 if dt.datetime.strptime(m.group(2) + ' 2000', '%B %d %Y').month < a.month else 0)}", "%B %d %Y").date()
        if b >= today and a <= today + dt.timedelta(days=60) and (best is None or a < best[0]):
            best = (a, b)
    return best


def fs_dates(text, season):
    """'Oct 28, Nov 25, Dec 23' / 'Omit Sep 5,12,26, Dec 21 & 28' -> dates (a day number keeps the last month named)."""
    out, m = [], None
    for tok in re.findall(r"[A-Z][a-z]{2}|\d{1,2}", text):
        if tok in MON:
            m = MON.index(tok) + 1
        elif m:
            y = season[0].year if m >= season[0].month else season[1].year
            try:
                out.append(dt.date(y, m, int(tok)))
            except ValueError:
                pass
    return out


def parse_fortsask_page(page, season, today):
    """One 'Drop-in Arena Schedule' page, read by word position: weekday columns x activity rows."""
    words = page.extract_words(extra_attrs=["size"])
    heads = [w for w in words if w["text"] in FS_DAYS]
    if len(heads) < 7:
        return []
    heads.sort(key=lambda w: w["x0"])
    centers = [(w["x0"] + w["x1"]) / 2 for w in heads]
    left = centers[0] - (centers[1] - centers[0]) / 2     # Sunday's text can start left of its heading
    head_bottom = max(w["bottom"] for w in heads)
    bounds = [left] + [(centers[i] + centers[i + 1]) / 2 for i in range(6)] + [9999]
    body = [w for w in words if w["top"] > head_bottom + 1 and not w["text"].startswith("Schedule")]
    foot = min([w["top"] for w in words if w["text"] == "Schedule" and w["top"] > head_bottom] or [9999])
    body = [w for w in body if w["top"] < foot - 1]
    # activity labels in the left column, joined line by line
    lab_words = sorted([w for w in body if (w["x0"] + w["x1"]) / 2 < left], key=lambda w: (round(w["top"]), w["x0"]))
    labels = []
    for w in lab_words:
        if labels and w["top"] - labels[-1]["bottom"] < 4:
            labels[-1]["text"] += " " + w["text"]; labels[-1]["bottom"] = max(labels[-1]["bottom"], w["bottom"])
            labels[-1]["tops"].append(w["top"])
        else:
            labels.append({"text": w["text"], "top": w["top"], "bottom": w["bottom"], "tops": [w["top"]]})
    for l in labels:
        l["text"] = re.sub(r"\s+", " ", l["text"].replace("( ", "(")).strip()
        l["mid"] = sum(l["tops"]) / len(l["tops"])
    if not labels:
        return []
    cuts = [(labels[i]["mid"] + labels[i + 1]["mid"]) / 2 for i in range(len(labels) - 1)] + [9999]
    stat = []
    m = re.search(r"STAT Holiday Schedule in effect ([^.]+)\.", " ".join(w["text"] for w in words))
    if m:
        stat = [d for d in fs_dates(m.group(1).replace("&", ","), season) if d >= today]
    rows = []
    for li, lab in enumerate(labels):
        kind = FS_KINDS.get(lab["text"])
        lo = cuts[li - 1] if li else head_bottom
        hi = cuts[li]
        if not kind:
            continue
        for ci in range(7):
            day = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][ci]
            cw = [w for w in body if lo <= (w["top"] + w["bottom"]) / 2 < hi and bounds[ci] <= (w["x0"] + w["x1"]) / 2 < bounds[ci + 1]]
            lines = []
            for w in sorted(cw, key=lambda w: (round(w["top"]), w["x0"])):
                if lines and abs(w["top"] - lines[-1]["top"]) < 2.5:
                    lines[-1]["text"] += " " + w["text"]
                else:
                    lines.append({"text": w["text"], "top": w["top"], "small": w["size"] < 6})
            sessions, pending, omit_open = [], [], False
            for ln in lines:
                t = ln["text"]
                if ln["small"]:
                    if t.lower().startswith("omit") or omit_open:
                        omit_open = True
                        if sessions:
                            sessions[-1]["omit"] += " " + t
                    continue
                omit_open = False
                sp = span(t)
                if sp:
                    dm = re.match(r"\s*([A-Z][a-z]{2}\s+\d{1,2})\s*:", t)
                    if dm:
                        sessions.append({"sp": sp, "dates": fs_dates(dm.group(1), season), "omit": "", "where": ""})
                    else:
                        sessions.append({"sp": sp, "dates": pending, "omit": "", "where": ""})
                    pending = []
                elif t.startswith("@"):
                    if sessions:
                        sessions[-1]["where"] = t[1:].strip()
                else:
                    pending += fs_dates(t, season) if DATE_RE.search(t) else []
            ty, se, ages, bk = kind
            for ss in sessions:     # a one-off date at the same time as the weekly session replaces it that day
                if ss["dates"]:
                    for w in sessions:
                        if not w["dates"] and w["sp"] == ss["sp"]:
                            w["omit"] += " " + " ".join(f"{MON[d.month - 1]} {d.day}" for d in ss["dates"])
            for ss in sessions:
                base = {"start": ss["sp"][0], "end": ss["sp"][1], "type": ty, "session": se, "rink": FS_RINK, "city": "Fort Saskatchewan",
                        "ages": ages, "cost": "Free" if bk == "fsFree" else FS_ADM, "booking": "Drop-in; pay admission at the DCC",
                        "bk": bk, "priv": False, "link": "", "address": FS_ADDR}
                if ss["where"]:
                    base["rink"], base["address"] = f"{ss['where']}, Fort Saskatchewan", f"{ss['where']}, Fort Saskatchewan"
                if ss["dates"]:
                    for d in ss["dates"]:
                        if d >= today:
                            rows.append(dict(base, day=DAYS[d.weekday()], date=d.isoformat(), notes=""))
                else:
                    off = [d for d in fs_dates(ss["omit"].replace("&", ","), season) if d >= today]
                    off += [d for d in stat if DAYS[d.weekday()] == day]
                    rows.append(dict(base, day=day, notes=cancel_note([d for d in off if season[0] <= d <= season[1]])))
    return rows


def collect_fortsask(ctx, cfg, today):
    import io, pdfplumber
    page = ctx.new_page()
    page.goto(FS_PAGE, wait_until="domcontentloaded", timeout=45000)
    links = sorted(set(re.findall(r'href="([^"]+drop-in-schedules[^"]*\.pdf)"', page.content())))
    page.close()
    if not links:
        raise RuntimeError("no drop-in schedule PDFs linked")
    best = None
    for url in links:
        from urllib.parse import urljoin
        r = ctx.request.get(urljoin(FS_PAGE, url.replace("&amp;", "&")), timeout=60000)   # links can be relative
        if r.status != 200:
            continue
        pdf = pdfplumber.open(io.BytesIO(r.body()))
        pages = [pg for pg in pdf.pages if "Drop-in Arena Schedule" in (pg.extract_text() or "")]
        if not pages:
            continue
        season = fs_season(pages[0].extract_text() or "", today)
        if season and (best is None or season[0] < best[0][0]):
            best = (season, pages, url)
    if not best:
        raise RuntimeError("no current arena schedule in the PDFs")
    season, pages, url = best
    rows = []
    for pg in pages:
        rows += parse_fortsask_page(pg, season, today)
    return rows, {"valid_to": season[1].isoformat()}


# ---------- run ----------

# ---------- St. Albert (dated sessions from the City's drop-in list, one page per day) ----------

SA_BROWSE = "https://activity.stalbert.ca/cosa/public/category/browse/recdi"
SA_SERVUS = ("Servus Place", "400 Campbell Rd, St. Albert", 53.6497, -113.6405)
SA_KINEX = ("Kinex Arena", "Kinex Arena, St. Albert", 53.6356, -113.6370)
SA_ADM = "Servus Place drop-in admission or membership"
SA_DAYS = 14


def sa_rink(loc, name):
    """Location in St. Albert's list (or a rink named in the session title) -> (rink, address, lat, lon); None if not ice."""
    if "kinex" in f"{loc} {name}".lower():
        return SA_KINEX
    if loc.strip().lower() == "leisure ice":
        return ("Leisure Ice (Servus Place)",) + SA_SERVUS[1:]
    if re.search(r"arena", loc, re.I):
        return (f"{loc.strip()} (Servus Place)",) + SA_SERVUS[1:]
    return None


def sa_kind(name):
    n = name.lower()
    ages = (re.search(r"(\d{1,2}\s*-\s*\d{1,2}|\d{1,2}\+)", name) or [None])[0]
    if "hockey" in n or "shinny" in n:
        return "Drop-in Hockey", re.sub(r"\s*-\s*(players|goalies)\s*$", "", name, flags=re.I), (ages or "Adults"), "saBook"
    if "stick" in n and "puck" in n:
        return "Stick & Puck", name.replace(" Drop-In", ""), ("Preschool" if "preschool" in n else ages or "All ages"), "saDrop"
    if "leisure ice" in n:
        return "Public Skate", "Leisure Ice (open skating)", "All ages", "saDrop"
    if "parent" in n or "tot" in n:
        return "Family Skate", name, "Preschool with an adult", "saDrop"
    if "adult" in n and "skat" in n:
        return "Adult Public Skate", name, ages or "18+", "saDrop"
    if "skat" in n:
        return "Public Skate", name, "All ages", "saDrop"
    return None


def collect_stalbert(ctx, cfg, today):
    import cosa
    page = ctx.new_page()
    tpl = cosa.browse_to_list(page, SA_BROWSE)
    got = cosa.collect_days(page, tpl, today, SA_DAYS, dump=(lambda n, t: dump(f"stalbert_{n}", t)) if DEBUG else None)
    page.close()
    rows = {}
    for d, items in got.items():
        for name, a, b, loc, avail in items:
            k = sa_kind(name)
            rk = sa_rink(loc, name) if k else None
            if not (k and rk):
                continue
            ty, se, ages, bk = k
            key = (d, a, b, rk[0], ty, se)
            free = rk[0] == "Kinex Arena" or "santa" in name.lower()
            rows[key] = {"date": d.isoformat(), "day": DAYS[d.weekday()], "start": a, "end": b, "type": ty, "session": se,
                         "rink": rk[0], "city": "St. Albert", "ages": ages, "cost": "Free" if free else SA_ADM,
                         "booking": ("Book a player or goalie spot online (up to 7 days ahead)" if bk == "saBook" else
                                     "Drop-in; no need to book"), "bk": "saFree" if free and bk != "saBook" else bk,
                         "notes": "Goalies book a separate goalie spot" if ty == "Drop-in Hockey" else "", "address": rk[1],
                         "priv": False, "link": "", **({"full": True} if avail == "full" else {})}
            cfg["rinks"].setdefault(rk[0], [rk[2], rk[3]])
    out = list(rows.values())
    rinks = sorted({r["rink"] for r in out} | {r["rink"] for r in cfg.get("live", {}).get("rows", []) if r["city"] == "St. Albert"})
    types = ["Public Skate", "Adult Public Skate", "Family Skate", "Stick & Puck", "Drop-in Hockey"]
    cover = [{"rink": rk, "types": types, "from": today.isoformat(), "to": (today + dt.timedelta(days=SA_DAYS - 1)).isoformat()}
             for rk in rinks]
    return out, cover


# ---------- Strathcona County / Sherwood Park (dated sessions from the County's public skating calendar) ----------

SC_FEED = "https://www.trumba.com/calendars/skating.json"     # the calendar on strathcona.ca/.../skating-shinny-hockey
SC_PAGE = "https://www.strathcona.ca/recreation-events/activities/skating-shinny-hockey/"
SC_DAYS = 14
SC_PLACES = [  # words in the event's location -> (rink, address, lat, lon)
    ("millennium", ("Millennium Place", "2000 Premier Way, Sherwood Park", 53.5402, -113.2950)),
    ("glen allan", ("Glen Allan Recreation Complex", "199 Georgian Way, Sherwood Park", 53.5297, -113.3140)),
    ("ardrossan", ("Ardrossan Recreation Complex", "53360 Range Rd 214, Ardrossan", 53.5547, -113.1415)),
    ("olympiette", ("Strathcona Olympiette Centre", "Strathcona Olympiette Centre, Sherwood Park", 53.5560, -113.3010)),
    ("sherwood park arena", ("Sherwood Park Arena and Sports Centre", "2015 Oak St, Sherwood Park", 53.5535, -113.3065)),
    ("broadmoor", ("Broadmoor Arena", "2100 Oak St, Sherwood Park", 53.5545, -113.3060)),
    ("moyer", ("Moyer Recreation Centre", "Moyer Recreation Centre, Sherwood Park", 53.5390, -113.2870)),
]
SC_ADM = "Facility admission or Active Pass"


def sc_kind(title):
    t = title.lower()
    if "ringette" in t:
        return "Drop-in Hockey", "Ringette Shinny", "15+", "scBook"
    if "shinny" in t or "hockey" in t:
        return "Drop-in Hockey", "Shinny Hockey", "15+", "scBook"
    if "stick" in t:
        return "Stick & Puck", "Stick and Skate", "All ages", "scBook"
    if "puck and play" in t:
        return "Family Skate", "Puck and Play", "Up to 5 with an adult", "scDrop"
    if "skill" in t:
        return None                          # coached-style practice ice, not a drop-in skate
    if "figure" in t:
        return "Figure Skating", "Figure Skating", "All ages", "scDrop"
    clean = re.sub(r"\s*[-–]\s*(free( skate)?|register on reconline)\s*$|\s+free$", "", title.strip(), flags=re.I).strip()
    if "senior" in t or "55+" in t or "adult" in t:
        return "Adult Public Skate", clean, "55+" if ("senior" in t or "55" in t) else "18+", "scDrop"
    if "skat" in t:
        return "Public Skate", clean, "All ages", "scDrop"
    return None


def sc_when(v):
    """Trumba date-time ('2026-12-14T09:00:00' or with an offset) -> (date, minutes)."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})", v or "")
    return (dt.date.fromisoformat(m.group(1)), int(m.group(2)) * 60 + int(m.group(3))) if m else (None, None)


def collect_strathcona(ctx, cfg, today):
    # The feed returns ~200 events (about 5 days) per call: ask for the 14 days a few days at a time.
    events, seen = [], set()
    for k in range(0, SC_DAYS, 4):
        start = (today + dt.timedelta(days=k)).strftime("%Y%m%d")
        r = ctx.request.get(f"{SC_FEED}?startdate={start}&days=4", timeout=45000)
        if r.status != 200:
            raise RuntimeError(f"calendar feed: HTTP {r.status}")
        dump(f"strathcona_{start}.json", r.text())
        got = r.json()
        if isinstance(got, dict):
            got = got.get("events") or got.get("items") or []
        for ev in got:
            key = (ev.get("eventID"), ev.get("startDateTime"))
            if key not in seen:
                seen.add(key)
                events.append(ev)
    last = today + dt.timedelta(days=SC_DAYS - 1)
    rows, unknown = {}, set()
    for ev in events:
        title = htmllib.unescape(str(ev.get("title") or ev.get("eventTitle") or "")).strip()
        d, a = sc_when(ev.get("startDateTime") or ev.get("startDate"))
        d2, b = sc_when(ev.get("endDateTime") or ev.get("endDate"))
        if not d or not (today <= d <= last):
            continue
        if d2 != d:
            b = 1440
        loc = re.sub(r"<[^>]+>", " ", htmllib.unescape(str(ev.get("location") or "")))
        place = next((p for k, p in SC_PLACES if k in (loc + " " + title).lower()), None)
        k = sc_kind(title)
        if not k:
            continue
        if not place:
            unknown.add(loc.strip()[:60])
            continue
        if ev.get("canceled") or re.search(r"\bcancel", title, re.I):
            continue
        ty, se, ages, bk = k
        free = bool(re.search(r"\bfree\b", title, re.I))
        if free and bk != "scBook":
            bk = "scFree"
        if "leisure pond" in title.lower():
            se = "Leisure Pond Skating"
        rows[(d, a, b, place[0], ty, se)] = {
            "date": d.isoformat(), "day": DAYS[d.weekday()], "start": a, "end": b, "type": ty, "session": se,
            "rink": place[0], "city": "Sherwood Park", "ages": ages, "cost": "Free" if free else SC_ADM,
            "booking": ("Pre-book a time slot online (RecOnline), opens 7 a.m. up to 5 days ahead" if bk == "scBook"
                        else "Free drop-in" if bk == "scFree" else "Drop-in with admission"), "bk": bk, "notes": "", "address": place[1],
            "priv": False, "link": ""}
        cfg["rinks"].setdefault(place[0], [place[2], place[3]])
    if unknown:
        print(f"  Strathcona County: locations not on the page yet, skipped: {sorted(unknown)}", file=sys.stderr)
    out = list(rows.values())
    rinks = sorted({r["rink"] for r in out})
    types = ["Public Skate", "Adult Public Skate", "Family Skate", "Stick & Puck", "Drop-in Hockey", "Figure Skating"]
    cover = [{"rink": rk, "types": types, "from": today.isoformat(), "to": last.isoformat()} for rk in rinks]
    return out, cover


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
        for city, fn, minimum in [("Edmonton", collect_edmonton_city, 60), ("Spruce Grove", collect_sprucegrove, 4),
                                  ("Fort Saskatchewan", collect_fortsask, 8)]:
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
        for city, fn in [("Leduc", collect_leduc), ("Beaumont", collect_beaumont), ("St. Albert", collect_stalbert),
                         ("Sherwood Park", collect_strathcona)]:
            try:
                rows, c = fn(ctx, cfg, today)
                live_rows += rows; cover += c
                print(f"{city}: {len(rows)} dated sessions, {len(c)} rinks covered")
            except Exception as e:
                failed.append(city)
                # keep what the last good run found for the days still to come
                keep = [r for r in old_live.get("rows", []) if r["city"] == city and r["date"] >= today.isoformat()]
                live_rows += keep
                cover += [c for c in old_live.get("cover", []) if any(r["rink"] == c["rink"] for r in keep) and c["to"] >= today.isoformat()]
                print(f"{city}: FAILED ({e}); kept {len(keep)} sessions from the last good run", file=sys.stderr)
        b.close()
    if DEBUG:
        for r in sorted(live_rows, key=lambda r: (r["date"], r["start"])):
            print(f"   {r['date']} {r['start']//60}:{r['start']%60:02d}-{r['end']//60}:{r['end']%60:02d} {r['rink'][:24]:24} {r['type']:18} {r['session']}")
    if len(failed) == 7:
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
