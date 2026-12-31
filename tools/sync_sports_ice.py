"""Copy the ice sessions from index.html into the /sports/ finder, so both pages agree.

Copies everything the ice finder knows: the weekly rows (with any holiday pause, "off"), one-day and holiday rows
("date", "pre"), and the live rows read from booking pages (LIVE.rows, with spots left) plus what each live check
covers (LIVE.cover). They go into the sports page's /*ICE_DATA*/ block; its DATA keeps only gym & court rows.
Each city's ice "schedule ends" date (VALID_TO) follows index.html.

Run after any change to index.html's SNAPSHOT or LIVE:  python3 tools/sync_sports_ice.py
(The collect workflow runs it after every collection.)
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN, SPORTS = ROOT / "index.html", ROOT / "sports" / "index.html"
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
ICE_IDX = {"Stick & Puck": 1, "Drop-in Hockey": 2}   # every other ice type is a skate (0)


def main():
    m, s = MAIN.read_text(encoding="utf-8"), SPORTS.read_text(encoding="utf-8")
    snap = json.loads(re.search(r"const SNAPSHOT = (\[.*?\]);", m, re.S).group(1))
    live = json.loads(re.search(r"/\*LIVE\*/const LIVE = (\{.*?\});", m, re.S).group(1))
    rinks = json.loads(re.sub(r",\s*}", "}", re.search(r"const RINKS = (\{.*?\});", m, re.S).group(1)))
    valid = dict(re.findall(r'"([^"]+)":\s*"(\d{4}-\d\d-\d\d)"', re.search(r"const VALID_TO = \{(.*?)\};", m, re.S).group(1)))

    # 1. the sports DATA keeps only its gym & court rows (and gains map points for any new rink)
    key = "const DATA = "
    i = s.index(key) + len(key)
    data, end = json.JSONDecoder().raw_decode(s, i)
    old = data["s"]
    strings, index = [], {}

    def intern(x):
        x = x or ""
        if x not in index:
            index[x] = len(strings)
            strings.append(x)
        return index[x]
    rows = []
    for a in data["r"]:
        if a[3] in (0, 1, 2):
            continue
        b = list(a)
        for k in range(4, 13):
            b[k] = intern(old[a[k]])
        b[14] = intern(old[a[14]])
        rows.append(b)
    data["s"], data["r"] = strings, rows
    for r in snap + live["rows"]:
        if r["rink"] not in data["c"] and r["rink"] in rinks:
            data["c"][r["rink"]] = rinks[r["rink"]]
    s = s[:i] + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + s[end:]

    # 2. every ice row, weekly, dated and live, into ICE_DATA
    istr, iidx = [], {}

    def si(x):
        x = x or ""
        if x not in iidx:
            iidx[x] = len(istr)
            istr.append(x)
        return iidx[x]
    out = []
    for r, is_live in [(r, 0) for r in snap] + [(r, 1) for r in live["rows"]]:
        out.append([DAYS.index(r["day"]), r["start"], r["end"], ICE_IDX.get(r["type"], 0), si(r["session"]), si(r["rink"]),
                    si(r["city"]), si(r["ages"]), si(r["cost"]), si(r["booking"]), si(r.get("notes")), si(r["address"]),
                    1 if r.get("priv") else 0, si(r.get("link")), si(r["type"]), r.get("date") or "", 1 if r.get("pre") else 0,
                    r.get("off") or 0, is_live, r.get("spots"), 1 if r.get("full") else 0])
    block = "/*ICE_DATA*/const ICE_DATA = " + json.dumps({"checked": live.get("checked", ""), "cover": live["cover"], "s": istr, "r": out},
                                                         ensure_ascii=False, separators=(",", ":")) + ";/*/ICE_DATA*/"
    if "/*ICE_DATA*/" not in s:
        raise SystemExit("sports/index.html has no /*ICE_DATA*/ block")
    s = re.sub(r"/\*ICE_DATA\*/.*?/\*/ICE_DATA\*/", lambda _: block, s, flags=re.S)

    # 3. each city's ice "published schedule ends" date follows index.html
    vm = re.search(r"const VALID_TO = \{(.*?)\};", s, re.S)
    body = re.sub(r'\s*"[^"]+\|ice":\s*"[^"]*",?', "", vm.group(1)).rstrip().rstrip(",")
    ice = ", ".join(f'"{c}|ice": "{d}"' for c, d in valid.items())
    s = s[:vm.start(1)] + f"{body},\n  {ice} " + s[vm.end(1):]

    SPORTS.write_text(s, encoding="utf-8")
    print(f"sports page: {len(out)} ice rows synced ({sum(1 for r in out if r[18])} live, "
          f"{sum(1 for r in out if r[15] and not r[18])} dated), {len(rows)} gym & court rows kept")


if __name__ == "__main__":
    main()
