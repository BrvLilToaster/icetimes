"""Builds a region page (e.g. icetimes.ca/calgary/, /edmonton/) from the main Lower Mainland page.

    python3 tools/build_region.py calgary

The region's schedule and settings live in tools/regions/<slug>.json. The page itself is copied from
index.html every time, so new features on the main finder carry over automatically; only the data,
the region wording and a few region-specific rules are swapped. If index.html changes so much that a
swap can't be made, the script stops with an error instead of publishing a half-converted page.
"""
import html
import json
import re
import datetime
import sys
import zoneinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sub1(pattern, repl, text, flags=0, count=1, what=""):
    """re.sub that insists the pattern is found (count = how many times it must match, 0 = at least once)."""
    new, n = re.subn(pattern, lambda m: repl if not callable(repl) else repl(m), text, flags=flags)
    if n == 0 or (count and n != count):
        sys.exit(f"build_region: expected {count or '1+'} match(es) for {what or pattern!r}, found {n}")
    return new


def js(v):
    return json.dumps(v, ensure_ascii=False)


def fmt(m):
    h, mi = divmod(m, 60)
    ap = "am" if h < 12 or h == 24 else "pm"
    h = h % 12 or 12
    return f"{h}{':%02d' % mi if mi else ''}{ap}"


def glance(cfg):
    """Plain-HTML list of the weekly pattern, for search engines and no-JS readers."""
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    groups = [(n, t) for t, sl, n, _ in region_types(cfg)]
    out = ['<!--GLANCE--><section class="browse glance" aria-labelledby="glanceH"><details><summary>'
           f'<h2 id="glanceH">{html.escape(cfg["region"])} drop-in ice times as a plain list</h2></summary>'
           f'<p>{html.escape(cfg["schedule_note"])}, checked {html.escape(cfg["checked"])}. '
           + "".join(f'{html.escape(t)} times come from the {html.escape(t)} schedule. ' for t in sorted({r["city"] for r in cfg["snapshot"]} - {cfg["region"]}))
           + f'Times can change; check the rink\'s own schedule before you go.</p>']
    rows = sorted(cfg["snapshot"], key=lambda r: (r.get("date", ""), days.index(r["day"]), r["start"]))
    for title, types in groups:
        sel = [r for r in rows if r["type"] in types]
        if not sel:
            continue
        out.append(f"<h3>{html.escape(title)}</h3><ul>")
        for r in sel:
            when = datetime.date.fromisoformat(r["date"]).strftime("%a %b %-d") if r.get("date") else r["day"]
            out.append(f'<li>{when} {fmt(r["start"])}–{fmt(r["end"])}: {html.escape(r["session"])}, '
                       f'{html.escape(r["rink"])}{" (" + html.escape(r["ages"]) + ")" if r["ages"] else ""}</li>')
        out.append("</ul>")
    out.append("</details></section><!--/GLANCE-->")
    return "".join(out)


