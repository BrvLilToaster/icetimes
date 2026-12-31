"""Load a city's weekly gym & court drop-in schedule into /sports/ from data/weekly_gym/<city>.txt.

Each file is typed from the city's published seasonal schedule (PDF or web page). Format:
    @city Richmond                 the city (as on the page)
    @valid 2027-03-14              last day the published schedule runs; sets VALID_TO["<city>|gym"]
    @replace city                  replace every gym row in the city ...
    @replace venues                ... or only the rows of venues named in this file
    @sports badminton,pickleball   optional: only replace rows of these sports (others kept)
    @venue NAME|address|cost|booking|link     metadata for a venue not yet on the page
    VENUE|DAYS|HH:MM|HH:MM|sport|Name|room|notes     DAYS = Mon,Wed or Mon-Fri; room defaults to Gym ("-" = none)
Cost, booking info, address and link come from the venue's existing rows (or its @venue line).

    python3 tools/build_weekly_gym.py data/weekly_gym/richmond.txt [...]
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPORTS = ROOT / "sports" / "index.html"
SPK = "skate sp hockey basketball volleyball soccer floorhockey netball badminton pickleball tabletennis tennis opengym".split()
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def days_of(spec):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = (DAYS.index(x) for x in part.split("-"))
            out += list(range(a, b + 1)) if a <= b else list(range(a, 7)) + list(range(0, b + 1))
        else:
            out.append(DAYS.index(part))
    return out


def mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def load(path, data, valid):
    S = data["s"]
    meta, rows, venues = {}, [], set()
    city, replace, sports, until = None, "venues", None, None
    for ln, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            k, _, v = line[1:].partition(" ")
            v = v.strip()
            if k == "city": city = v
            elif k == "valid": until = v
            elif k == "replace": replace = v
            elif k == "sports": sports = {SPK.index(x.strip()) for x in v.split(",")}
            elif k == "venue":
                n, addr, cost, book, link = (v.split("|") + [""] * 5)[:5]
                meta[n] = {"address": addr, "cost": cost, "booking": book, "link": link}
            elif k == "from": pass
            else: raise SystemExit(f"{path}:{ln}: unknown @{k}")
            continue
        f = line.split("|")
        if len(f) < 6:
            raise SystemExit(f"{path}:{ln}: need VENUE|DAYS|START|END|SPORT|NAME")
        venue, dspec, st, en, sp, name = f[:6]
        room = (f[6] if len(f) > 6 else "") or "Gym"
        room = "" if room == "-" else room
        notes = f[7] if len(f) > 7 else ""
        if sp not in SPK or SPK.index(sp) < 3:
            raise SystemExit(f"{path}:{ln}: bad sport {sp!r}")
        e = mins(en) + (1440 if mins(en) <= mins(st) else 0)
        venues.add(venue)
        for d in days_of(dspec):
            rows.append((d, mins(st), e, SPK.index(sp), name, venue, room, notes))
    if not city:
        raise SystemExit(f"{path}: missing @city")

    # metadata from the venue's current rows
    for a in data["r"]:
        v = S[a[5]]
        if v in venues and v not in meta and S[a[6]] == city and a[3] >= 3:
            meta[v] = {"address": S[a[11]], "cost": S[a[8]], "booking": S[a[9]], "link": S[a[14]], "ages": S[a[12]]}
    missing = venues - set(meta)
    if missing:
        raise SystemExit(f"{path}: no existing rows or @venue line for {sorted(missing)}")

    def drop(a):
        if a[3] < 3 or S[a[6]] != city:
            return False
        if replace == "venues" and S[a[5]] not in venues:
            return False
        return sports is None or a[3] in sports
    before = len(data["r"])
    data["r"] = [a for a in data["r"] if not drop(a)]
    removed = before - len(data["r"])
    idx = {x: i for i, x in enumerate(S)}

    def si(x):
        x = x or ""
        if x not in idx:
            idx[x] = len(S)
            S.append(x)
        return idx[x]
    for d, st, en, sp, name, venue, room, notes in rows:
        m = meta[venue]
        data["r"].append([d, st, en, sp, si(name), si(venue), si(city), si(room), si(m["cost"]), si(m["booking"]), si(notes),
                          si(m["address"]), si(m.get("ages", "")), 0, si(m["link"])])
    if until:
        valid[city] = until
    print(f"{city}: {removed} weekly gym rows replaced by {len(rows)} from {Path(path).name}")


def main():
    s = SPORTS.read_text(encoding="utf-8")
    key = "const DATA = "
    i = s.index(key) + len(key)
    data, end = json.JSONDecoder().raw_decode(s, i)
    valid = {}
    for p in sys.argv[1:]:
        load(p, data, valid)
    # drop strings nothing uses any more
    used = sorted({a[k] for a in data["r"] for k in list(range(4, 13)) + [14]})
    remap = {o: n for n, o in enumerate(used)}
    data["s"] = [data["s"][o] for o in used]
    for a in data["r"]:
        for k in list(range(4, 13)) + [14]:
            a[k] = remap[a[k]]
    data["r"].sort(key=lambda a: (a[3] >= 3, a[0], a[1]))
    s = s[:i] + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + s[end:]
    for city, d in valid.items():
        k = f'"{city}|gym"'
        s, n = re.subn(re.escape(k) + r':\s*"\d{4}-\d\d-\d\d"', f'{k}: "{d}"', s, count=1)
        if not n:
            s = s.replace("const VALID_TO = {", f"const VALID_TO = {{ {k}: \"{d}\",", 1)
    SPORTS.write_text(s, encoding="utf-8")


if __name__ == "__main__":
    main()
