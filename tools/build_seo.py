"""Builds the search-friendly pages of icetimes.ca from the schedule inside index.html.

Run from the repository root after index.html's SNAPSHOT or LIVE data changes:
    python3 tools/build_seo.py
The collector (tools/collect.py) runs it after every update, so the pages show the next 7 days:
live times from the booking pages where we read them, and the weekly pattern everywhere else.

It writes:
  <city>/index.html      one page per city   (e.g. burnaby/index.html)
  <type>/index.html      one page per type   (e.g. stick-and-puck/index.html)
  sitemap.xml, robots.txt
and refreshes the "Browse by city / type" links between the SEO-LINKS markers in index.html.
"""
import datetime, html, json, os, re, shutil, zoneinfo
from collections import Counter, defaultdict

REGION_PAGES = ["calgary", "edmonton"]  # region finders built by tools/build_region.py
SITE = "https://icetimes.ca"
GTM = "GTM-TQZZVFGR"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAY_NAME = dict(zip(DAYS, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]))
# type -> (url slug, page heading noun, short plural for descriptions)
TYPES = {
    "Public Skate": ("public-skating", "Public Skating", "public skates"),
    "Adult Public Skate": ("adult-skating", "Adult Public Skating", "adult-only skates"),
    "Family Skate": ("family-skating", "Family & Parent-and-Tot Skating", "family skates"),
    "Youth Skate": ("youth-skating", "Youth & Teen Skating", "youth skates"),
    "Stick & Puck": ("stick-and-puck", "Stick & Puck", "stick & puck sessions"),
    "Drop-in Hockey": ("drop-in-hockey", "Drop-in Hockey & Shinny", "drop-in hockey sessions"),
    "Figure Skating": ("figure-skating", "Figure Skating Practice Ice", "figure skating sessions"),
}
TYPE_COLOR = {"Public Skate": "#2563a8", "Adult Public Skate": "#6d3fb5", "Family Skate": "#1f7a4a", "Youth Skate": "#0f766e",
              "Stick & Puck": "#b45309", "Drop-in Hockey": "#b42318", "Figure Skating": "#a3247a"}

e = lambda s: html.escape(str(s), quote=True)
slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def fmt(m):
    h, mm = divmod(m % 1440, 60)
    ap = "am" if h < 12 else "pm"
    h = h % 12 or 12
    return f"{h}{ap}" if mm == 0 else f"{h}:{mm:02d}{ap}"


def load():
    s = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    rows = json.loads(re.search(r"const SNAPSHOT = (\[.*?\]);\n", s).group(1))
    m = re.search(r"Last updated <b>([^<]+)</b>", s)
    v = re.search(r"const VALID_TO = (\{.*?\});", s, re.S)
    VALID_TO.update(json.loads(v.group(1)) if v else {})
    lv = re.search(r"/\*LIVE\*/const LIVE = (\{.*?\});/\*/LIVE\*/", s, re.S)
    live = json.loads(lv.group(1)) if lv else {"cover": [], "rows": []}
    return s, rows, live, (m.group(1) if m else "")


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def cancelled_on(notes, d):
    """Same rule as the finder: a note like 'Cancelled Dec 2 & 9' cancels those dates."""
    if not notes or not re.search(r"cancel", notes, re.I):
        return False
    for m in re.finditer(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})((?:\s*(?:&|,|and)\s*\d{1,2}\b)*)", notes):
        if m.group(1) == MONTHS[d.month - 1] and d.day in [int(m.group(2))] + [int(x) for x in re.findall(r"\d{1,2}", m.group(3))]:
            return True
    return False


def week_rows(snap, live, start):
    """The next 7 days, exactly as the finder shows them: dated rows read from booking pages where a rink is covered,
    the weekly pattern everywhere else (minus dated cancellations and anything past the city's published schedule)."""
    cover = live.get("cover", [])
    covered = lambda r, iso: any(c["rink"] == r["rink"] and r["type"] in c["types"] and c["from"] <= iso <= c["to"]
                                  and not (c.get("privOnly") and not r.get("priv")) for c in cover)
    out = []
    for k in range(7):
        d = start + datetime.timedelta(days=k)
        iso, dow = d.isoformat(), DAYS[d.weekday()]
        out += [dict(r, date=iso) for r in live.get("rows", []) if r.get("date") == iso]
        out += [dict(r, date=iso) for r in snap if (r["date"] == iso and not (r.get("pre") and covered(r, iso)) if r.get("date") else r["day"] == dow and not covered(r, iso)
                                                     and not (r.get("off") and r["off"][0] <= iso <= r["off"][1])) and not cancelled_on(r.get("notes"), d)
                and not (VALID_TO.get(r["city"]) and iso > VALID_TO[r["city"]])]
    return out


def date_label(iso, short=False):
    d = datetime.date.fromisoformat(iso)
    return f'{d.strftime("%a" if short else "%A")}, {d.strftime("%b")} {d.day}'


SKATES = {"Public Skate", "Family Skate", "Adult Public Skate", "Youth Skate"}
NEXT_WORD = {"Public Skate": "public skate", "Adult Public Skate": "adult skate", "Family Skate": "family skate", "Youth Skate": "youth skate",
             "Stick & Puck": "stick & puck", "Drop-in Hockey": "drop-in hockey", "Figure Skating": "figure skating"}


def next_up(rs, types=None):
    """The next session that hasn't started yet. Search results show the description for days, so it always carries its date."""
    now = datetime.datetime.now(TZ)
    today, nm = now.date().isoformat(), now.hour * 60 + now.minute
    c = [r for r in rs if (types is None or r["type"] in types) and (r["date"] > today or (r["date"] == today and r["start"] > nm))]
    return min(c, key=lambda r: (r["date"], r["start"])) if c else None


def when_txt(r):
    d = datetime.date.fromisoformat(r["date"])
    return f'{d.strftime("%a, %b")} {d.day} at {fmt(r["start"])}'


def checked_txt():
    d = datetime.datetime.now(TZ).date()
    return f'checked {d.strftime("%b")} {d.day}'


def cheap(r):
    """$2 (toonie) or free sessions: the price itself is $2 or free, or the session is named a toonie / $2 skate.
    ("Delta kids free" or "goalies free" inside a longer price doesn't count.)"""
    c, n = (r.get("cost") or "").strip(), (r.get("session") or "")
    return bool(re.match(r"(\$2(?:\.00)?(?![\d.])|free\b)", c, re.I) or re.search(r"toonie|\$2(?![\d.])", n, re.I))


VALID_TO = {}          # city -> last date its published ice schedule covers (from index.html)
UPD = {"ice": None, "gym": None}   # datetime.date of the last ice / gym data refresh
TZ = zoneinfo.ZoneInfo("America/Vancouver")
WD = {d: i for i, d in enumerate(DAYS)}  # Mon=0


def parse_upd(txt):
    try:
        return datetime.datetime.strptime(txt.strip(), "%b %d, %Y").date()
    except Exception:
        return None


def upd_line(d, daily=False):
    """Visible freshness line under each page's heading."""
    if d and daily:
        return (f'<p class="upd">Updated <time datetime="{d.isoformat()}">{d.strftime("%b")} {d.day}, {d.year}</time>'
                f' · the next 7 days · times checked against official booking pages several times a day</p>')
    if not d:
        return '<p class="upd">Refreshed weekly from official schedules</p>'
    nxt = d + datetime.timedelta(days=7)
    return (f'<p class="upd">Updated <time datetime="{d.isoformat()}">{d.strftime("%b")} {d.day}, {d.year}</time>'
            f' · next update by {nxt.strftime("%b")} {nxt.day} · times copied from official city and rink schedules</p>')


def price_of(cost):
    m = re.search(r"\$(\d+(?:\.\d\d)?)", cost or "")
    if m:
        return m.group(1)
    return "0" if re.search(r"\bfree\b", cost or "", re.I) else None