def build(slug):
    cfg = json.loads((ROOT / "tools" / "regions" / f"{slug}.json").read_text())
    src = (ROOT / "index.html").read_text()
    reg, prov, url = cfg["region"], cfg["province"], f"https://icetimes.ca/{slug}/"
    s = src

    # --- head: title, description, canonical, social, structured data
    s = sub1(r"<title>.*?</title>", f"<title>{html.escape(cfg['title'])}</title>", s, what="title")
    s = sub1(r'(<meta name="description" content=")[^"]*', lambda m: m.group(1) + html.escape(cfg["description"]), s, what="description")
    s = sub1(r'<link rel="canonical" href="[^"]*">', f'<link rel="canonical" href="{url}">', s, what="canonical")
    s = sub1(r'(<meta property="og:title" content=")[^"]*', lambda m: m.group(1) + html.escape(cfg["og_title"]), s, what="og:title")
    s = sub1(r'(<meta property="og:url" content=")[^"]*', lambda m: m.group(1) + url, s, what="og:url")
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": cfg["og_title"], "url": url,
          "description": cfg["description"], "inLanguage": ["en-CA", "fr-CA"],
          "isPartOf": {"@type": "WebSite", "name": "Open Ice Finder", "url": "https://icetimes.ca/"},
          "mainEntity": {"@type": "ItemList", "name": f"{reg} rinks with drop-in ice times", "itemListElement": [
              {"@type": "ListItem", "position": i + 1, "item": {
                  "@type": "IceRink", "name": rink,
                  "address": {"@type": "PostalAddress", "streetAddress": addr.split(",")[0], "addressLocality": reg,
                              "addressRegion": prov, "addressCountry": "CA"},
                  "geo": {"@type": "GeoCoordinates", "latitude": cfg["rinks"][rink][0], "longitude": cfg["rinks"][rink][1]}}}
              for i, (rink, addr) in enumerate(sorted({r["rink"]: r["address"] for r in cfg["snapshot"]}.items()))]}}
    s = sub1(r'<script type="application/ld\+json">.*?</script>', f'<script type="application/ld+json">{js(ld)}</script>', s, flags=re.S, what="ld+json")

    # --- region wording (visible text and both languages)
    for a, b in [("Lower Mainland drop-in ice times", f"{reg} drop-in ice times"),
                 ("glace libre dans le Lower Mainland", f"glace libre à {reg}"),
                 ("e.g. Vancouver", f"e.g. {reg}"), ("p. ex. Vancouver", f"p. ex. {reg}"),
                 ("at rinks across the Lower Mainland", f"at rinks across the {cfg['area_name']}" if cfg.get("area_name") else f"at City of {reg} arenas")]:
        s = sub1(re.escape(a), b, s, count=0, what=a)
    s = sub1(r'title: "Drop-in Hockey[^"]*"', f'title: {js(cfg["title"])}', s, what="i18n title en")
    s = sub1(r'title: "Hockey libre[^"]*"', f'title: {js(cfg["title_fr"])}', s, what="i18n title fr")
    # Region collectors run with the main daily job; the wording just says "daily".
    # Header logo goes back to this region's finder, not the Lower Mainland one.
    s = sub1(re.escape('<a class="brand-home" href="/" aria-label="Open Ice Finder home">'),
             f'<a class="brand-home" href="/{slug}/" aria-label="Open Ice Finder {html.escape(reg)} home">', s, what="brand-home")
    s = sub1(r"checked (?:twice daily|several times a day)", "checked daily", s, count=0)
    s = sub1(r"vérifié (?:deux|trois|plusieurs) fois par jour", "vérifié chaque jour", s, count=0)
    s = sub1(r'(<span id="srctext">Last updated <b>)[^<]*', lambda m: m.group(1) + cfg["checked"], s, what="srctext")

    # --- data
    s = sub1(r"const SNAPSHOT = \[.*?\];\n", lambda m: f"const SNAPSHOT = {js(cfg['snapshot'])};\n", s, flags=re.S, what="SNAPSHOT")
    s = sub1(r"const RINKS = \{.*?\n\};\n", lambda m: f"const RINKS = {js(cfg['rinks'])};\n", s, flags=re.S, what="RINKS")
    s = sub1(r"const PLACES = \[.*?\n\];\n", lambda m: f"const PLACES = {js(cfg['places'])};\n", s, flags=re.S, what="PLACES")
    s = sub1(r"const CITY_LINKS = \{.*?\n\};\n", lambda m: f"const CITY_LINKS = {js(cfg['city_links'])};\n", s, flags=re.S, what="CITY_LINKS")
    s = sub1(r"const PRIVATE_LINKS = \{.*?\};\n", "const PRIVATE_LINKS = {};\n", s, flags=re.S, what="PRIVATE_LINKS")
    s = sub1(r"const VALID_TO = \{.*?\};\n", lambda m: f"const VALID_TO = {js(cfg.get('valid_to', {}))};\n", s, flags=re.S, what="VALID_TO")
    s = sub1(r"const WEEKLY = \[.*?\];\n", f"const WEEKLY = {js(list(cfg['city_links']))};\n", s, what="WEEKLY")
    # Dated sessions from the region's own collector (e.g. tools/collect_edmonton.py), if it has one.
    live = cfg.get("live") or {"checked": "", "cover": [], "rows": []}
    s = sub1(r"/\*LIVE\*/const LIVE = .*?/\*/LIVE\*/", lambda m: f"/*LIVE*/const LIVE = {js(live)};/*/LIVE*/", s, flags=re.S, what="LIVE")
    s = sub1(r"const BUSY = \[.*?\n\];\n", "const BUSY = [];\n", s, flags=re.S, what="BUSY")
    s = sub1(r"const BUSY_AUTO = \[.*?\];\n", "const BUSY_AUTO = [];\n", s, flags=re.S, what="BUSY_AUTO")

    # Only show ice-type chips that this region actually has.
    s = sub1(r"(const TYPE_COLOR = Object\.fromEntries\(TYPES\);)",
             lambda m: "TYPES.splice(0, TYPES.length, ...TYPES.filter(t => SNAPSHOT.some(r => r.type === t[0])));\n" + m.group(1), s, what="TYPES")

    # --- region rules: province for map searches, booking labels and links, help links
    s = sub1(r'", BC"\)', f'", {prov}")', s, count=2, what="province")
    s = sub1(r'(  if \(r\.priv\) return \["privTag"\];\n)',
             lambda m: m.group(1) + '  if (r.bk) return [r.bk];\n' + f'  if (r.city === {js(reg)}) return r.type === "Drop-in Hockey" ? ["bkRegHockey"] : '
             + (f'r.cost === {js(cfg["free_cost"])} ? ["bkRegFree"] : ' if cfg.get("free_cost") else "") + '["bkRegSkate"];\n',
             s, what="bookRule")
    L = cfg["labels"]
    X = cfg.get("extra_labels", {})   # per-town booking labels (row field "bk")
    xen = "".join(f" {k}: {js(v[0])}," for k, v in X.items())
    xfr = "".join(f" {k}: {js(v[1])}," for k, v in X.items())
    s = sub1(r'bkDrop: "Drop-in",', lambda m: f'bkDrop: "Drop-in",{xen} bkRegSkate: {js(L["skate_en"])}, bkRegHockey: {js(L["hockey_en"])}, bkRegFree: {js(L.get("free_en", "Free"))},', s, what="bkDrop en")
    s = sub1(r'bkDrop: "Accès libre",', lambda m: f'bkDrop: "Accès libre",{xfr} bkRegSkate: {js(L["skate_fr"])}, bkRegHockey: {js(L["hockey_fr"])}, bkRegFree: {js(L.get("free_fr", "Gratuit"))},', s, what="bkDrop fr")
    s = sub1(r"const BOOK_LINKS = \{", lambda m: f'const BOOK_LINKS = {{\n  {js(reg)}: r => r.type === "Drop-in Hockey" ? {js(cfg["book_hockey"])} : {js(cfg["book_skate"])},'
             + "".join(f"\n  {js(c)}: {js(u)}," for c, u in cfg.get("book_links", {}).items()), s, what="BOOK_LINKS")
    help_js = (f'const regionHelp = r => r.city !== {js(reg)} && CITY_LINKS[r.city] ? CITY_LINKS[r.city] : '
               f'r.type === "Drop-in Hockey" ? {js(cfg["hockey_link"])} : {js(cfg["city_links"][reg])};\n')
    s = sub1(r"(const HTB_IDS = )", lambda m: help_js + m.group(1), s, what="HTB_IDS")
    s = sub1(re.escape('href="/how-to-book/#${htbId(r)}">'), 'href="${regionHelp(r)}" target="_blank" rel="noopener">', s, what="htb link")
    s = sub1(re.escape('<a href="/how-to-book/" data-track="how_to_book">'),
             f'<a href="{cfg["city_links"][reg]}" target="_blank" rel="noopener" data-track="how_to_book">', s, what="footer htb")

    present = type_pages(cfg)

    # --- static blocks under the finder
    s = sub1(r"<!--GLANCE-->.*?<!--/GLANCE-->", glance(cfg), s, flags=re.S, what="GLANCE")
    s = sub1(r"<!--SEO-LINKS-->.*?<!--/SEO-LINKS-->",
             '<!--SEO-LINKS--><section class="browse" aria-label="Browse ice times"><h2>Browse this week\'s ice times</h2><ul>'
             + "".join(f'<li><a href="/{slug}/{t[1]}/">{html.escape(t[2])} in {html.escape(reg)}</a></li>' for t in present)
             + '</ul><h2>Other regions</h2>'
             '<ul><li><a href="/">Metro Vancouver &amp; Lower Mainland</a></li>'
             + "".join(f'<li><a href="/{o}/">{html.escape(n)}</a></li>' for o, n in OTHER_REGIONS if o != slug)
             + '<li><a href="/nyc/">New York City</a></li></ul>'
             '</section><!--/SEO-LINKS-->', s, flags=re.S, what="SEO-LINKS")

    if "Burnaby" in s.split("const SNAPSHOT")[1].split("const DAYS")[0]:
        sys.exit("build_region: Lower Mainland data still present")
    out = ROOT / slug / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(s)
    print(f"wrote {out.relative_to(ROOT)} ({len(cfg['snapshot'])} weekly sessions)")


