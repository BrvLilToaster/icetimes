"""Copy the ice sessions from index.html (SNAPSHOT + VALID_TO) into the /sports/ finder, so both pages agree.

The sports page keeps its own gym & court rows; only its skate / stick & puck / hockey rows are replaced.
Run after any change to index.html's SNAPSHOT:  python3 tools/sync_sports_ice.py
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN, SPORTS = ROOT / "index.html", ROOT / "sports" / "index.html"
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
ICE_IDX = {"Stick & Puck": 1, "Drop-in Hockey": 2}   # every other ice type is a skate (0)


def main():
    m, s = MAIN.read_text(encoding="utf-8"), SPORTS.read_text(encoding="utf-8")
    snap = json.loads(re.search(r"const SNAPSHOT = (\[.*?\]);", m, re.S).group(1))
    rinks = json.loads(re.sub(r",\s*}", "}", re.search(r"const RINKS = (\{.*?\});", m, re.S).group(1)))
    valid = dict(re.findall(r'"([^"]+)":\s*"(\d{4}-\d\d-\d\d)"', re.search(r"const VALID_TO = \{(.*?)\};", m, re.S).group(1)))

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
    for r in snap:   # ice first, as before
        if r.get("date"):   # one-day sessions (e.g. a Pro-D Day): the sports finder has no dated rows, so leave them out
            continue
        rows.append([DAYS.index(r["day"]), r["start"], r["end"], ICE_IDX.get(r["type"], 0), intern(r["session"]), intern(r["rink"]),
                     intern(r["city"]), intern(""), intern(r["cost"]), intern(r["booking"]), intern(r["notes"]),
                     intern(r["address"]), intern(r["ages"]), 1 if r.get("priv") else 0, intern(r.get("link", ""))])
    for a in data["r"]:
        if a[3] in (0, 1, 2):
            continue
        b = list(a)
        for k in range(4, 13):
            b[k] = intern(old[a[k]])
        b[14] = intern(old[a[14]])
        rows.append(b)
    data["s"], data["r"] = strings, rows
    for r in snap:
        if r["rink"] not in data["c"] and r["rink"] in rinks:
            data["c"][r["rink"]] = rinks[r["rink"]]
    s = s[:i] + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + s[end:]

    # each city's ice "published schedule ends" date follows index.html
    vm = re.search(r"const VALID_TO = \{(.*?)\};", s, re.S)
    body = re.sub(r'\s*"[^"]+\|ice":\s*"[^"]*",?', "", vm.group(1)).rstrip().rstrip(",")
    # the sports finder has no dated (holiday) rows and can't pause weekly ones, so where index.html pauses a city's
    # weekly ice for a holiday schedule, end that city's sports "schedule ends" date the day before, to show the notice
    import datetime as _dt
    for r in snap:
        if r.get("off") and r.get("city"):
            cut = (_dt.date.fromisoformat(r["off"][0]) - _dt.timedelta(days=1)).isoformat()
            valid[r["city"]] = min(valid.get(r["city"], cut), cut)
    ice = ", ".join(f'"{c}|ice": "{d}"' for c, d in valid.items())
    s = s[:vm.start(1)] + f"{body},\n  {ice} " + s[vm.end(1):]

    SPORTS.write_text(s, encoding="utf-8")
    n_ice = sum(1 for a in rows if a[3] in (0, 1, 2))
    print(f"sports page: {n_ice} ice rows synced, {len(rows) - n_ice} gym & court rows kept")


if __name__ == "__main__":
    main()
