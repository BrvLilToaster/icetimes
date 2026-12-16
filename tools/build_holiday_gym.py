"""Holiday (winter break) gym & court drop-ins for the /sports/ finder.

Reads data/holiday_gym/*.txt, typed by hand from each city's posted winter-break schedule, and writes the
/*HOLIDAY_GYM*/ ... /*/HOLIDAY_GYM*/ block in sports/index.html. collect_gym.py never touches this block.

Line formats (# starts a comment):
  @cover VENUE|MMDD|MMDD      the venue's holiday schedule covers these dates: its weekly rows are hidden there
                              (a covered venue with no rows on a date is closed that day)
  @hours VENUE|MMDD|HH:MM|HH:MM   facility hours that day; weekly sessions outside them are hidden (00:00-00:00 = closed)
  VENUE|MMDD,MMDD,...|HH:MM|HH:MM|Session name    one session on each listed date

Dates are MMDD: December is 2026, January 2027.
Run: python3 tools/build_holiday_gym.py
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_gym as cg  # noqa: E402

SRC = cg.ROOT / "data" / "holiday_gym"


def iso(mmdd):
    return ("2026" if mmdd[:2] == "12" else "2027") + "-" + mmdd[:2] + "-" + mmdd[2:]


def mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def main():
    src, data = cg.load_page()
    S = data["s"]
    city_of = {S[r[5]]: S[r[6]] for r in data["r"]}
    cover, hours, rows, unknown = {}, {}, [], set()
    for f in sorted(SRC.glob("*.txt")):
        for ln, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            p = [x.strip() for x in line.split("|")]
            if p[0].startswith("@cover "):
                cover[p[0][7:]] = [iso(p[1]), iso(p[2])]
            elif p[0].startswith("@hours "):
                hours.setdefault(p[0][7:], {})[iso(p[1])] = [mins(p[2]), mins(p[3])]
            else:
                venue, dates, a, b, name = p
                sport = cg.sport_of(name)
                if not sport:
                    print(f"{f.name}:{ln}: no sport for {name!r}, skipped")
                    continue
                if venue not in city_of:
                    unknown.add(venue)
                for d in dates.split(","):
                    rows.append({"date": iso(d), "start": mins(a), "end": mins(b), "sport": sport, "session": name,
                                 "venue": venue, "city": city_of.get(venue, ""), "room": "", "link": ""})
    for v in list(cover) + list(hours):
        if v not in city_of:
            unknown.add(v)
    if unknown:
        sys.exit("Unknown venue names (must match the page): " + ", ".join(sorted(unknown)))
    strings, idx = [], {}

    def si(x):
        if x not in idx:
            idx[x] = len(strings); strings.append(x)
        return idx[x]
    compact = cg.to_compact(rows, data)
    rr = [[r[0], r[1], r[2], r[3]] + [si(x) for x in r[4:13]] + [r[13], si(r[14])] for r in compact]
    block = "/*HOLIDAY_GYM*/const HOLIDAY_GYM = " + json.dumps({"cover": cover, "hours": hours, "s": strings, "r": rr},
                                                              ensure_ascii=False, separators=(",", ":")) + ";/*/HOLIDAY_GYM*/"
    if "/*HOLIDAY_GYM*/" not in src:
        sys.exit("sports/index.html has no /*HOLIDAY_GYM*/ block")
    cg.SPORTS.write_text(re.sub(r"/\*HOLIDAY_GYM\*/.*?/\*/HOLIDAY_GYM\*/", lambda m: block, src, flags=re.S), encoding="utf-8")
    print(f"Wrote {len(rr)} holiday sessions; {len(cover)} venues on holiday schedules; {len(hours)} with holiday hours")


if __name__ == "__main__":
    main()