# Search-friendly pages, one per type of ice time: /<slug>/drop-in-hockey/ etc.
REGION_TYPES = [  # finder type(s), url, page name, plural noun
    (["Drop-in Hockey"], "drop-in-hockey", "Drop-in Hockey & Shinny", "adult shinny (drop-in hockey) sessions"),
    (["Stick & Puck"], "stick-and-puck", "Sticks, Pucks & Rings (Stick & Puck)", "sticks, pucks & rings sessions"),
    (["Public Skate", "Family Skate", "Youth Skate"], "public-skating", "Public Skating", "public skates"),
    (["Adult Public Skate"], "50-plus-skating", "50+ Leisure Skating", "50+ leisure skates"),
    (["Figure Skating"], "figure-skating", "Figure Skating", "figure skating sessions"),
]


def region_types(cfg):
    """REGION_TYPES with this region's own page names (and url, if it gives one), limited to types it has."""
    out = []
    for t, sl, n, pl in REGION_TYPES:
        o = cfg.get("type_names", {}).get(sl)
        if any(r["type"] in t for r in cfg["snapshot"]):
            out.append((t, o[2] if o and len(o) > 2 else sl, o[0] if o else n, o[1] if o else pl))
    return out
OTHER_REGIONS = [("calgary", "Calgary"), ("edmonton", "Edmonton")]


