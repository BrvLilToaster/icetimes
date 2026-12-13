"""Reader for the day-by-day public class lists that several Alberta towns publish on the same booking system
(".../public/Category/ClassList?CategoryGUID=...&StartDate=YYYY-MM-DD": St. Albert, Okotoks, Leduc).

Read-only: it loads the public list pages only. It never signs in, books or adds to a cart.
"""
import datetime as dt, html as htmllib, re


def browse_to_list(page, browse_url):
    """Open a category's browse page and return the ClassList URL template ('...StartDate={d}...')."""
    page.goto(browse_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1500)
    src = page.content()
    m = re.search(r'href="([^"]*?/public/Category/ClassList\?CategoryGUID=[\w-]+)&amp;StartDate=\d{4}-\d{2}-\d{2}([^"]*)"', src, re.I)
    if not m:
        raise RuntimeError(f"no day list link on {browse_url}: " + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", src))[-600:])
    base = htmllib.unescape(m.group(1))
    if base.startswith("/"):
        base = re.match(r"https?://[^/]+", page.url).group(0) + base
    return base + "&StartDate={d}" + htmllib.unescape(m.group(2))


def to_min(text):
    m = re.match(r"\s*(\d{1,2}):(\d{2})\s*([AP])M", text, re.I)
    if not m:
        return None
    return int(m.group(1)) % 12 * 60 + int(m.group(2)) + (720 if m.group(3).upper() == "P" else 0)


def parse_day(src):
    """One day's list -> [(name, start_min, end_min, location, availability)]."""
    out = []
    for blk in src.split('<div class="course-results">')[1:]:
        nm = re.search(r"<h3[^>]*>\s*<a[^>]*>(.*?)</a>", blk, re.S)
        vals = [re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", v))).strip()
                for v in re.findall(r'class="form-value">(.*?)</span>', blk, re.S)]
        if not nm or len(vals) < 2:
            continue
        name = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", nm.group(1)))).strip(" ››")
        start = to_min(vals[0])
        dur = re.match(r"(\d+)\s*min", vals[1])
        if start is None or not dur:
            continue
        loc = vals[2] if len(vals) > 2 else ""
        avail = "full" if re.search(r">\s*(Full|Waitlist)\s*<", blk) else ""
        out.append((name, start, min(start + int(dur.group(1)), 1440), loc, avail))
    return out


def collect_days(page, template, today, days, dump=None):
    """Load one list page per day -> {date: [(name, start, end, location, availability)]}."""
    got = {}
    for i in range(days):
        d = today + dt.timedelta(days=i)
        page.goto(template.format(d=d.isoformat()), wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1000)
        src = page.content()
        if dump:
            dump(f"{d.isoformat()}.html", src)
        if "course-results" not in src and "ClassList" not in src:
            raise RuntimeError(f"{d}: the list did not load")
        got[d] = parse_day(src)
    return got