def events_ld(rows, place, upd, city, kind):
    """schema.org Events with a weekly Schedule, one per session (days grouped). kind: 'ice' or 'gym'."""
    if not upd:
        return []
    if rows and rows[0].get("date"):
        return dated_events(rows, place, city)
    end = VALID_TO.get(city) if kind == "ice" else None
    end = datetime.date.fromisoformat(end) if end else upd + datetime.timedelta(days=13)
    groups = defaultdict(list)
    for r in rows:
        name = r["session"]
        groups[(name, r.get("type") or r.get("sport"), r["start"], r["end"], r.get("cost", ""), r.get("ages", ""))].append(r["day"])
    out = []
    for (name, kd, a, b, cost, ages), days in sorted(groups.items(), key=lambda kv: (min(WD[d] for d in kv[1]), kv[0][2])):
        days = sorted(set(days), key=WD.get)
        # next occurrence on/after the refresh date, with the real UTC offset for that day
        first = min(upd + datetime.timedelta(days=(WD[d] - upd.weekday()) % 7) for d in days)
        st = datetime.datetime.combine(first, datetime.time(a // 60 % 24, a % 60), TZ)
        en = datetime.datetime.combine(first, datetime.time(min(b, 1439) // 60, min(b, 1439) % 60), TZ)
        label = kd if kind == "ice" else SPORT_INFO[kd][1]
        ev = {"@type": "Event", "name": name if label.lower() in name.lower() else f"{name} ({label})",
              "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode", "eventStatus": "https://schema.org/EventScheduled",
              "startDate": st.isoformat(), "endDate": en.isoformat(), "location": ev_location(place), "url": ev_url(place),
              "eventSchedule": {"@type": "Schedule", "byDay": [f"https://schema.org/{DAY_NAME[d]}" for d in days],
                                "startTime": f"{a // 60 % 24:02d}:{a % 60:02d}", "endTime": f"{min(b, 1439) // 60:02d}:{min(b, 1439) % 60:02d}",
                                "repeatFrequency": "P1W", "scheduleTimezone": "America/Vancouver",
                                "startDate": upd.isoformat(), "endDate": end.isoformat()},
              "description": ", ".join(x for x in [label, f"ages {ages}" if ages and ages[0].isdigit() else ages, cost] if x)}
        pr = price_of(cost)
        if pr is not None:
            ev["isAccessibleForFree"] = pr == "0"
        ev["offers"] = offer_ld(cost, city)
        ev["organizer"] = organizer_ld({"rink": place["name"] if isinstance(place, dict) else ""}, city, place)
        out.append(ev)
    return out


GTM_HEAD = f"""<script>(function(w,d,s,l,i){{w[l]=w[l]||[];w[l].push({{'gtm.start':
new Date().getTime(),event:'gtm.js'}});var f=d.getElementsByTagName(s)[0],
j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src=
'https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);
}})(window,document,'script','dataLayer','{GTM}');</script>"""
GTM_BODY = f"""<noscript><iframe src="https://www.googletagmanager.com/ns.html?id={GTM}" height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>"""

CSS = """
:root{--bg:#eef3f7;--surface:#fff;--ink:#12202d;--muted:#5a6b7a;--line:#d5dfe8;--accent:#0b5cad;--red:#d7262e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "IBM Plex Sans","Segoe UI",system-ui,sans-serif}
a{color:var(--accent)}.wrap{max-width:1000px;margin:0 auto;padding:18px 20px 48px}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:8px;text-decoration:none;color:var(--ink);font:700 28px/1 "Barlow Condensed","Arial Narrow",sans-serif;letter-spacing:.3px}
.brand b{color:#1e5bc6;font-weight:700}.brand svg{width:26px;height:34px}
.crumbs{font-size:14px;color:var(--muted);margin:16px 0 4px}.crumbs a{color:var(--muted)}
h1{font:700 clamp(28px,4.4vw,40px)/1.1 "Barlow Condensed","Arial Narrow",sans-serif;margin:6px 0 10px}
h2{font:700 24px/1.2 "Barlow Condensed","Arial Narrow",sans-serif;margin:30px 0 10px;text-transform:uppercase;letter-spacing:.4px}
.upd{color:#5b6573;font-size:13px;margin:-4px 0 12px}.lead{font-size:17px;max-width:760px}.note{background:#fde9d9;border-left:4px solid #a84300;border-radius:6px;padding:9px 12px;font-size:14px;margin:14px 0}
.cta{display:inline-block;background:var(--accent);color:#fff;text-decoration:none;font:700 18px/1 "Barlow Condensed","Arial Narrow",sans-serif;text-transform:uppercase;letter-spacing:.6px;padding:13px 18px;border-radius:8px;margin:8px 0}
.rinks{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px;padding:0;list-style:none}
.rinks li{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:14px}
.rinks b{display:block;font-size:15px}.rinks b a{color:inherit}.addr{font-size:15px;margin:6px 0}.cta.alt{margin-left:6px}.muted{color:var(--muted)}
table{width:100%;border-collapse:collapse;background:var(--surface);border:1px solid var(--line);border-radius:8px;overflow:hidden;font-size:14px;margin-bottom:6px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:12px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);background:#f6f9fb}
td.t{white-space:nowrap;font-weight:600}.ty{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.4px}
.tag{display:inline-block;font-size:11px;background:#e6ebf0;border-radius:4px;padding:1px 6px;margin-left:4px}
h3{font-size:16px;margin:18px 0 6px}.links{display:flex;flex-wrap:wrap;gap:6px 14px;padding:0;list-style:none;font-size:15px}
footer{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);font-size:13px;color:var(--muted)}
@media(max-width:640px){th.hide,td.hide{display:none}}
button.chip{cursor:pointer;font:inherit;font-size:14px}button.chip[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}.fsg td{font-size:14px}
.toc{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 4px}.chip{font-size:14px;text-decoration:none;color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:999px;padding:5px 11px}
.htb{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:4px 18px 14px;margin:12px 0;scroll-margin-top:12px}
.htb h2{font:600 20px/1.2 "IBM Plex Sans","Segoe UI",system-ui,sans-serif;text-transform:none;letter-spacing:0;margin:14px 0 6px;display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.htb p{margin:6px 0}.htb ul{margin:6px 0 10px;padding-left:20px}.htb li{margin:3px 0}
.htb:target{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent)}
.need{font:600 12px/1 "IBM Plex Sans",system-ui,sans-serif;border-radius:4px;padding:4px 7px}
.need-yes{background:#fde9d9;color:#a84300}.need-some{background:#e8f0fb;color:#0b5cad}.need-no{background:#e3f4ea;color:#1f7a4a}
.cta.big{display:block;text-align:center;font-size:21px;padding:15px 18px;margin:14px 0 6px;box-shadow:0 2px 0 rgba(11,92,173,.25)}
.cta.big small{display:block;font:500 13px/1.3 "IBM Plex Sans",system-ui,sans-serif;text-transform:none;letter-spacing:0;opacity:.9;margin-top:5px}
.acts{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 2px}.acts a{font-size:14px;text-decoration:none;color:var(--accent);background:var(--surface);border:1px solid var(--line);border-radius:999px;padding:6px 12px}
.acts a b{font-weight:600}
.sl{list-style:none;margin:0 0 6px;padding:0;display:grid;gap:8px}
.sc{background:var(--surface);border:1px solid var(--line);border-left:5px solid var(--c,var(--accent));border-radius:8px;padding:11px 14px;display:grid;grid-template-columns:92px minmax(0,1fr) auto;gap:3px 14px;align-items:start}
.sc .tm{font:700 21px/1 "Barlow Condensed","Arial Narrow",sans-serif;font-variant-numeric:tabular-nums}
.sc .tm small{display:block;font:500 13px "IBM Plex Sans",system-ui,sans-serif;color:var(--muted);margin-top:3px}
.sc .wh{display:grid;gap:2px;min-width:0}.sc .pl{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.4px;color:var(--c,var(--muted))}
.sc .nm{font-weight:600}.sc .lc{font-size:14px;color:var(--accent);font-weight:500}.sc .lc .ag{color:var(--muted);font-weight:400;font-size:13px}
.sc .xt{font-size:13px;color:var(--muted)}.sc .sd{display:grid;gap:5px;justify-items:end;text-align:right;font-size:13px}
.sc .co{font-weight:600;font-variant-numeric:tabular-nums}.sc .bk{display:inline-block;padding:5px 10px;border-radius:6px;background:var(--accent);color:#fff;font-weight:600;text-decoration:none;white-space:nowrap}
.sc[hidden]{display:none}.sc .hb{font-size:13px;white-space:nowrap}.sc .tag{margin:2px 4px 0 0}.sc .tag.full{background:#fde2e1;color:#b42318}
@media(max-width:560px){.sc{grid-template-columns:74px minmax(0,1fr)}.sc .tm{font-size:19px}.sc .sd{grid-column:1/-1;display:flex;justify-content:space-between;align-items:center;justify-items:start;text-align:left;border-top:1px dashed var(--line);padding-top:7px;margin-top:3px}}
.days{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}.days a{font-size:13px;text-decoration:none;color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:999px;padding:4px 10px}
h3.dayh{scroll-margin-top:10px;margin-top:22px}.soon-none{display:none}.soon[data-empty] + .soon-none{display:block}
.htb-links{display:flex;flex-wrap:wrap;gap:8px}.htb h3{font-size:13px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);margin:12px 0 2px}.htb .sp{border-top:1px solid var(--line);margin-top:10px}.cta.alt{background:#fff;color:var(--accent);border:1px solid var(--accent)}.cta.sm{font:600 14px/1 "IBM Plex Sans",system-ui,sans-serif;text-transform:none;letter-spacing:0;padding:10px 14px;margin:4px 0}
"""

PIN = '<svg viewBox="0 0 26 34" aria-hidden="true"><path d="M13 1C6.4 1 1 6.3 1 12.9 1 22 13 33 13 33s12-11 12-20.1C25 6.3 19.6 1 13 1z" fill="#d7262e"/><ellipse cx="13" cy="12.5" rx="6.5" ry="3.4" fill="#0b2d6b"/><ellipse cx="13" cy="11.3" rx="6.5" ry="3.4" fill="#fff"/></svg>'


def ev_location(place):
    """The venue, written out in full on each session (search engines don't follow @id links for events).
    Region pages pass only the place's @id; then it stays a reference."""
    if isinstance(place, str):
        return {"@id": place}
    return {"@type": place["@type"], "@id": place["@id"], "name": place["name"], "address": place["address"]}


def ev_url(place):
    return place["url"] if isinstance(place, dict) else place.split("#")[0]


def organizer_of(r, city):
    rk = r.get("rink", "")
    for brand in ("Canlan", "Planet Ice", "Richmond Olympic Oval"):
        if brand.lower() in rk.lower():
            return {"Richmond Olympic Oval": "Richmond Olympic Oval"}.get(brand, brand)
    if city == "North Vancouver":
        return "North Vancouver Recreation & Culture"
    return {"West Vancouver": "District of West Vancouver"}.get(city, f"City of {city}")


def organizer_ld(r, city, place):
    """Google wants a url on the organizer: the session's own booking page, else the city's official booking page."""
    link = r.get("link") or ""
    if not link.startswith("http"):
        hb = {x[0]: x for x in HOW_TO_BOOK}.get(htb_anchor(city, r.get("priv")))
        link = next((u for _, u in (hb[5] if hb else []) if u.startswith("http")), "") or ev_url(place)
    return {"@type": "Organization", "name": organizer_of(r, city), "url": link}


def offer_ld(cost, city, priv=False, full=False, spots=None, start=None):
    """Every event gets an offer (Google flags events without one); the price only when the rink posts it."""
    o = {"@type": "Offer", "priceCurrency": "CAD", "url": f"{SITE}/how-to-book/#{htb_anchor(city, priv)}",
         "availability": "https://schema.org/" + ("SoldOut" if full else "LimitedAvailability" if isinstance(spots, int) and spots <= 3 else "InStock")}
    pr = price_of(cost)
    if pr is not None:
        o["price"] = pr
    if start:
        o["validFrom"] = (start - datetime.timedelta(days=3)).isoformat()
    return o


def dated_events(rows, place, city):
    """One schema.org Event per real session in the next 7 days."""
    out = []
    for r in sorted(rows, key=lambda r: (r["date"], r["start"])):
        d = datetime.date.fromisoformat(r["date"])
        a, b = r["start"], min(r["end"], 1439)
        st = datetime.datetime.combine(d, datetime.time(a // 60 % 24, a % 60), TZ)
        en = datetime.datetime.combine(d, datetime.time(b // 60, b % 60), TZ)
        name, label, ages, cost = r["session"], r["type"], r.get("ages", ""), r.get("cost", "")
        ev = {"@type": "Event", "name": name if label.lower() in name.lower() else f"{name} ({label})",
              "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode", "eventStatus": "https://schema.org/EventScheduled",
              "startDate": st.isoformat(), "endDate": en.isoformat(), "location": ev_location(place), "url": ev_url(place),
              "organizer": organizer_ld(r, city, place),
              "description": ", ".join(x for x in [label, f"ages {ages}" if ages and ages[0].isdigit() else ages, cost] if x)}
        spots = r.get("spots")
        if isinstance(spots, int) and spots < 100:
            ev["remainingAttendeeCapacity"] = spots
        pr = price_of(cost)
        if pr is not None:
            ev["isAccessibleForFree"] = pr == "0"
        ev["offers"] = offer_ld(cost, city, r.get("priv"), r.get("full"), spots, st)
        out.append(ev)
    return out


def page(path, title, desc, h1, crumbs, body, jsonld, modified=None, daily=False):
    url = f"{SITE}/{path}"
    if modified:
        node = {"@type": "WebPage", "@id": url, "url": url, "name": title, "dateModified": modified.isoformat(),
                "isPartOf": {"@type": "WebSite", "name": "Open Ice Finder", "url": SITE + "/"}}
        jsonld = dict(jsonld)
        ctx = jsonld.pop("@context", "https://schema.org")
        graph = jsonld.pop("@graph", None) or [jsonld]
        jsonld = {"@context": ctx, "@graph": [node] + graph}
    return f"""<!DOCTYPE html>
<html lang="en-CA">
<head>
<meta charset="utf-8">
{GTM_HEAD}
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Open Ice Finder">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{SITE}/og-image.png">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>{CSS}</style>
<script type="application/ld+json">{json.dumps(jsonld, ensure_ascii=False)}</script>
</head>
<body>
{GTM_BODY}
<div class="wrap">
<header class="top"><a class="brand" href="/">{PIN}<span>OPEN ICE <b>FINDER</b></span></a><a href="/">Search all times →</a></header>
<nav class="crumbs" aria-label="Breadcrumb">{crumbs}</nav>
<h1>{e(h1)}</h1>
{upd_line(modified, daily)}
{body}
<footer>
<p><b>Check the rink's website before you go.</b> {"Times are checked against city and rink booking pages several times a day" if daily else "Times are copied every week from city and rink schedules"} and can change at short notice (tournaments, holidays, maintenance).</p>
<p>© {datetime.date.today().year} Open Ice Finder · icetimes.ca · Not affiliated with any city or recreation provider. Questions or a wrong time? Email feedback@icetimes.ca.</p>
</footer>
</div>
<script>document.addEventListener("click",function(e){{var a=e.target.closest("a[href^='http']");if(!a||a.hostname===location.hostname)return;try{{(window.dataLayer=window.dataLayer||[]).push({{event:"booking_click",link_kind:"outbound",activity:"",session:"",venue:"",city:"",session_date:"",days_ahead:"",click_from:location.pathname,link_domain:a.hostname,site_section:"pages"}})}}catch(x){{}}}},true);</script>
</body>
</html>
"""


def cost_short(c):
    """A price that fits a card: "$5.25", "$7.75–$9.50", "Free". The full wording stays in the title."""
    c = (c or "").strip()
    if not c:
        return ""
    if re.match(r"free\b", c, re.I):
        return "Free"
    first = re.split(r"[;(]", c)[0]
    amts = sorted({float(x) for x in re.findall(r"\$(\d+(?:\.\d\d)?)", first)})
    f = lambda x: f"${x:.2f}".replace(".00", "")
    if len(amts) == 1:
        return f(amts[0])
    if amts:
        return f"{f(amts[0])}–{f(amts[-1])}"
    first = first.strip().rstrip(",")
    return first if len(first) <= 24 else (first[:22].rstrip() + "…")


def session_card(r, show_city, show_rink=True, fs=False, soon=False):
    """One session as a card, the same shape as the finder's cards (time · what · price and booking)."""
    color = TYPE_COLOR.get(r["type"], "#0b5cad")
    nm = (r.get("session") or "").strip()
    same = not nm or nm.lower() == r["type"].lower()
    ages = r.get("ages") or ""
    if fs:
        ages = fs_ages(r)
    loc = " · ".join(x for x in [r["rink"] if show_rink else "", r["city"] if show_city else ""] if x)
    tags = ('<span class="tag full">Full</span>' if r.get("full") else "") + ('<span class="tag">Private rink · book online</span>' if r.get("priv") else "")
    extra = ""
    if fs:
        coach, rent, note = FS_RINK.get(r["rink"], ("", "", ""))
        bits = [x for x in (note, coach, "No skate rentals" if rent == "No" else "") if x]
        extra = f'<span class="xt">{e(" · ".join(bits))}</span>' if bits else ""
    if isinstance(r.get("spots"), int) and not r.get("full") and r["spots"] <= 5:
        extra += f'<span class="xt">{r["spots"]} spot{"s" if r["spots"] != 1 else ""} left at last check</span>'
    day = f'<small>{date_label(r["date"], True)}</small>' if soon and r.get("date") else ""
    cs = cost_short(r.get("cost"))
    link = r.get("link") or ""
    book = (f'<a class="bk" href="{e(link)}" rel="noopener" target="_blank">Book ↗</a>' if link.startswith("http")
            else f'<a class="hb" href="/how-to-book/#{htb_anchor(r["city"], r.get("priv"))}">How to book</a>')
    attrs = f' data-iso="{r.get("date", "")}" data-end="{r["end"]}"' if soon else ""
    if fs:
        attrs += f' data-g="{fs_group(r)}"'
    pill = "" if same else f'<span class="pl">{e(r["type"])}</span>'
    if loc:
        where = f'<span class="lc">📍 {e(loc)}' + (f' <span class="ag">· {e(ages)}</span>' if ages else "") + "</span>"
    else:
        where = f'<span class="lc"><span class="ag">{e(ages)}</span></span>' if ages else ""
    price = f'<span class="co" title="{e(r.get("cost") or "")}">{e(cs)}</span>' if cs else "<span></span>"
    return (f'<li class="sc" style="--c:{color}"{attrs}><div class="tm">{fmt(r["start"])}<small>to {fmt(r["end"])}</small>{day}</div>'
            f'<div class="wh">{pill}<span class="nm">{e(r["type"] if same else nm)}</span>{where}{extra}'
            + (f"<span>{tags}</span>" if tags else "") + f'</div><div class="sd">{price}{book}</div></li>')


def schedule_tables(rows, show_city, show_rink=True, fs=False):
    """The next 7 days as finder-style cards, one list per day, with day chips to jump ahead."""
    if not rows:
        return '<p class="muted">Nothing on the schedule for the next 7 days. Check back soon, or see the rink\'s own site.</p>'
    dated = bool(rows[0].get("date"))
    keys = sorted({r["date"] for r in rows}) if dated else DAYS
    days = [(d, sorted([r for r in rows if (r.get("date") or r["day"]) == d], key=lambda r: (r["start"], r["rink"]))) for d in keys]
    days = [(d, day) for d, day in days if day]
    out = []
    if dated and len(days) > 2 and not fs:
        out.append('<nav class="days" aria-label="Jump to a day">' + "".join(
            f'<a href="#d-{d}">{date_label(d, True)}</a>' for d, _ in days) + "</nav>")
    for d, day in days:
        head = date_label(d) if dated else DAY_NAME[d]
        out.append(f'<h3 class="dayh{" fsday" if fs else ""}" id="d-{d}">{head} <span class="muted n">· {len(day)} session{"s" if len(day) != 1 else ""}</span></h3>')
        out.append('<ol class="sl">' + "".join(session_card(r, show_city, show_rink, fs) for r in day) + "</ol>")
    return "\n".join(out)


SOON_JS = """<script>(function(){var f=new Intl.DateTimeFormat("en-CA",{timeZone:"America/Vancouver",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}),p={};
f.formatToParts(new Date()).forEach(function(x){p[x.type]=x.value});var d=p.year+"-"+p.month+"-"+p.day,m=(+p.hour)*60+(+p.minute);
document.querySelectorAll("ol.soon").forEach(function(o){var n=0;o.querySelectorAll("li").forEach(function(li){var past=li.dataset.iso<d||(li.dataset.iso===d&&+li.dataset.end<=m);li.hidden=past||n>=4;if(!past)n++});if(!n)o.setAttribute("data-empty","")});})();</script>"""


def coming_up(rows, show_city=True, show_rink=True, label="Coming up"):
    """The next few sessions, first thing on the page. The list is built ahead; a small script hides any that have
    already ended when the page is read later, and keeps four."""
    if not rows:
        return ""
    now = datetime.datetime.now(TZ)
    today, nm = now.date().isoformat(), now.hour * 60 + now.minute
    nxt = sorted((r for r in rows if r.get("date") and (r["date"] > today or (r["date"] == today and r["end"] > nm))), key=lambda r: (r["date"], r["start"], r["rink"]))[:16]
    if not nxt:
        return ""
    cards = "".join(session_card(r, show_city, show_rink, soon=True) for r in nxt)
    return (f'<h2>{e(label)}</h2><ol class="sl soon">{cards}</ol>'
            '<p class="soon-none muted">Nothing more coming up in the next day or two: see the full week below.</p>' + SOON_JS)


def finder_cta(href, label, sub="Filter by day, time and distance, with a map and directions for each session"):
    return f'<a class="cta big" href="{href}">{e(label)} →<small>{e(sub)}</small></a>'


# ---- Figure skating page extras: what skaters need to know per rink. "" = the rink doesn't say. Checked Dec 2026. ----
FS_RINK = {   # rink -> (coaching, skate rentals, extra note)
    "Britannia Rink": ("No lessons", "No", "Jumps, spins & field moves; no pairs. Check in within 5 min of the start"),
    "Hillcrest Rink": ("No lessons", "No", "Jumps, spins & field moves; no pairs. Check in within 5 min of the start"),
    "Killarney Rink": ("No lessons", "No", "Jumps, spins & field moves; no pairs. Check in within 5 min of the start"),
    "Trout Lake Rink": ("No lessons", "No", "Jumps, spins & field moves; no pairs. Check in within 5 min of the start"),
    "Kitsilano Rink": ("No lessons", "No", "Jumps, spins & field moves; no pairs. Check in within 5 min of the start"),
    "Cloverdale Sport & Ice Complex": ("", "", "Figure skates; music and space are shared"),
    "Newton Arena": ("Registered coaches OK (kids & youth sessions, up to 3 skaters each)", "", "Helmets required for kids & youth; music shared"),
    "North Surrey Sport & Ice Complex": ("", "", "Figure skates; music and space are shared"),
    "Surrey Sport & Leisure Complex": ("Registered coaches OK (kids & youth sessions, up to 3 skaters each)", "", "Helmets required for kids & youth; music shared"),
    "Centennial Arena": ("", "Yes", ""),
    "Queen's Park Arena": ("", "No", ""),
    "Chilliwack Coliseum": ("", "No", ""),
    "Canlan Ice Sports North Shore": ("", "", "All ages and skill levels"),
}
FS_AGES = {"Hillcrest Rink": "8+", "Killarney Rink": "8+", "Trout Lake Rink": "8+", "Kitsilano Rink": "8+", "Britannia Rink": "19+"}  # from the city's booking page
FS_GROUP_LABEL = {"adult": "Adults", "youth": "Kids & youth", "open": "Open to all"}


def fs_ages(r):
    return r.get("ages") or FS_AGES.get(r["rink"], "")


def fs_group(r):
    t = (r["session"] + " " + fs_ages(r)).lower()
    if re.search(r"\b(8-17|child|youth|kids?)\b", t) and "adult" not in t:
        return "youth"
    if re.search(r"adult|1[6-9]\+", t):
        return "adult"
    return "open"


def fs_level(r):
    t = r["session"].lower()
    return "Beginner" if "beginner" in t else "Star 2+" if "star 2" in t else ""


def fs_guide(base, rows):
    by = defaultdict(list)
    for r in base:
        by[(r["city"], r["rink"])].append(r)
    out = ['<table class="fsg"><thead><tr><th>Rink</th><th>Who</th><th>Coaching</th><th class="hide">Skate rentals</th><th>Next 7 days</th></tr></thead><tbody>']
    for (city, rk), rs in sorted(by.items()):
        coach, rent, note = FS_RINK.get(rk, ("", "", ""))
        who = sorted({FS_GROUP_LABEL[fs_group(r)] + (f" ({fs_ages(r)})" if fs_ages(r) and fs_ages(r) not in ("Adult", "All ages", "Children & youth") else "") for r in rs})
        lv = sorted({fs_level(r) for r in rs} - {""})
        n = sum(r["rink"] == rk for r in rows)
        out.append(f'<tr data-g="{" ".join(sorted({fs_group(r) for r in rs}))}"><td><b><a href="/places/{slug(rk)}/">{e(rk)}</a></b><br><span class="muted">{e(city)}</span>'
                   + (f'<br><span class="muted">{e(note)}</span>' if note else "") + '</td>'
                   f'<td>{e(", ".join(who))}{"<br><span class=muted>Levels: " + e(", ".join(lv)) + "</span>" if lv else ""}</td>'
                   f'<td>{e(coach) if coach else "<span class=muted>Not stated</span>"}</td>'
                   f'<td class="hide">{e(rent) if rent else "<span class=muted>Not stated</span>"}</td><td>{n}</td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


FS_JS = """<script>(function(){var b=document.querySelectorAll('[data-fsg]');function go(g){b.forEach(function(x){x.setAttribute('aria-pressed',x.dataset.fsg===g)});
document.querySelectorAll('li[data-g]').forEach(function(tr){tr.hidden=g!=='all'&&tr.dataset.g.split(' ').indexOf(g)<0&&tr.dataset.g.split(' ').indexOf('open')<0});
document.querySelectorAll('.fsday').forEach(function(d){var t=d.nextElementSibling,n=t?t.querySelectorAll('li:not([hidden])').length:0;d.hidden=t.hidden=!n;var c=d.querySelector('.n');if(c)c.textContent=' · '+n+' session'+(n==1?'':'s')});}
b.forEach(function(x){x.onclick=function(){go(x.dataset.fsg)}});})();</script>"""


def skate_body(rs, base, nr, nc, when, more):
    """The public skating page: answers "public skating <city>", "<city> skating schedule", "toonie skate", "public skating near me"."""
    def first_cost(c):
        m = re.search(r"\$(\d+(?:\.\d\d)?)", c or "")
        return float(m.group(1)) if m else None
    pub = sorted(x for x in (first_cost(r["cost"]) for r in base if not r.get("priv")) if x)
    n_cheap = sum(1 for r in rs if cheap(r))
    by = defaultdict(list)
    for r in rs:
        by[r["city"]].append(r)
    for r in base:
        by.setdefault(r["city"], [])
    top = ", ".join(f"{c} ({len(by[c])})" for c in sorted(by, key=lambda c: (-len(by[c]), c))[:4] if by[c])
    sections = []
    for c in sorted(by):
        rinks = sorted({r["rink"] for r in base if r["city"] == c})
        n = len(by[c])
        links = ", ".join(f'<a href="/places/{slug(rk)}/">{e(rk)}</a>' for rk in rinks)
        sections.append(f'<h3>Public skating in {e(c)}</h3><p>{n} public skate{"s" if n != 1 else ""} in the next 7 days at {links}. '
                        f'<a href="{city_href(c, "Public Skate")}">{e(c)} public skating schedule →</a></p>')
    faq = [
        ("Where can I go public skating in Vancouver and the Lower Mainland?",
         f"There are {len(rs)} public skating sessions in the next 7 days at {nr} rinks in {nc} cities. The most are in {top}. "
         "Every city runs public skates at its community rinks, and Richmond's Olympic Oval and private rinks such as Canlan run them too."),
        ("How much does public skating cost?",
         (f"At city rinks a public skate usually costs {('$%.0f' % pub[0]) if pub else ''}–{('$%.0f' % pub[-1]) if pub else ''}, depending on the rink and session; kids, youth and seniors usually pay less. "
          "Skate rentals are extra where offered. Each session on this page lists its own price.") +
         (f" This week {n_cheap} sessions are $2, toonie or free skates: see Free & toonie skating." if n_cheap else "")),
        ("Do I need to book public skating ahead?",
         "Many rinks let you walk in and pay at the door, but popular weekend and holiday skates can sell out, and some cities ask you to reserve online. "
         "See How to book for each city."),
        ("Can I rent skates and helmets?",
         "Most city rinks rent skates; a few, such as New Westminster's Queen's Park Arena, don't. Helmets are recommended, and some rinks require them for children. Check the session notes."),
        ("Is public skating on over the holidays?",
         "Yes. Most cities run extra public skates over winter break, often with different times, and some rinks close on statutory holidays. This page shows the holiday times where cities have posted them."),
    ]
    faq_html = ("".join(f'<h3>{e(q)}</h3><p>{e(a)}</p>' for q, a in faq).replace("See How to book", 'See <a href="/how-to-book/">How to book</a>')
                .replace("see Free &amp; toonie skating.", 'see <a href="/free-and-toonie-skating/">Free &amp; toonie skating</a>.'))
    faq_ld = json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}, ensure_ascii=False)
    return (f'<p class="lead">Every public skating session at city and private rinks across Vancouver and the Lower Mainland, in one list: '
            f'<b>{len(rs)} public skates</b> in the next 7 days at {nr} rinks in {nc} cities, including $2 and toonie skates, holiday skates and the Richmond Olympic Oval. '
            f'{when}, checked against official booking pages several times a day.</p>'
            + finder_cta("/?type=Public%20Skate&amp;week=1", "Find public skating near you in the finder")
            + coming_up(rs)
            + f'<h2>Public skating times for the next 7 days</h2>{schedule_tables(rs, True)}'
            f'<h2>Public skating by city</h2>{"".join(sections)}'
            f'<h2>Public skating FAQ</h2>{faq_html}{more}'
            f'<script type="application/ld+json">{faq_ld}</script>')


def hockey_body(rs, base, nr, nc, when, more):
    """The drop-in hockey page: what people search for ("drop in hockey vancouver", "...surrey", "shinny near me") answered in plain text."""
    def first_cost(c):
        m = re.search(r"\$(\d+(?:\.\d\d)?)", c or "")
        return float(m.group(1)) if m else None
    pub = sorted(x for x in (first_cost(r["cost"]) for r in base if not r.get("priv")) if x)
    prv = sorted(x for x in (first_cost(r["cost"]) for r in base if r.get("priv")) if x)
    rng = lambda xs: (f"${xs[0]:.0f}" if round(xs[0]) == round(xs[-1]) else f"${xs[0]:.0f}–${xs[-1]:.0f}") if xs else ""
    fam = sum(1 for r in rs if "family" in r["session"].lower() or "parent" in r["session"].lower())
    by = defaultdict(list)
    for r in rs:
        by[r["city"]].append(r)
    for r in base:
        by.setdefault(r["city"], [])
    cities = sorted(by, key=lambda c: (-len(by[c]), c))
    top = ", ".join(f"{c} ({len(by[c])})" for c in cities[:4] if by[c])
    sections = []
    for c in sorted(by):
        rinks = sorted({r["rink"] for r in base if r["city"] == c})
        n = len(by[c])
        links = ", ".join(f'<a href="/places/{slug(rk)}/">{e(rk)}</a>' for rk in rinks)
        sections.append(f'<h3>Drop-in hockey in {e(c)}</h3><p>{n} session{"s" if n != 1 else ""} in the next 7 days at {links}. '
                        f'<a href="{city_href(c, "Drop-in Hockey")}">{e(c)} drop-in hockey schedule →</a></p>')
    faq = [
        ("Where can I play drop-in hockey in Vancouver and the Lower Mainland?",
         f"There are {len(rs)} drop-in hockey and shinny sessions in the next 7 days at {nr} rinks in {nc} cities. "
         f"The most are in {top}. City rinks run adult, older-adult (55+, 60+, 65+), women's and family hockey; private rinks such as Canlan run shinny too."),
        ("How much does drop-in hockey cost?",
         (f"At city rinks a session is usually {rng(pub)}" + (f"; private rinks charge about {rng(prv)}" if prv else "") +
          ". Goalies often play free. Each session on this page lists its own price.")),
        ("Do I have to book drop-in hockey ahead?",
         "Usually, yes. Most city rinks let you sign up online ahead of time, and sessions often fill: Surrey opens sign-up 72 hours before, "
         "and Richmond opens the Monday a week before. If a session isn't full you can often pay at the door. See How to book for each city."),
        ("What gear do I need?",
         "Adult drop-in hockey usually needs full hockey gear, including a helmet. Rules vary by rink and session, so check each session's notes; family and parent-and-child sessions are more relaxed."),
        ("What is shinny?",
         "Shinny is casual pick-up hockey: no teams, no referees and no score kept. Most cities call it drop-in hockey."),
    ]
    if fam:
        faq.insert(4, ("Is there drop-in hockey for kids and families?",
                       f"Yes: {fam} family or parent-and-child hockey sessions in the next 7 days, mostly at city rinks. Look for “Family” in the session name."))
    faq_html = "".join(f'<h3>{e(q)}</h3><p>{e(a)}</p>' for q, a in faq).replace("See How to book", 'See <a href="/how-to-book/">How to book</a>')
    faq_ld = json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}, ensure_ascii=False)
    return (f'<p class="lead">Every drop-in hockey and shinny session at city and private rinks across Vancouver and the Lower Mainland, in one list: '
            f'<b>{len(rs)} sessions</b> in the next 7 days at {nr} rinks in {nc} cities, from Vancouver and Burnaby to Surrey, Richmond, the North Shore and the Fraser Valley. '
            f'{when}, checked against official booking pages several times a day.</p>'
            + finder_cta("/?type=Drop-in%20Hockey&amp;week=1", "Find drop-in hockey near you in the finder")
            + coming_up(rs)
            + f'<h2>Drop-in hockey times for the next 7 days</h2>{schedule_tables(rs, True)}'
            f'<h2>Drop-in hockey by city</h2>{"".join(sections)}'
            f'<h2>Drop-in hockey FAQ</h2>{faq_html}{more}'
            f'<script type="application/ld+json">{faq_ld}</script>')


def rink_list(base, rows):
    by = defaultdict(list)
    for r in base:
        by[(r["rink"], r["city"], r["address"])].append(r)
    items = []
    for (rk, city, addr), pattern in sorted(by.items()):
        rs = [r for r in rows if r["rink"] == rk]
        types = ", ".join(t for t, _ in Counter(r["type"] for r in pattern).most_common())
        maps = "https://www.google.com/maps/search/?api=1&query=" + re.sub(r"\s+", "+", f"{rk}, {addr}, BC")
        priv = " · private rink, book online" if any(r.get("priv") for r in rs) else ""
        items.append(f'<li><b><a href="/places/{slug(rk)}/">{e(rk)}</a></b><a href="{e(maps)}" rel="noopener">{e(addr)}</a><br><span class="muted">{len(rs)} sessions in the next 7 days · {e(types)}{priv}</span></li>')
    return '<ul class="rinks">' + "".join(items) + "</ul>"


def rink_ld(rows):
    seen, out = set(), []
    for r in rows:
        if r["rink"] in seen:
            continue
        seen.add(r["rink"])
        out.append({"@type": "IceRink", "name": r["rink"], "address": {"@type": "PostalAddress", "streetAddress": r["address"].rsplit(",", 1)[0],
                    "addressLocality": r["city"], "addressRegion": "BC", "addressCountry": "CA"}})
    return out


def crumbs(name):
    return f'<a href="/">Open Ice Finder</a> › {e(name)}'


def links_block(cities, types_present):
    c = " ".join(f'<li><a href="/{slug(x)}/">{e(x)}</a></li>' for x in cities)
    t = " ".join(f'<li><a href="/{TYPES[x][0]}/">{e(TYPES[x][1])}</a></li>' for x in TYPES if x in types_present)
    t += ' <li><a href="/free-and-toonie-skating/">Free &amp; toonie skating</a></li> <li><a href="/today/">Everything on today</a></li>'
    return c, t


# ---- "How to book" page: one short section per city. Checked against each city's site, Nov 2026. ----
SURREY_HOCKEY = "https://cityofsurrey.perfectmind.com/23615/Clients/BookMe4BookingPages/Classes?calendarId=7333623a-774c-4e63-aaac-b85a2cfbd17d&widgetId=b4059e75-9755-401f-a7b5-d7c75361420d&embed=False"
SURREY_SKATE = "https://cityofsurrey.perfectmind.com/23615/Clients/BookMe4BookingPages/Classes?calendarId=5b599b6d-d54f-43c1-b86a-e962d9bf107b&widgetId=b4059e75-9755-401f-a7b5-d7c75361420d&embed=False"
# (id, name, need: "yes" | "some" | "no", one-line summary, steps, links [(label, url)], phone)
HOW_TO_BOOK = [
    ("surrey", "Surrey", "some", "Hockey, stick & puck and figure skating: sign up 72 hours ahead. Public skating: no sign-up, pay at the door.",
     ["Sign-up opens exactly 72 hours before the session starts.",
      "You need a free City of Surrey recreation account to register.",
      "Hockey and stick & puck are on the Drop In Hockey list; figure skating is on the Drop In Skating list."],
     [("Drop In Hockey (hockey, stick & puck)", SURREY_HOCKEY), ("Drop In Skating (figure skating)", SURREY_SKATE)], "604-501-5100"),
    ("richmond", "Richmond", "some", "Public skates are drop-in. Stick & puck, hockey and figure skating are pre-registered.",
     ["Online booking opens at 6:00 am on Monday, one week before the session (phone from 8:30 am).",
      "You pay when you book. Drop-ins are welcome if there's space left.",
      "Each arena has its own booking list (below), listed as “Registered Visit” sessions.",
      "The Richmond Olympic Oval is separate: book its drop-in ice on the Oval’s own page (opens 8 pm, 7 days ahead; check in at the Courts desk)."],
     [("Richmond Olympic Oval drop-in ice", "https://richmondoval.ca/drop_ins/drop-in-ice/"), ("Richmond Ice Centre registered visits", "https://richmondcity.perfectmind.com/23650/Clients/BookMe4BookingPages/Classes?calendarId=8bd697eb-ee1e-4067-b6bb-be1901a7753d&widgetId=15f6af07-39c5-473e-b053-96653f77a406&embed=False"), ("Minoru Arenas registered visits", "https://richmondcity.perfectmind.com/23650/Clients/BookMe4BookingPages/Classes?calendarId=5bc32e4a-6607-47f5-8513-53b2dbc4f83e&widgetId=15f6af07-39c5-473e-b053-96653f77a406&embed=False")], "604-276-4300"),
    ("burnaby", "Burnaby", "some", "Most skates are drop-in. Sessions marked “Reserve” can be booked ahead.",
     ["Reserve sessions open 48 hours ahead for Burnaby residents and 24 hours ahead for everyone else.",
      "Book on WebReg with a free Burnaby account."],
     [("Burnaby WebReg", "https://www.burnaby.ca/webreg")], "Bill Copeland 604-297-4521 · Kensington 604-297-4535"),
    ("port-coquitlam", "Port Coquitlam", "yes", "Drop-in skates and hockey are pre-registered.",
     ["Booking opens 48 hours ahead: 8 am for Port Coquitlam residents, 10 am for everyone else.",
      "You need an account. Online booking closes 30 minutes before the start.",
      "Cancel at least 24 hours ahead, or a no-show is charged."],
     [("Port Coquitlam registration", "https://www.portcoquitlam.ca/register")], "604-927-7529"),
    ("coquitlam", "Coquitlam", "some", "Sessions marked pre-register need a spot booked; the rest are drop-in.",
     ["Booking opens 48 hours before the session.",
      "In the registration system, look under “Drop In (Pre-registered)”."],
     [("Coquitlam drop-in booking", "https://www.coquitlam.ca/979")], ""),
    ("port-moody", "Port Moody", "some", "Pre-registration is recommended; you can drop in if there's space.",
     ["Book on the city's drop-in calendar with a free account."],
     [("Port Moody drop-in calendar", "https://cityofportmoody.perfectmind.com/Contacts/BookMe4BookingPages/Classes?calendarId=da287199-756a-422e-8fbc-b2e5063b77f8&widgetId=15f6af07-39c5-473e-b053-96653f77a406&embed=False")], "604-469-4556"),
    ("delta", "Delta", "some", "Hockey and stick & puck: book ahead. Public skates: usually walk-in.",
     ["Drop-ins open for pre-registration 72 hours before the start.",
      "You need a Delta recreation account (free). North Delta Rec Centre asks everyone to register ahead, so book if you can."],
     [("Delta drop-in activities", "https://cityofdelta.perfectmind.com/24140/Clients/BookMe4BookingPages/Classes?calendarId=c9b7ca71-56dc-43e3-aec7-d976239a5660&widgetId=0da93182-93fb-4314-87bd-a8ba4ee9a4c9&embed=False")], "604-952-3000"),
    ("new-westminster", "New Westminster", "some", "Most skates are drop-in. Limited-capacity sessions can be booked ahead.",
     ["Booking opens 72 hours ahead for New Westminster residents and 48 hours ahead for everyone.",
      "You can withdraw up to 3 hours before without a charge."],
     [("New Westminster registration", "https://www.newwestcity.ca/register")], ""),
    ("north-vancouver", "North Vancouver (NVRC)", "some", "Public skates are drop-in. Drop-in hockey is booked as a “book-a-visit” session.",
     ["Sports sessions open for booking at 7 am on Tuesday the week before.",
      "Book with an NVRC account, and cancel if you can't make it so someone else gets the spot."],
     [("NVRC drop-in schedules", "https://www.nvrc.ca/drop-in-schedules")], "604-987-7529"),
    ("vancouver", "Vancouver", "some", "Public skates are drop-in: just show up and pay at the rink (Flexipass accepted). Arena stick & puck, public hockey and figure skating are booked online.",
     ["Booking opens 3 days before the session; spots not booked online go on sale at the rink 30 minutes before.",
      "Check in with the attendant within 5 minutes of the start, or your spot can go to someone waiting.",
      "Cancel online by 11:59 pm the day before for a refund or credit."],
     [("Public Skating & Ice Hockey calendar", "https://anc.ca.apm.activecommunities.com/vancouver/calendars?onlineSiteId=0&no_scroll_top=true&defaultCalendarId=3&displayType=0&view=2"), ("Vancouver ice rinks", "https://vancouver.ca/parks-recreation-culture/ice-rinks.aspx")], ""),
    ("maple-ridge", "Maple Ridge", "no", "Drop-in only, no booking. Pay at Planet Ice.",
     [], [("Maple Ridge public skating", "https://www.mapleridge.ca/node/1958")], ""),
    ("pitt-meadows", "Pitt Meadows", "some", "Skates are drop-in. Stick & puck: register and pay at the Pitt Meadows Arena office.",
     ["Stick & puck: bring your own stick and puck(s); CSA helmets with cages for 18 and under."],
     [("Pitt Meadows public skating", "https://www.pittmeadows.ca/node/128")], "604-460-1531"),
    ("abbotsford", "Abbotsford", "some", "Pre-registering online (Direct2Rec) is recommended for rink sessions; you can pay at the door if there's space. Ice Experience skates are drop-in.",
     ["Lists show spots left for each session.", "Goalies play free at stick & puck and 55+ hockey."],
     [("Arena drop-in schedule (Direct2Rec)", "https://abbotsford.perfectmind.com/23852/Clients/BookMe4?widgetId=08e5b393-d274-4eb3-833b-b82514e6fa95"), ("Abbotsford arenas", "https://www.abbotsford.ca/Arenas")], "604-853-4221"),
    ("mission", "Mission", "some", "Hockey sessions can be pre-registered online up to 5 days ahead. Skates are drop-in: pay at reception.",
     ["Hockey: full gear required, no rentals; goalies play free."],
     [("Mission ice schedule", "https://cityofmission.perfectmind.com/23706/Clients/BookMe4?widgetId=e9bc752b-b25b-4016-9870-82f8248bce3a"), ("Mission skating & ice sports", "https://www.mission.ca/parks-recreation/skating-ice-sports")], "604-820-5350"),
    ("chilliwack", "Chilliwack", "no", "Drop-in only, no booking. Pay at the arena (cash or debit). The city posts a new schedule each month.",
     ["Adult drop-in hockey: full equipment, no body checking."],
     [("Chilliwack skate schedules", "https://www.chilliwack.com/102")], "604-793-2904"),
    ("langley", "Langley", "some", "Township of Langley (George Preston and Aldergrove): register online for public skates and stick & puck from 23 hours before, or drop in if there's room. Twin Rinks is Canlan's: book and pay online.",
     ["Registration opens 23 hours before each session; skipping a booked session without an hour's notice counts as a no-show.",
      "Stick & puck: helmet, gloves, stick and puck; full cage for 18 and under; no slapshots, scrimmages or goalies."],
     [("Township of Langley skating list", "https://tol.perfectmind.com/23784/Clients/BookMe4BookingPages/Classes?calendarId=cf49c042-3bfa-4624-bcc9-2151e004d44a&widgetId=451eddfc-7548-4169-9d2b-35bd9ef50af6&embed=False&singleCalendarWidget=true"),
      ("Langley Twin Rinks (Canlan)", "https://www.canlansports.com/drop-ins/?facility=2")], "604-534-3211"),
    ("white-rock", "White Rock", "some", "Skates are drop-in. Hockey, stick & puck and figure skating: pre-register online or call 604-541-2199 to save a spot, or drop in if there's room.",
     ["Hockey and stick & puck have about 20 spots; the list shows how many are left.", "Goalies: call 604-541-2199 to register."],
     [("White Rock drop-in skating list", "https://cityofwhiterock.perfectmind.com/23697/Clients/BookMe4BookingPages/Classes?calendarId=7675472b-98d5-4a9e-ab16-3e271e85ecae&widgetId=15f6af07-39c5-473e-b053-96653f77a406&embed=False")], "604-541-2199"),
    ("west-vancouver", "West Vancouver", "some", "Each drop-in is listed on activewestvanrec. Registering online is recommended, especially for hockey and stick & puck, which have limited spots; you can pay at the arena if there's space.",
     ["Goalies register separately for drop-in hockey.", "Stick & puck runs in age groups (5-8, 9-11, 12+, 18+)."],
     [("activewestvanrec drop-in search", "https://anc.ca.apm.activecommunities.com/westvanrec/activity/search?onlineSiteId=0&activity_keyword=public%20skate&viewMode=list")], "604-925-7270"),
    ("canlan", "Canlan rinks (private)", "yes", "Scotia Barn, Langley Twin Rinks and North Shore: book and pay online.",
     ["You need a Canlan account. Spots are limited and popular times fill up."],
     [("Scotia Barn (Burnaby)", "https://www.canlansports.com/drop-ins/?facility=1"), ("Langley Twin Rinks", "https://www.canlansports.com/drop-ins/?facility=2"), ("North Shore", "https://www.canlansports.com/drop-ins/?facility=8")], ""),
]
HTB_IDS = {x[0] for x in HOW_TO_BOOK}
# Gym & court sports (basketball, volleyball, badminton, pickleball, etc.) for the /sports/ finder.
SPORTS_BOOK = {
    "surrey": ("Most drop-in sports open for sign-up 72 hours ahead; pickleball opens Sundays at 8:30 pm. If you're not there within 10 minutes of the start, your spot goes to the waitlist.",
               [("Surrey drop-in activities", "https://cityofsurrey.perfectmind.com/23615/Clients/BookMe4?widgetId=b4059e75-9755-401f-a7b5-d7c75361420d")]),
    "richmond": ("Gym and racquet drop-ins are walk-in. A few sessions are registered visits or need a phone call; the finder notes which.",
                 [("Richmond registration", "https://www.richmond.ca/parks-recreation/registration.htm")]),
    "burnaby": ("Drop-in sports: reserving a spot on WebReg is recommended.", [("Burnaby WebReg", "https://www.burnaby.ca/webreg")]),
    "port-coquitlam": ("Sports drop-ins are pre-registered too, opening 2 days ahead.", [("Port Coquitlam registration", "https://www.portcoquitlam.ca/register")]),
    "coquitlam": ("Adult gym sessions: pre-register online 48 hours ahead.", [("Coquitlam drop-in booking", "https://www.coquitlam.ca/979")]),
    "port-moody": ("Book 25 hours ahead online, or by phone.", [("Port Moody registration", "https://www.portmoody.ca/registration")]),
    "delta": ("Pre-register online up to 72 hours ahead.", [("Delta drop-in activities", "https://cityofdelta.perfectmind.com/24140/Clients/BookMe4BookingPages/Classes?calendarId=c9b7ca71-56dc-43e3-aec7-d976239a5660&widgetId=0da93182-93fb-4314-87bd-a8ba4ee9a4c9&embed=False")]),
    "new-westminster": ("Reserve online 72 hours ahead (residents) or 48 hours ahead (everyone).", [("New Westminster registration", "https://www.newwestcity.ca/register")]),
    "north-vancouver": ("Mostly drop-in; some sessions can be booked online.", []),
    "vancouver": ("Mostly drop-in; some community centres let you reserve a spot online.", []),
    "maple-ridge": ("Pickleball and badminton are pre-registered: booking opens 50 hours before each timeslot, and you check in on site. Basketball is pre-registered too.",
                    [("Maple Ridge registration", "https://www.mapleridge.ca/1484/Program-Registration")]),
}
NEED = {"yes": "Booking needed", "some": "Some sessions", "no": "Just show up"}


def how_to_book_body():
    toc = "".join(f'<a class="chip need-{n}" href="#{i}">{e(name)}</a>' for i, name, n, *_ in HOW_TO_BOOK)
    secs = []
    for i, name, n, summary, steps, links, phone in HOW_TO_BOOK:
        st = "".join(f"<li>{e(s)}</li>" for s in steps)
        ln = "".join(f'<a class="cta sm" href="{e(u)}" target="_blank" rel="noopener">{e(l)} ↗</a>' for l, u in links)
        ph = f'<p class="muted">Or call {e(phone)}.</p>' if phone else ""
        sp = SPORTS_BOOK.get(i)
        if sp:
            sl = "".join(f'<a class="cta sm alt" href="{e(u)}" target="_blank" rel="noopener">{e(l)} ↗</a>' for l, u in sp[1])
            ph += f'<div class="sp"><h3>Gym &amp; court sports</h3><p>{e(sp[0])}</p>{f"<div class=htb-links>{sl}</div>" if sl else ""}</div>'
        secs.append(f'<section class="htb" id="{i}"><h2>{e(name)} <span class="need need-{n}">{NEED[n]}</span></h2>'
                    f'<h3>Ice</h3><p>{e(summary)}</p>{f"<ul>{st}</ul>" if st else ""}<div class="htb-links">{ln}</div>{ph}</section>')
    tips = ('<ul><li><b>Make your account first.</b> Each city has its own free account, and setting one up takes a few minutes, so do it before booking opens.</li>'
            '<li><b>Set a reminder</b> for when booking opens. Popular stick &amp; puck, hockey and pickleball times can fill within minutes.</li>'
            '<li><b>Cancel if you can\'t go.</b> Some cities charge for no-shows.</li></ul>')
    return (f'<p class="lead">Many drop-in skates and gym times are walk-in, but most stick &amp; puck, drop-in hockey and a lot of gym sports (pickleball especially) need a spot booked ahead. '
            f'Here\'s how each city does it, for ice and for gym &amp; court sports. In both finders (<a href=\"/\">ice times</a> and <a href=\"/sports/\">drop-in sports</a>), sessions that need booking have a <b>Book</b> button.</p>'
            f'<nav class="toc" aria-label="Cities">{toc}</nav><h2>Before you book</h2>{tips}{"".join(secs)}'
            f'<p class="muted">Booking rules checked November 2026. Cities change them now and then, so trust the city\'s page if it says something different.</p>')


# ---------------------------------------------------------------------------------------------
# Place pages (/places/<venue>/) and sport-by-city pages (/sports/<sport>/<city>/).
# Ice sessions come from index.html's SNAPSHOT (refreshed weekly); gym & court sports come from
# the DATA block inside sports/index.html.
SPORT_INFO = {  # key -> (url slug, name, plural noun for text)
    "basketball": ("basketball", "Basketball", "basketball"), "volleyball": ("volleyball", "Volleyball", "volleyball"),
    "soccer": ("indoor-soccer", "Indoor Soccer", "indoor soccer"), "floorhockey": ("floor-hockey", "Ball & Floor Hockey", "ball & floor hockey"),
    "netball": ("netball", "Netball", "netball"), "badminton": ("badminton", "Badminton", "badminton"),
    "pickleball": ("pickleball", "Pickleball", "pickleball"), "tabletennis": ("table-tennis", "Table Tennis", "table tennis"),
    "tennis": ("tennis", "Tennis", "tennis"), "opengym": ("open-gym", "Open Gym", "open gym"),
}
SPORT_COLOR = {"basketball": "#c2410c", "volleyball": "#7c3aed", "soccer": "#15803d", "floorhockey": "#be123c", "netball": "#0e7490",
               "badminton": "#0f766e", "pickleball": "#4d7c0f", "tabletennis": "#c026d3", "tennis": "#a16207", "opengym": "#475569"}
SPK = ["skate", "sp", "hockey", "basketball", "volleyball", "soccer", "floorhockey", "netball", "badminton", "pickleball", "tabletennis", "tennis", "opengym"]
SDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
MIN_SPORT_CITY = 3
SHORT_ICE = {"Public Skate": "Skating", "Adult Public Skate": "Skating", "Family Skate": "Skating", "Youth Skate": "Skating",
             "Stick & Puck": "Stick & Puck", "Drop-in Hockey": "Hockey", "Figure Skating": "Figure Skating"}
TITLE_ICE = {"Skating": "Public Skate"}   # rink titles use the words people search ("public skate schedule")
# Names people actually type for a rink (from Search Console queries); shown on the rink page and in its structured data.
ALIASES = {
    "Kitsilano Rink": ["Kits Rink", "Kitsilano Ice Rink"], "Trout Lake Rink": ["Trout Lake Ice Rink"],
    "West End Rink": ["West End Ice Rink"], "Hillcrest Rink": ["Hillcrest Ice Rink"], "Sunset Rink": ["Sunset Ice Rink"],
    "Killarney Rink": ["Killarney Ice Rink"], "Britannia Rink": ["Britannia Ice Rink"],
    "Kerrisdale Cyclone Taylor Arena": ["Kerrisdale Arena"], "Poirier Sport & Leisure Complex": ["Poirier Arena", "Poirier"],
    "Canlan Sports Scotia Barn": ["Burnaby 8 Rinks", "8 Rinks"], "Canlan Sports Langley Twin Rinks": ["Twin Rinks", "Langley Twin Rinks"],
    "Richmond Olympic Oval": ["Richmond Oval", "the Oval"], "Richmond Ice Centre": ["Minoru Arenas", "Minoru", "Minoru Ice Centre"], "Sungod Recreation Centre": ["Sungod Arena", "Sungod"],
    "South Delta Recreation Centre": ["SDRC", "South Delta Rec Centre"], "Aldergrove Community Centre": ["ACUCC", "Aldergrove Credit Union Community Centre", "Aldergrove Arena"], "George Preston Recreation Centre": ["George Preston Arena", "George Preston"], "Matsqui Recreation Centre": ["MRC", "Matsqui Rec Centre"], "Port Moody Recreation Complex": ["Port Moody Rec Centre", "Port Moody Arena"],
    "Port Coquitlam Community Centre": ["PoCo Community Centre"], "Kensington Complex": ["Kensington Rink", "Kensington Arena"],
    "Bill Copeland Sports Centre": ["Bill Copeland Arena"], "Harry Jerome Rec Centre": ["Harry Jerome Arena"],
    "Karen Magnussen Rec Centre": ["Karen Magnussen Arena"], "North Surrey Sport & Ice Complex": ["North Surrey Arena"],
    "Planet Ice Maple Ridge": ["Planet Ice"], "Minoru Arenas": ["Minoru Arena"],
    "Centennial Arena": ["White Rock Centennial Arena", "Centennial Park Leisure Centre"],
    "West Vancouver Ice Arena": ["West Van Ice Arena", "West Vancouver Arena"],
    "Abbotsford Recreation Centre": ["ARC", "Abbotsford Rec Centre"], "Moody Park Arena": ["Moody Park"],
    "Sardis Sports Complex": ["Sardis Arena"], "Queen's Park Arena": ["Queen's Park Arena New West"],
}   # a sport-by-city page needs at least this many weekly sessions


def load_sports():
    fp = os.path.join(ROOT, "sports", "index.html")
    if not os.path.exists(fp):
        return [], ""
    s = open(fp, encoding="utf-8").read()
    m = re.search(r"const DATA = (\{.*?\});\n", s, re.S)
    if not m:
        return [], ""
    d = json.loads(m.group(1)); S = d["s"]
    rows = [dict(day=SDAYS[a[0]], start=a[1], end=a[2], sport=SPK[a[3]], session=S[a[4]], venue=S[a[5]], city=S[a[6]], room=S[a[7]],
                 cost=S[a[8]], booking=S[a[9]], notes=S[a[10]], address=S[a[11]], ages=S[a[12]], priv=bool(a[13])) for a in d["r"]]
    u = re.search(r'const UPDATED = "([^"]+)"', s)
    return [r for r in rows if r["sport"] in SPORT_INFO], (u.group(1) if u else "")


def gym_tables(rows, show_venue, show_city):
    one = len({r["sport"] for r in rows}) == 1
    out = []
    for d in DAYS:
        day = sorted([r for r in rows if r["day"] == d], key=lambda r: (r["start"], r["venue"]))
        if not day:
            continue
        out.append(f'<h3>{DAY_NAME[d]} <span class="muted">· {len(day)} session{"s" if len(day) != 1 else ""}</span></h3>')
        out.append("<table><thead><tr><th>Time</th><th>Session</th>" + ("<th>Place</th>" if show_venue else "")
                   + ("<th>City</th>" if show_city else "") + '<th class="hide">Cost</th></tr></thead><tbody>')
        for r in day:
            ages = f' <span class="muted">· {e(r["ages"])}</span>' if r.get("ages") else ""
            room = f' <span class="muted">· {e(r["room"])}</span>' if r.get("room") and not show_venue else ""
            label = "" if one else f'<span class="ty" style="color:{SPORT_COLOR[r["sport"]]}">{e(SPORT_INFO[r["sport"]][1])}</span><br>'
            venue = f'<td><a href="/places/{slug(r["venue"])}/">{e(r["venue"])}</a></td>' if show_venue else ""
            out.append(f'<tr><td class="t">{fmt(r["start"])}–{fmt(r["end"])}</td>'
                       f'<td>{label}{e(r["session"])}{ages}{room}</td>'
                       + venue + (f'<td>{e(r["city"])}</td>' if show_city else "") + f'<td class="hide">{e(r["cost"])}</td></tr>')
        out.append("</tbody></table>")
    return "\n".join(out)


def ld_crumbs(*items):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + u} for i, (n, u) in enumerate(items)]}


def htb_anchor(city, priv=False):
    s = slug(city)
    return "canlan" if priv or s not in HTB_IDS else s


def write(path, html_):
    os.makedirs(os.path.join(ROOT, path), exist_ok=True)
    open(os.path.join(ROOT, path, "index.html"), "w", encoding="utf-8").write(html_)


def prune(base, keep):
    """Delete generated sub-pages under base/ that are no longer in keep (relative paths like 'places/x')."""
    top = os.path.join(ROOT, base)
    if not os.path.isdir(top):
        return
    for dirpath, dirnames, filenames in os.walk(top, topdown=False):
        rel = os.path.relpath(dirpath, ROOT).replace(os.sep, "/")
        if rel == base or rel in keep:
            continue
        fp = os.path.join(dirpath, "index.html")
        if os.path.exists(fp) and "Open Ice Finder" in open(fp, encoding="utf-8").read(3000):
            os.remove(fp)
        if not os.listdir(dirpath):
            os.rmdir(dirpath)


def build_places_and_sports(snap, ice, when):
    gym, gym_upd = load_sports()
    UPD["gym"] = parse_upd(gym_upd)
    gym_when = f"Collected {gym_upd}" if gym_upd else when
    paths = []

    # ---------- places ----------
    venues = {}
    for r in snap:   # every rink keeps its page, even in a week with nothing on
        v = venues.setdefault(r["rink"], {"city": r["city"], "address": r["address"], "ice": [], "gym": [], "priv": False, "rinktypes": Counter()})
        v["priv"] |= bool(r.get("priv")); v["rinktypes"][r["type"]] += 1
    for r in ice:
        venues[r["rink"]]["ice"].append(r); venues[r["rink"]]["rinktypes"][r["type"]] += 1   # live-only types (e.g. Canlan public skates) count too
    for r in gym:
        v = venues.setdefault(r["venue"], {"city": r["city"], "address": r["address"], "ice": [], "gym": [], "priv": False, "rinktypes": Counter()})
        v["gym"].append(r)
    by_city = defaultdict(list)
    for name, v in sorted(venues.items()):
        by_city[v["city"]].append(name)
        n_ice, n_gym = len(v["ice"]), len(v["gym"])
        has_ice = bool(v["rinktypes"])
        kinds = [TYPES[t][2] for t, _ in v["rinktypes"].most_common(3)]
        kinds += [SPORT_INFO[k][2] for k, _ in Counter(r["sport"] for r in v["gym"]).most_common(4)]
        kind_txt = ", ".join(kinds[:-1]) + (" and " + kinds[-1] if len(kinds) > 1 else (kinds[0] if kinds else ""))
        ps = slug(name)
        short = [TITLE_ICE.get(SHORT_ICE[t], SHORT_ICE[t]) for t, _ in v["rinktypes"].most_common()]
        short = list(dict.fromkeys(short + [SPORT_INFO[k][1] for k, _ in Counter(r["sport"] for r in v["gym"]).most_common()]))
        sched = "Schedule" if has_ice else "Drop-in Schedule"
        title = f"{name} {sched}: {', '.join(short[:3])} Times | Open Ice Finder"
        if len(title) > 95:
            title = f"{name} {sched}: {', '.join(short[:2])} Times | Open Ice Finder"
        if has_ice:
            # Search Console shows people type "<rink> public skating schedule" / "<rink> stick and puck"
            rt = set(v["rinktypes"]) | {r["type"] for r in v["ice"]}
            if rt & {"Public Skate", "Family Skate", "Adult Public Skate", "Youth Skate"}:
                lead, rest = "Public Skating Schedule", [x for x, ty in (("Stick & Puck", "Stick & Puck"), ("Hockey", "Drop-in Hockey"), ("Figure Skating", "Figure Skating")) if ty in rt]
            elif "Stick & Puck" in rt:
                lead, rest = "Stick and Puck Schedule", [x for x, ty in (("Hockey", "Drop-in Hockey"), ("Figure Skating", "Figure Skating")) if ty in rt]
            elif "Drop-in Hockey" in rt:
                lead, rest = "Drop-in Hockey Schedule", [x for x in ("Figure Skating",) if x in short]
            else:
                lead, rest = "Figure Skating Schedule", []
            rest = [("Drop-in Hockey" if x == "Hockey" else x) for x in rest]
            # people search by nickname ("arc skating schedule", "sdrc public skate", "west end ice rink schedule")
            nk = next((a for a in ALIASES.get(name, []) if a.lower() not in name.lower()), "")
            tname = {"Richmond Ice Centre": "Richmond Ice Centre (Minoru)", "Canlan Sports Scotia Barn": "Canlan Scotia Barn (Burnaby 8 Rinks)"}.get(name) or (
                nk if nk and name.lower() in nk.lower() else f"{name} ({nk})" if nk and len(nk) <= 18 else name)
            title = f"{tname} {lead}" + (f" & {' & '.join(rest[:2])} Times" if rest else "") + " This Week | Open Ice Finder"
            if len(title) > 106:
                title = f"{tname} {lead}" + (f" & {rest[0]} Times" if rest else "") + " This Week | Open Ice Finder"
            if len(title) > 106:
                title = f"{tname} {lead} This Week | Open Ice Finder"
        aka = ALIASES.get(name, [])
        nick = next((a for a in aka if a.lower() not in name.lower()), "")
        desc = (f"{name}{f' ({nick})' if nick else ''}, {v['city']}: drop-in schedule for the next 7 days, {n_ice + n_gym} sessions including {kind_txt}. "
                f"Times, prices, how to book and directions, updated {'daily' if has_ice else 'weekly'}.")
        nx = next_up(v["ice"]) if has_ice else None
        if nx:
            nm_ = nx["session"] if len(nx["session"]) <= 32 else NEXT_WORD[nx["type"]]
            desc = (f"Next up: {nm_}, {when_txt(nx)}. {name}{f' ({nick})' if nick else ''}, {v['city']}: {n_ice + n_gym} drop-in sessions "
                    f"in the next 7 days including {kind_txt}. Times, prices and how to book, {checked_txt()}.")
        maps = "https://www.google.com/maps/search/?api=1&query=" + re.sub(r"\s+", "+", f"{name}, {v['address']}, BC")
        book = f'<a href="/how-to-book/#{htb_anchor(v["city"], v["priv"])}">How booking works here →</a>'
        btns = []
        if has_ice:
            btns.append(finder_cta(f"/?city={e(v['city'])}&amp;week=1", f"See {v['city']} ice times in the finder"))
        if n_gym:
            top = Counter(r["sport"] for r in v["gym"]).most_common(1)[0][0]
            btns.append(f'<a class="cta{" alt" if n_ice else ""}" href="/sports/?city={e(v["city"])}&amp;week=1#{top}">Drop-in sports in {e(v["city"])} →</a>')
        body = (f'<p class="lead"><b>{n_ice + n_gym} drop-in sessions</b> in the next 7 days at {e(name)}: {e(kind_txt)}.</p>'
                f'<p class="addr">📍 <a href="{e(maps)}" rel="noopener">{e(v["address"])}</a> · {e(v["city"])}'
                + (' · <span class="tag">Private rink · book online</span>' if v["priv"] else "") + '</p>'
                + (f'<p class="muted">{"Formerly" if name == "Canlan Sports Scotia Barn" else "Also"} called {e(", ".join(aka[:-1]) + " or " + aka[-1] if len(aka) > 1 else aka[0])}.</p>' if aka else "") + f'<p class="muted">{book}</p>'
                + "".join(btns))
        if has_ice:
            body += coming_up(v["ice"], False, False) + f'<h2>Ice times for the next 7 days</h2><p class="muted">{e(when)}.</p>{schedule_tables(v["ice"], False, False)}'
        if n_gym:
            body += f'<h2>Gym &amp; court sports this week</h2><p class="muted">{e(gym_when)}.</p>{gym_tables(v["gym"], False, False)}'
        others = sorted(n for n, w in venues.items() if w["city"] == v["city"] and n != name)[:12]
        if others:
            body += f'<h2>Other places in {e(v["city"])}</h2><ul class="links">' + "".join(f'<li><a href="/places/{slug(o)}/">{e(o)}</a></li>' for o in others) + "</ul>"
        pid = f"{SITE}/places/{ps}/#place"
        place = {"@type": "IceRink" if has_ice and not n_gym else "SportsActivityLocation", "@id": pid, "name": name, **({"alternateName": aka} if aka else {}), "url": f"{SITE}/places/{ps}/",
                 "address": {"@type": "PostalAddress", "streetAddress": v["address"].rsplit(",", 1)[0], "addressLocality": v["city"],
                             "addressRegion": "BC", "addressCountry": "CA"}}
        ld = {"@context": "https://schema.org", "@graph": [ld_crumbs(("Open Ice Finder", "/"), (v["city"], f"/{slug(v['city'])}/") if os.path.isdir(os.path.join(ROOT, slug(v["city"]))) else ("Places", "/places/"), (name, f"/places/{ps}/")), place]
              + events_ld(v["ice"], place, UPD["ice"], v["city"], "ice") + events_ld(v["gym"], place, UPD["gym"], v["city"], "gym")}
        mod = max([d for d, n in ((UPD["ice"], has_ice), (UPD["gym"], n_gym)) if d and n], default=None)
        cr = f'<a href="/">Open Ice Finder</a> › <a href="/places/">Places</a> › {e(name)}'
        write(f"places/{ps}", page(f"places/{ps}/", title, desc, f"{name} schedule: drop-in times", cr, body, ld, mod, daily=has_ice))
        paths.append(f"places/{ps}/")

    # places index
    lis = []
    for city in sorted(by_city):
        lis.append(f'<h2>{e(city)}</h2><ul class="links">' + "".join(f'<li><a href="/places/{slug(n)}/">{e(n)}</a></li>' for n in sorted(by_city[city])) + "</ul>")
    write("places", page("places/", "Rinks & Community Centres with Drop-in Times – Metro Vancouver | Open Ice Finder",
                         f"Drop-in skating, hockey and gym sports schedules for {len(venues)} rinks and community centres across the Lower Mainland, updated daily.",
                         "Rinks & community centres", crumbs("Places"),
                         f'<p class="lead">This week\'s drop-in schedule for each of the {len(venues)} rinks and community centres on Open Ice Finder.</p>' + "".join(lis),
                         {"@context": "https://schema.org", **ld_crumbs(("Open Ice Finder", "/"), ("Places", "/places/"))},
                         max([d for d in UPD.values() if d], default=None)))
    paths.append("places/")

    # ---------- sport hubs + sport-by-city ----------
    hub_links = []
    for k, (sl, name, noun) in SPORT_INFO.items():
        rs = [r for r in gym if r["sport"] == k]
        if not rs:
            continue
        bycity = Counter(r["city"] for r in rs)
        nv = len({r["venue"] for r in rs})
        city_pages = []
        for city, n in sorted(bycity.items()):
            if n < MIN_SPORT_CITY:
                continue
            crs = [r for r in rs if r["city"] == city]
            cv = len({r["venue"] for r in crs})
            path = f"sports/{sl}/{slug(city)}/"
            title = f"Drop-in {name} in {city} – This Week's Times | Open Ice Finder"
            desc = (f"This week's drop-in {noun} in {city}, BC: {n} sessions at {cv} community centre{'s' if cv != 1 else ''}. "
                    f"Times, prices and how to book, updated weekly.")
            body = (f'<p class="lead"><b>{n} drop-in {e(noun)} sessions</b> this week at {cv} place{"s" if cv != 1 else ""} in {e(city)}. {e(gym_when)}, from official schedules.</p>'
                    f'<a class="cta" href="/sports/?city={e(city)}&amp;week=1#{k}">Open {e(noun)} in the finder →</a>'
                    f'<p class="muted"><a href="/how-to-book/#{htb_anchor(city)}">How booking works in {e(city)} →</a></p>'
                    f'<h2>This week\'s {e(noun)} times in {e(city)}</h2>{gym_tables(crs, True, False)}'
                    f'<p class="muted"><a href="/sports/{sl}/">Drop-in {e(noun)} in other cities →</a></p>')
            cr = f'<a href="/">Open Ice Finder</a> › <a href="/sports/{sl}/">{e(name)}</a> › {e(city)}'
            ld = {"@context": "https://schema.org", **ld_crumbs(("Open Ice Finder", "/"), (name, f"/sports/{sl}/"), (city, "/" + path))}
            write(path.rstrip("/"), page(path, title, desc, f"Drop-in {noun} in {city}", cr, body, ld, UPD["gym"]))
            paths.append(path); city_pages.append((city, n))
        path = f"sports/{sl}/"
        nc = len(bycity)
        title = f"Drop-in {name} in Vancouver & the Lower Mainland – This Week | Open Ice Finder"
        desc = (f"All drop-in {noun} sessions this week across Metro Vancouver: {len(rs)} sessions at {nv} community centres in {nc} cities. "
                f"Times, prices and how to book, updated weekly.")
        clist = "".join(f'<li><a href="/sports/{sl}/{slug(c)}/">{e(c)}</a> <span class="muted">({n})</span></li>' for c, n in city_pages)
        body = (f'<p class="lead"><b>{len(rs)} drop-in {e(noun)} sessions</b> this week at {nv} places in {nc} cities. {e(gym_when)}, from official schedules.</p>'
                f'<a class="cta" href="/sports/?week=1#{k}">Find {e(noun)} near you →</a>'
                + (f'<h2>By city</h2><ul class="links">{clist}</ul>' if clist else "")
                + f'<h2>This week\'s {e(noun)} times</h2>{gym_tables(rs, True, True)}')
        cr = f'<a href="/">Open Ice Finder</a> › <a href="/sports/">Drop-in sports</a> › {e(name)}'
        ld = {"@context": "https://schema.org", **ld_crumbs(("Open Ice Finder", "/"), ("Drop-in sports", "/sports/"), (name, "/" + path))}
        write(path.rstrip("/"), page(path, title, desc, f"Drop-in {noun} in Vancouver & the Lower Mainland", cr, body, ld, UPD["gym"]))
        paths.append(path); hub_links.append((sl, name, len(rs)))

    prune("places", {p.rstrip("/") for p in paths})
    prune("sports", {p.rstrip("/") for p in paths})
    return paths, hub_links, by_city


GLANCE_GROUPS = [("Stick & puck", ["Stick & Puck"]), ("Drop-in hockey & shinny", ["Drop-in Hockey"]),
                 ("Public, adult, family & youth skating", ["Public Skate", "Adult Public Skate", "Family Skate", "Youth Skate"]),
                 ("Figure skating practice ice", ["Figure Skating"])]


def glance_block(rows, upd):
    """Plain-text copy of the week's ice times on the main page, for readers that don't run JavaScript (search engines, AI assistants)."""
    when = f'Updated <time datetime="{upd.isoformat()}">{upd.strftime("%b")} {upd.day}, {upd.year}</time>.' if upd else "Updated daily."
    out = [f'<!--GLANCE--><section class="browse glance" data-nosnippet aria-labelledby="glanceH"><details><summary><h2 id="glanceH">The next 7 days of ice times as a plain list</h2></summary>'
           f'<p>{when} Drop-in times across Metro Vancouver for the next 7 days, checked against official city and rink booking pages several times a day. '
           f'Check the rink\'s website before you go. Booking rules: <a href="/how-to-book/">how to book</a>.</p>']
    for title, types in GLANCE_GROUPS:
        rs = [r for r in rows if r["type"] in types]
        if not rs:
            continue
        out.append(f"<h3>{e(title)}</h3>")
        for city in sorted({r["city"] for r in rs}):
            items = []
            for r in sorted((r for r in rs if r["city"] == city), key=lambda r: (r["date"], r["start"], r["rink"])):
                pr = price_of(r.get("cost"))
                extra = [x for x in [r.get("ages") or "", "full" if r.get("full") else "", "free" if pr == "0" else f"${pr}" if pr else "",
                                     "book online" if r.get("priv") else ""] if x]
                nm = f' {e(r["session"].strip() or r["type"])},'
                items.append(f'{date_label(r["date"], True)} {fmt(r["start"])}–{fmt(r["end"])}{nm} {e(r["rink"])}' + (f' ({e(", ".join(extra))})' if extra else ""))
            out.append(f'<p><b><a href="/{slug(city)}/">{e(city)}</a>:</b> ' + "; ".join(items) + ".</p>")
    out.append("</details></section><!--/GLANCE-->")
    return "".join(out)


TITLE_NAME = {"Richmond Ice Centre": "Minoru (Richmond Ice Centre)", "Richmond Olympic Oval": "Richmond Oval", "Canlan Sports Scotia Barn": "8 Rinks", "Kensington Complex": "Kensington", "Bill Copeland Sports Centre": "Bill Copeland", "Aldergrove Community Centre": "Aldergrove", "George Preston Recreation Centre": "George Preston"}


def rink_short(name):
    """A rink's name as people type it: its nickname if it has a short one, else the name without generic endings."""
    if name in TITLE_NAME:
        return TITLE_NAME[name]
    nick = next((x for x in ALIASES.get(name, []) if 3 < len(x) < len(name) and x.lower() not in ("the oval",)), None)
    if nick and len(name) > 24:
        return nick
    n = re.sub(r"\s+(Sport (and|&) (Ice|Leisure) Complex|Community Recreation Centre|Recreation Centre|Rec Centre|Leisure Centre|Community Centre|Sports Complex)$", "", name)
    return n if len(n) >= 4 and " " in n else name


# Per-city activity pages: Search Console shows "surrey stick and puck", "chilliwack drop in hockey", "port moody public skating"…
# and Edmonton's own per-activity pages get the best click rates on the site.
ACTS = [  # url slug, label, title words, types, finder type, word for "next …"
    ("stick-and-puck", "Stick & puck", "Stick and Puck", {"Stick & Puck"}, "Stick & Puck", "stick & puck"),
    ("drop-in-hockey", "Drop-in hockey", "Drop-in Hockey & Shinny", {"Drop-in Hockey"}, "Drop-in Hockey", "drop-in hockey"),
    ("public-skating", "Public skating", "Public Skating", SKATES, "Public Skate", "skate"),
]
ACT_PAGES = set()   # (city, act slug) pages built this run
TYPE_ACT = {"Stick & Puck": "stick-and-puck", "Drop-in Hockey": "drop-in-hockey", "Public Skate": "public-skating",
            "Adult Public Skate": "public-skating", "Family Skate": "public-skating", "Youth Skate": "public-skating"}
SIGNUP_NOTE = {"Surrey": "Sign-up opens 72 hours ahead. "}


def city_href(city, t=None):
    a = TYPE_ACT.get(t)
    return f"/{slug(city)}/{a}/" if a and (city, a) in ACT_PAGES else f"/{slug(city)}/"


def acts_nav(city, here=None):
    items = [(f"/{slug(city)}/", f"Everything in {city}")] if here else []
    items += [(f"/{slug(city)}/{a[0]}/", a[1]) for a in ACTS if (city, a[0]) in ACT_PAGES and a[0] != here]
    if not items:
        return ""
    return '<nav class="acts" aria-label="Just one kind of ice time">' + "".join(f'<a href="{h}">{e(t)} →</a>' for h, t in items) + "</nav>"


def build_city_acts(city, rows, snap, more):
    """One page per activity per city (when the city runs it), e.g. /surrey/stick-and-puck/."""
    paths = []
    for sl, label, tw, ts, ftype, word in ACTS:
        base = [r for r in snap if r["city"] == city and r["type"] in ts]
        rs = [r for r in rows if r["city"] == city and r["type"] in ts]
        if len(base) < 2 and len(rs) < 3:
            continue
        ACT_PAGES.add((city, sl))
    for sl, label, tw, ts, ftype, word in ACTS:
        if (city, sl) not in ACT_PAGES:
            continue
        base = [r for r in snap if r["city"] == city and r["type"] in ts]
        rs = [r for r in rows if r["city"] == city and r["type"] in ts]
        rks = [rk for rk, _ in Counter(r["rink"] for r in (rs or base)).most_common()]
        rks += [rk for rk in sorted({r["rink"] for r in base}) if rk not in rks]
        shorts = [rink_short(rk) for rk in rks]
        title = ""
        for k in (3, 2, 1, 0):
            pick = shorts[:k] if len(shorts) <= k or k <= 1 else shorts[:k]
            if k and len(shorts) > k:
                continue
            names = (", ".join(pick[:-1]) + " & " + pick[-1]) if len(pick) > 1 else "".join(pick)
            title = f"{city} {tw} Schedule – " + (names if names else f"Times at {len(rks)} Rink{'s' if len(rks) != 1 else ''}") + " This Week | Open Ice Finder"
            if len(title) <= 106:
                break
        nt = sum(r["date"] == datetime.datetime.now(TZ).date().isoformat() for r in rs)
        plural = TYPES[ftype][2] if ftype in TYPES else label.lower()
        if label == "Public skating":
            plural = "public skates"
        if rs:
            nx = next_up(rs)
            head = f"Next {NEXT_WORD.get(nx['type'], word)}: {when_txt(nx)}, {rink_short(nx['rink'])}. " if nx else ""
            rk_s = ", ".join(shorts[:3]) + (" & more" if len(shorts) > 3 else "")
            desc = (f"{SIGNUP_NOTE.get(city, '')}{head}{len(rs)} {plural} in {city} in the next 7 days at {rk_s}"
                    f"{f' ({nt} today)' if nt else ''}, with ages, prices and booking rules, {checked_txt()}.")
        else:
            desc = f"{city} {label.lower()} schedule at {', '.join(shorts[:3])}. Nothing is posted for the next 7 days yet; new times show here as soon as {city} posts them."
        h1 = f"{label} in {city}"
        qs = f"/?city={e(city)}&amp;type={e(ftype).replace(' ', '%20').replace('&amp;', '%26')}&amp;week=1"
        body = (f'<p class="lead">Every drop-in {e(label.lower())} session in {e(city)} for the next 7 days: '
                f'<b>{len(rs)} session{"s" if len(rs) != 1 else ""}</b> at {len(rks)} rink{"s" if len(rks) != 1 else ""}, with ages, prices and booking links. '
                f'Checked against official booking pages several times a day.</p>'
                + finder_cta(qs, f"See {city} {label.lower()} in the finder")
                + acts_nav(city, sl)
                + coming_up(rs, show_city=False)
                + f'<h2>{e(label)} in {e(city)}: the next 7 days</h2>{schedule_tables(rs, False)}'
                + f'<h2>Rinks with {e(label.lower())} in {e(city)}</h2>{rink_list(base, rs)}'
                + f'<p class="muted"><a href="/how-to-book/#{slug(city) if slug(city) in HTB_IDS else "canlan"}">How booking works in {e(city)} →</a> · '
                  f'<a href="/{TYPES[ftype][0]}/">{e(label)} in other cities →</a></p>{more}')
        path = f"{slug(city)}/{sl}/"
        ld = {"@context": "https://schema.org", "@graph": [
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": city, "item": f"{SITE}/{slug(city)}/"},
                {"@type": "ListItem", "position": 3, "name": label, "item": f"{SITE}/{path}"}]},
            {"@type": "ItemList", "name": f"Rinks with drop-in {label.lower()} in {city}", "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "item": it} for i, it in enumerate(rink_ld(base))]}]}
        cr = f'<a href="/">Open Ice Finder</a> › <a href="/{slug(city)}/">{e(city)}</a> › {e(label)}'
        write(path.rstrip("/"), page(path, title, desc, h1, cr, body, ld, UPD["ice"], daily=True))
        paths.append(path)
    prune(slug(city), {p.rstrip("/") for p in paths})
    return paths


def main():
    idx, snap, live, updated = load()
    UPD["ice"] = parse_upd(updated)
    rows = week_rows(snap, live, datetime.datetime.now(TZ).date())
    cities = sorted({r["city"] for r in snap})
    types_present = {r["type"] for r in snap}
    clinks, tlinks = links_block(cities, types_present)
    more = f'<h2>Other cities</h2><ul class="links">{clinks}</ul><h2>By type of ice time</h2><ul class="links">{tlinks}</ul>'
    when = f"Updated {e(updated)}" if updated else "Updated daily"
    paths = []

    for city in cities:
        rs = [r for r in rows if r["city"] == city]
        base = [r for r in snap if r["city"] == city]
        nr = len({r["rink"] for r in base})
        tc = Counter(r["type"] for r in base)
        kinds = ", ".join(TYPES[t][2] for t, _ in tc.most_common(4))
        # Search Console: people search by rink ("moody park arena public skating schedule", "minoru public skate"),
        # so the title names the city's main rinks; and a page never advertises "0 sessions".
        rk_order = [rk for rk, _ in Counter(r["rink"] for r in (rs or base)).most_common()]
        rk_order += [rk for rk in sorted({r["rink"] for r in base}) if rk not in rk_order]
        short_rk = [rink_short(rk) for rk in rk_order]
        skate_city = bool(set(tc) & SKATES)
        # Search Console: "port moody stick and puck", "langley stick and puck" are common too, so a skating city names both
        lead = ("Public Skating & Stick and Puck Schedule" if "Stick & Puck" in tc else "Public Skating Schedule") if skate_city else "Stick and Puck Schedule"
        title = ""
        n_rk = len(rk_order)
        many = n_rk >= 6 and city != "Vancouver"   # people search "surrey skating", not one of six rinks
        for k in ((0,) if many else (3, 2, 1, 0)):
            pick = short_rk[:k]
            names = (", ".join(pick[:-1]) + " & " + pick[-1]) if len(pick) > 1 else "".join(pick)
            both = "Stick and Puck" in lead
            title = f"{city} {lead}" + (f" – {names}{'' if both else ' Times'} This Week" if names else
                                        (f" – All {n_rk} {city} Rinks This Week" if both else f" – Skate & Stick and Puck Times at All {n_rk} {city} Rinks This Week") if many else
                                        (" This Week" if both else " – Skate & Stick and Puck Times This Week")) + " | Open Ice Finder"
            if len(title) <= 108:
                break
        if city == "Vancouver":   # a dozen community-centre rinks: naming the busiest one is arbitrary
            title = "Vancouver Public Skating, Stick and Puck & Drop-in Hockey Schedule – All City Rinks | Open Ice Finder"
        act_paths = build_city_acts(city, rows, snap, more)
        paths += act_paths
        nt = sum(r["date"] == datetime.datetime.now(TZ).date().isoformat() for r in rs)
        rk_txt = ", ".join(rk_order[:-1]) + (" and " if len(rk_order) > 1 else "") + rk_order[-1] if rk_order else f"{nr} rinks"
        have = [w for w, ts in (("public skating", {"Public Skate", "Family Skate", "Adult Public Skate", "Youth Skate"}),
                                 ("stick & puck", {"Stick & Puck"}), ("drop-in hockey", {"Drop-in Hockey"})) if set(tc) & ts]
        what = ", ".join(have[:-1]) + (" and " if len(have) > 1 else "") + have[-1] if have else "drop-in ice"
        if rs:
            # the next real session up front: specific and fresh, which nothing else on the results page shows
            nx = (next_up(rs, SKATES) if skate_city else None) or next_up(rs)
            head = f"Next {NEXT_WORD[nx['type']]}: {when_txt(nx)}, {rink_short(nx['rink'])}. " if nx else ""
            rk_s = ", ".join(short_rk[:3]) + (" & more" if len(short_rk) > 3 else "")
            desc = (f"{SIGNUP_NOTE.get(city, '')}{head}{city} {what} at {rk_s}: {len(rs)} session{'s' if len(rs) != 1 else ''} "
                    f"in the next 7 days{f' ({nt} today)' if nt else ''}, with prices and booking rules, {checked_txt()}.")
        else:
            desc = (f"{city} {what} schedule at {rk_txt}. No drop-in ice times are posted for the next 7 days "
                    f"(holiday break); holiday skates and the regular schedule show here as soon as {city} posts them.")
        h1 = f"Drop-in skating & hockey in {city}"
        body = (f'<p class="lead">Public skating, stick &amp; puck, drop-in hockey and other drop-in ice times for the next 7 days at '
                f'{nr} rink{"s" if nr != 1 else ""} in {e(city)}: <b>{len(rs)} sessions</b>. {when}, checked against official booking pages.</p>'
                + finder_cta(f"/?city={e(city)}&amp;week=1", f"See all {city} ice times in the finder")
                + acts_nav(city)
                + coming_up(rs, show_city=False)
                + f'<h2>Ice times in {e(city)} for the next 7 days</h2>{schedule_tables(rs, False)}'
                f'<h2>Rinks in {e(city)}</h2>{rink_list(base, rs)}'
                f'<p class="muted"><a href="/how-to-book/#{slug(city) if slug(city) in HTB_IDS else "canlan"}">How booking works in {e(city)} →</a></p>{more}')
        ld = {"@context": "https://schema.org", "@graph": [
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": city, "item": f"{SITE}/{slug(city)}/"}]},
            {"@type": "ItemList", "name": f"Ice rinks with drop-in times in {city}", "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "item": it} for i, it in enumerate(rink_ld(base))]}]}
        path = f"{slug(city)}/"
        os.makedirs(os.path.join(ROOT, slug(city)), exist_ok=True)
        open(os.path.join(ROOT, slug(city), "index.html"), "w", encoding="utf-8").write(page(path, title, desc, h1, crumbs(city), body, ld, UPD["ice"], daily=True))
        paths.append(path)

    for t, (sl, noun, plural) in TYPES.items():
        rs = [r for r in rows if r["type"] == t]
        base = [r for r in snap if r["type"] == t]
        if not base:
            continue
        nc = len({r["city"] for r in base}); nr = len({r["rink"] for r in base})
        title = f"{noun} Schedule in Vancouver & the Lower Mainland – This Week's Times | Open Ice Finder"
        td = datetime.datetime.now(TZ).date()
        nt = sum(r["date"] == td.isoformat() for r in rs)
        nx = next_up(rs)
        nxt = f", next {fmt(nx['start'])} at {rink_short(nx['rink'])}" if nx and nx["date"] == td.isoformat() else ""
        nch = sum(cheap(r) for r in rs)
        desc = (f"{noun[0] + noun[1:].lower()} today ({td.strftime('%a, %b')} {td.day}): {nt} session{'s' if nt != 1 else ''} across Metro Vancouver{nxt}. "
                f"All {len(rs)} {plural} in the next 7 days at {nr} rinks in {nc} cities"
                + (f", {nch} of them $2 or free" if nch >= 3 else "") + f". Times, prices and booking rules, {checked_txt()}.")
        h1 = f"{noun} in Vancouver & the Lower Mainland"
        bycity = {c: sum(r["city"] == c for r in rs) for c in {r["city"] for r in base}}
        citylist = " ".join(f'<li><a href="{city_href(c, t)}">{e(c)}</a> <span class="muted">({n})</span></li>' for c, n in sorted(bycity.items()))
        if t == "Public Skate":
            title = "Public Skating Vancouver & Lower Mainland – Skating Schedules & Times This Week | Open Ice Finder"
            h1 = "Public skating in Vancouver & the Lower Mainland"
            body = skate_body(rs, base, nr, nc, when, more)
        elif t == "Drop-in Hockey":
            title = "Drop-in Hockey Vancouver & Lower Mainland – Shinny Times This Week | Open Ice Finder"
            h1 = "Drop-in hockey in Vancouver & the Lower Mainland"
            body = hockey_body(rs, base, nr, nc, when, more)
        elif t == "Figure Skating":
            title = "Figure Skating Practice Ice in Vancouver & the Lower Mainland – Drop-in Freestyle Times This Week | Open Ice Finder"
            desc = (f"Drop-in figure skating practice ice today ({td.strftime('%a, %b')} {td.day}): {nt} session{'s' if nt != 1 else ''}. "
                    f"All {len(rs)} figure skating sessions in the next 7 days at {nr} rinks in {nc} cities, for adults, kids and youth, "
                    f"with coaching and rental rules for each rink. Checked several times a day.")
            h1 = "Figure skating practice ice in Vancouver & the Lower Mainland"
            body = (f'<p class="lead">Every drop-in figure skating session at city and public rinks across Metro Vancouver, in one list: '
                    f'<b>{len(rs)} sessions</b> in the next 7 days at {nr} rinks in {nc} cities. For skaters who want extra ice for jumps, spins and '
                    f'programs between lessons and club sessions. {when}, checked against official booking pages.</p>'
                    + finder_cta(f"/?type={e(t)}&amp;week=1", "Find figure skating ice near you in the finder") +
                    f'<div class="toc" role="group" aria-label="Show sessions for">'
                    f'<button type="button" class="chip" data-fsg="all" aria-pressed="true">All sessions</button>'
                    f'<button type="button" class="chip" data-fsg="adult" aria-pressed="false">Adults</button>'
                    f'<button type="button" class="chip" data-fsg="youth" aria-pressed="false">Kids &amp; youth</button></div>'
                    f'<p class="muted" style="font-size:14px">Sessions open to all ages show under both.</p>'
                    f'<h2 id="guide">Rink guide</h2><p class="muted">Who each rink\'s sessions are for, and whether coaches can teach on them. '
                    f'"Not stated" means the rink doesn\'t say: ask at the front desk before booking a lesson.</p>{fs_guide(base, rs)}'
                    f'<h2>Good to know</h2><ul>'
                    f'<li><b>Book ahead where you can.</b> Surrey opens sign-up 72 hours before; Richmond opens the Monday a week before; '
                    f'Burnaby, New Westminster, Vancouver, West Vancouver and White Rock let you reserve a spot online. <a href="/how-to-book/">How booking works in each city →</a></li>'
                    f'<li><b>Wear figure skates.</b> These sessions are for figure skaters, not hockey skates or lap skating.</li>'
                    f'<li><b>The ice and the music are shared.</b> Spins in the middle, jumps at the ends, and watch for skaters doing programs.</li>'
                    f'<li><b>Club freestyle ice isn\'t listed here.</b> Skating clubs sell their own practice sessions to members; ask your club or coach.</li></ul>'
                    f'<h2>Figure skating times for the next 7 days</h2>{schedule_tables(rs, True, fs=True)}'
                    f'<h2>By city</h2><ul class="links">{citylist}</ul>{more}{FS_JS}')
        else:
          body = (f'<p class="lead">All {e(plural)} in the next 7 days across Metro Vancouver: <b>{len(rs)} sessions</b> at {nr} rinks in {nc} cities. '
                  f'{when}, checked against official city and rink booking pages.</p>'
                  + finder_cta(f"/?type={e(t).replace(' ', '%20').replace('&amp;', '%26')}&amp;week=1", f"Find {noun.lower()} near you in the finder")
                  + coming_up(rs)
                  + f'<h2>By city</h2><ul class="links">{citylist}</ul>'
                  f'<h2>{e(noun)} times for the next 7 days</h2>{schedule_tables(rs, True)}{more}')
        ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": SITE + "/"},
            {"@type": "ListItem", "position": 2, "name": noun, "item": f"{SITE}/{sl}/"}]}
        os.makedirs(os.path.join(ROOT, sl), exist_ok=True)
        open(os.path.join(ROOT, sl, "index.html"), "w", encoding="utf-8").write(page(f"{sl}/", title, desc, h1, crumbs(noun), body, ld, UPD["ice"], daily=True))
        paths.append(f"{sl}/")

    # today's page: the single most common question ("what's on today?"), answered on one page
    tday = datetime.datetime.now(TZ).date()
    rs = [r for r in rows if r["date"] == tday.isoformat()]
    tc = Counter(r["type"] for r in rs)
    nice = f'{tday.strftime("%A, %B")} {tday.day}'
    title = f"Public Skating & Stick and Puck Today – Vancouver & Lower Mainland ({tday.strftime('%b')} {tday.day}) | Open Ice Finder"
    desc = (f"Every drop-in ice time today, {nice}, across Metro Vancouver: {len(rs)} sessions of public skating, stick & puck, "
            f"drop-in hockey and more at {len({r['rink'] for r in rs})} rinks. Checked against official booking pages several times a day.")
    counts = " · ".join(f'<a href="/{TYPES[t][0]}/">{e(t)}</a> <span class="muted">({n})</span>' for t, n in tc.most_common())
    body = (f'<p class="lead" id="todayLead" data-date="{tday.isoformat()}"><b>{len(rs)} drop-in ice sessions</b> today, {e(nice)}, '
            f'at {len({r["rink"] for r in rs})} rinks across Metro Vancouver. {when}, checked against official booking pages.</p>'
            f'<p id="staleNote" class="muted" hidden><b>This list is for {e(nice)}.</b> <a href="/">Open the finder for today\'s times →</a></p>'
            + finder_cta("/", "Open the finder for today")
            + f'<p>{counts}</p>'
            f'<h2>Today\'s ice times, earliest first</h2>{schedule_tables(rs, True)}'
            f'<p class="muted">Looking further ahead? Every city and type page lists the next 7 days.</p>{more}'
            f'<script>(function(){{var p=document.getElementById("todayLead"),d=new Date(),t=d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");'
            f'if(p&&p.dataset.date!==t)document.getElementById("staleNote").hidden=false;}})();</script>')
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Today", "item": f"{SITE}/today/"}]}
    os.makedirs(os.path.join(ROOT, "today"), exist_ok=True)
    open(os.path.join(ROOT, "today", "index.html"), "w", encoding="utf-8").write(
        page("today/", title, desc, "Drop-in ice times today", crumbs("Today"), body, ld, UPD["ice"], daily=True))
    paths.append("today/")

    # free & toonie skating: "toonie skate", "free skating vancouver", "cheap skating" searches
    rs = [r for r in rows if cheap(r)]
    nr = len({r["rink"] for r in rs}); ncs = sorted({r["city"] for r in rs})
    nx = next_up(rs)
    title = "Free & Toonie ($2) Skating in Vancouver & the Lower Mainland – This Week | Open Ice Finder"
    desc = ((f"{len(rs)} free or $2 toonie skates, stick & puck and hockey sessions in the next 7 days at {nr} rinks in "
             f"{', '.join(ncs[:4])}{' & more' if len(ncs) > 4 else ''}. "
             + (f"Next: {nx['session']}, {when_txt(nx)}, {rink_short(nx['rink'])}. " if nx else "") + f"{checked_txt().capitalize()}.")
            if rs else "Free and $2 toonie skates across Metro Vancouver. None are posted for the next 7 days; they show here as soon as cities post them.")
    bycity = Counter(r["city"] for r in rs)
    clist = " ".join(f'<li><a href="/{slug(c)}/">{e(c)}</a> <span class="muted">({n})</span></li>' for c, n in sorted(bycity.items()))
    body = (f'<p class="lead">Every drop-in session in the next 7 days that costs <b>$2 (a toonie) or nothing</b>: '
            f'<b>{len(rs)} session{"s" if len(rs) != 1 else ""}</b> at {nr} rink{"s" if nr != 1 else ""} across Metro Vancouver and the Fraser Valley, '
            f'from toonie public skates to $2 family skates and stick &amp; puck. {when}, checked against official booking pages.</p>'
            + finder_cta("/?week=1", "Open the finder")
            + coming_up(rs)
            + f'<h2>Free &amp; toonie sessions: the next 7 days</h2>{schedule_tables(rs, True)}'
            + (f'<h2>By city</h2><ul class="links">{clist}</ul>' if clist else "")
            + '<h2>Good to know</h2><ul>'
              '<li><b>Delta:</b> kids and youth who live in Delta skate free at Delta\'s public skates; adults pay the usual price, so those sessions aren\'t listed above.</li>'
              '<li><b>Rentals cost extra</b> at most rinks, even at a toonie skate. Bring your own skates and helmet to keep it at $2.</li>'
              '<li><b>Toonie skates can fill up</b> on holidays and weekends. Arrive early, or check whether the rink takes bookings: '
              '<a href="/how-to-book/">how booking works in each city</a>.</li></ul>'
            + f'<p class="muted"><a href="/public-skating/">All public skating, any price →</a></p>{more}')
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Free & toonie skating", "item": f"{SITE}/free-and-toonie-skating/"}]}
    write("free-and-toonie-skating", page("free-and-toonie-skating/", title, desc, "Free & toonie ($2) skating", crumbs("Free & toonie skating"), body, ld, UPD["ice"], daily=True))
    paths.append("free-and-toonie-skating/")

    # how-to-book guide
    hb_title = "How to Book Drop-in Hockey, Skating, Pickleball & Gym Sports in Metro Vancouver | Open Ice Finder"
    hb_desc = "Which Lower Mainland drop-in ice and gym sports need booking, when booking opens in each city, and direct links to each booking page."
    hb_ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Open Ice Finder", "item": f"{SITE}/"},
        {"@type": "ListItem", "position": 2, "name": "How to book", "item": f"{SITE}/how-to-book/"}]}
    os.makedirs(os.path.join(ROOT, "how-to-book"), exist_ok=True)
    open(os.path.join(ROOT, "how-to-book", "index.html"), "w", encoding="utf-8").write(
        page("how-to-book/", hb_title, hb_desc, "How to book drop-in ice & sports", crumbs("How to book"), how_to_book_body(), hb_ld))
    paths.append("how-to-book/")

    # places + sport pages
    more_paths, hub_links, places_by_city = build_places_and_sports(snap, rows, when)
    paths += more_paths

    # remove pages for cities/types that dropped out of the data
    keep = {p.strip("/") for p in paths} | {"sports", "places", "nyc"} | set(REGION_PAGES)  # nyc + Alberta: separate region finders, not built here
    for d in os.listdir(ROOT):
        fp = os.path.join(ROOT, d, "index.html")
        if os.path.isdir(os.path.join(ROOT, d)) and os.path.exists(fp) and d not in keep and d not in {"tools", ".git"}:
            if "Open Ice Finder" in open(fp, encoding="utf-8").read(2000):
                shutil.rmtree(os.path.join(ROOT, d))

    # browse links on the main page
    slinks = " ".join(f'<li><a href="/sports/{sl}/">{e(n)}</a></li>' for sl, n, _ in hub_links)
    block = (f'<!--SEO-LINKS--><section class="browse" aria-label="Browse ice times by city and type">'
             f'<h2>Browse this week\'s ice times</h2><p><a href="/today/">Public skating &amp; stick and puck today →</a> · <a href="/free-and-toonie-skating/">Free &amp; toonie ($2) skating →</a></p><p>By city:</p><ul>{clinks}</ul><p>By type of ice time:</p><ul>{tlinks}</ul>'
             f'<p>Drop-in sports:</p><ul>{slinks}</ul><p><a href="/places/">Every rink &amp; community centre →</a></p></section><!--/SEO-LINKS-->')
    idx2 = re.sub(r"<!--SEO-LINKS-->.*?<!--/SEO-LINKS-->", lambda m: block, idx, flags=re.S)
    glance = glance_block(rows, UPD["ice"])
    if "<!--GLANCE-->" in idx2:
        idx2 = re.sub(r"<!--GLANCE-->.*?<!--/GLANCE-->", lambda m: glance, idx2, flags=re.S)
    else:
        idx2 = idx2.replace("<!--SEO-LINKS-->", glance + "\n<!--SEO-LINKS-->", 1)
    rules = {rk: [c, rn, n, FS_AGES.get(rk, "")] for rk, (c, rn, n) in FS_RINK.items()}
    rules.update({rk: ["", "", "", a] for rk, a in FS_AGES.items() if rk not in rules})
    idx2 = re.sub(r"/\*FSRULES\*/.*?/\*/FSRULES\*/", lambda m: "/*FSRULES*/const FS_RULES = " + json.dumps(rules, ensure_ascii=False) + "/*/FSRULES*/", idx2, flags=re.S)
    if idx2 != idx:
        open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8").write(idx2)

    today = datetime.datetime.now(TZ).date().isoformat()
    urls = [SITE + "/", SITE + "/sports/", SITE + "/nyc/"] + [u for rg in REGION_PAGES if os.path.isdir(os.path.join(ROOT, rg)) for u in [f"{SITE}/{rg}/"] + [f"{SITE}/{rg}/{d}/" for d in sorted(os.listdir(os.path.join(ROOT, rg))) if os.path.isfile(os.path.join(ROOT, rg, d, "index.html"))]] + [f"{SITE}/{p}" for p in paths]  # /sports/ is the multi-sport Drop-in Finder; /nyc/ the NYC finder
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f"  <url><loc>{u}</loc><lastmod>{today}</lastmod><changefreq>{'weekly' if '/sports/' in u[len(SITE):] or u.endswith('/how-to-book/') else 'daily'}</changefreq></url>" for u in urls]
    sm.append("</urlset>")
    open(os.path.join(ROOT, "sitemap.xml"), "w").write("\n".join(sm) + "\n")
    open(os.path.join(ROOT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")
    open(os.path.join(ROOT, "llms.txt"), "w", encoding="utf-8").write(llms_txt(cities, types_present, rows, updated))
    print(f"{len(paths)} pages + sitemap ({len(urls)} URLs) + llms.txt")


def llms_txt(cities, types_present, rows, updated):
    """A plain-text guide for AI assistants and agents (the llms.txt convention: https://llmstxt.org)."""
    city_lines = "\n".join(f"- [{c}]({SITE}/{slug(c)}/): drop-in ice times in {c} for the next 7 days" for c in cities)
    type_lines = "\n".join(f"- [{noun}]({SITE}/{sl}/): every {noun.lower()} session across Metro Vancouver, next 7 days"
                            for t, (sl, noun, _) in TYPES.items() if t in types_present)
    n_rinks = len({r["rink"] for r in rows})
    ed = os.path.join(ROOT, "edmonton")
    ed_types = sorted(d for d in os.listdir(ed) if os.path.isfile(os.path.join(ed, d, "index.html"))) if os.path.isdir(ed) else []
    EDMONTON_LLMS = (f"- [Edmonton finder]({SITE}/edmonton/): City of Edmonton drop-in public skating (free), older adult skating and shinny, plus Leduc, Spruce Grove, Beaumont and Fort Saskatchewan; refreshed daily from each city's schedule, with a plain-text list in the page\n"
                     + (f"  - " + ", ".join(f"[{d.replace('-', ' ')}]({SITE}/edmonton/{d}/)" for d in ed_types) + ": next 7 days as plain HTML\n" if ed_types else "")
                     if os.path.isdir(ed) else "")
    return f"""# Open Ice Finder (icetimes.ca)

> Free, independent finder for drop-in ice times in Metro Vancouver and the Lower Mainland, BC, Canada: public skating, adult and family skates, stick & puck, drop-in hockey (shinny) and figure skating at about {n_rinks} city and private rinks. Times are read from each city's or rink's official booking pages several times a day and cover the next 7 days. Last updated {updated or "daily"}.

Use these pages to answer questions like "where can I skate today", "stick and puck near Surrey this week" or "drop-in hockey tonight in Vancouver". Every page is plain HTML with the times in the page text. Times can change at short notice, so point people to the official booking link shown for each session, and tell them to check the rink before going. Many sessions must be booked ahead (often 48 to 72 hours, or from 6am a week before); see How to book.

## Main pages

- [Today]({SITE}/today/): every drop-in ice session today, earliest first
- [Finder]({SITE}/): interactive finder with filters for type, city, day, time and distance (needs JavaScript; the static pages below have the same data)
- [How to book]({SITE}/how-to-book/): which sessions need booking, when booking opens in each city, and links to each booking site
- [All rinks]({SITE}/places/): one page per rink and community centre, with address and the next 7 days of times

## By city

{city_lines}

## By type of ice time

{type_lines}

## Other

- [Calgary finder]({SITE}/calgary/): City of Calgary drop-in public skating, 50+ skating, sticks pucks & rings and adult shinny, weekly schedule with a plain-text list in the page
  - [Calgary drop-in hockey & shinny]({SITE}/calgary/drop-in-hockey/), [sticks, pucks & rings]({SITE}/calgary/stick-and-puck/), [public skating]({SITE}/calgary/public-skating/), [50+ skating]({SITE}/calgary/50-plus-skating/): next 7 days as plain HTML
{EDMONTON_LLMS}- [Drop-in sports finder]({SITE}/sports/): pickleball, basketball, volleyball, badminton and other gym drop-ins (updated weekly)
- [Sitemap]({SITE}/sitemap.xml)
"""



if __name__ == "__main__":
    main()