def type_pages(cfg):
    sys.path.insert(0, str(ROOT / "tools"))
    import build_seo as bs
    reg, slug, prov = cfg["region"], cfg["slug"], cfg["province"]
    bs.TZ = zoneinfo.ZoneInfo(cfg.get("timezone", "America/Edmonton"))
    bs.VALID_TO.update(cfg.get("valid_to", {}))
    today = datetime.datetime.now(bs.TZ).date()
    rows = bs.week_rows(cfg["snapshot"], cfg.get("live") or {}, today)
    e, out = bs.e, []
    present = region_types(cfg)
    others = lambda sl: "".join(f'<li><a href="/{slug}/{x[1]}/">{e(x[2])}</a></li>' for x in present if x[1] != sl)
    for types, sl, noun, plural in present:
        rs = [r for r in rows if r["type"] in types]
        base = [r for r in cfg["snapshot"] + (cfg.get("live") or {}).get("rows", []) if r["type"] in types]
        nr = len({r["rink"] for r in base})
        hockey = "Drop-in Hockey" in types
        book = cfg["book_hockey"] if hockey else cfg["city_links"][reg]
        title = f"{noun} Times in {reg} – This Week | Open Ice Finder"
        towns = sorted({r["city"] for r in base} - {reg})
        names = [f"City of {reg}"] + towns
        where = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        desc = (f"Every {where} drop-in {plural.rstrip('s')} time in the next 7 days: {len(rs)} sessions at {nr} rinks. "
                f"Times, prices and how to book.")
        h1 = f"{noun} in {reg}"
        rinks = "".join(f'<li><b>{e(rk)}</b> <span class="muted">· {e(ad)}</span></li>'
                        for rk, ad in sorted({r["rink"]: r["address"] for r in base}.items()))
        how = cfg["how_hockey"] if hockey else cfg["how_skate"]
        town_how = "".join(f'<p><b>{e(t)}:</b> {e(cfg["town_how"][t]["hockey" if hockey else "skate"])} '
                           f'<a href="{e(cfg["city_links"][t])}" rel="noopener">{e(t)} schedule →</a></p>'
                           for t in towns if t in cfg.get("town_how", {}))
        body = (f'<p class="lead">All {e(where)} {e(plural)} in the next 7 days: <b>{len(rs)} sessions</b> at {nr} rinks, '
                f'from {"each city" if towns else "the City"}\'s published drop-in schedule.</p>'
                f'<a class="cta" href="/{slug}/?type={e(types[0])}&amp;week=1">Find {e(noun.lower())} near you →</a>'
                f'<h2>How to book</h2><p>{"<b>City of " + e(reg) + ":</b> " if towns else ""}{e(how)} <a href="{e(book)}" rel="noopener">Book or check on the City of {reg} site →</a></p>{town_how}'
                f'<h2>{e(noun)} times for the next 7 days</h2>{bs.schedule_tables(rs, False)}'
                f'<h2>Arenas</h2><ul class="rinks">{rinks}</ul>'
                f'<h2>More {e(reg)} ice times</h2><ul class="links"><li><a href="/{slug}/">{e(reg)} finder</a></li>{others(sl)}</ul>')
        place = f"https://icetimes.ca/{slug}/"
        events = bs.dated_events(rs, place, reg)
        for ev in events:
            if "offers" in ev:
                ev["offers"]["url"] = book
        ld = {"@context": "https://schema.org", "@graph": [
            bs.ld_crumbs(("Open Ice Finder", "/"), (reg, f"/{slug}/"), (noun, f"/{slug}/{sl}/")),
            {"@type": "Place", "@id": place, "name": f"{cfg.get('area_name', 'City of ' + reg)} arenas",
             "address": {"@type": "PostalAddress", "addressLocality": reg, "addressRegion": prov, "addressCountry": "CA"}}] + events}
        crumbs = f'<a href="/">Open Ice Finder</a> › <a href="/{slug}/">{e(reg)}</a> › {e(noun)}'
        html_ = bs.page(f"{slug}/{sl}/", title, desc, h1, crumbs, body, ld, today, daily=False)
        html_ = html_.replace('<a class="brand" href="/">', f'<a class="brand" href="/{slug}/">', 1)
        html_ = html_.replace('<a href="/">Search all times →</a>', f'<a href="/{slug}/">Search all {e(reg)} times →</a>', 1)
        html_ = html_.replace('"scheduleTimezone": "America/Vancouver"', f'"scheduleTimezone": "{bs.TZ.key}"')
        bs.write(f"{slug}/{sl}", html_)
        out.append(f"{slug}/{sl}/")
    print("wrote", ", ".join(out))
    return present


if __name__ == "__main__":
    for slug in sys.argv[1:] or [o for o, _ in OTHER_REGIONS]:
        build(slug)
