# Sign-up counts ("How busy" labels)

Collected once a week during the Monday refresh (cloud browser, read only: never sign in,
register, add to cart or join a waitlist). Each reading is one row in `data/busy_log.csv`;
`python3 tools/build_busy.py` turns them into the labels on icetimes.ca.

## Where the numbers are

Only sessions with a real capacity count. Skip goalie sessions, and skip walk-in skates that
show a placeholder like "500 spots left" (Delta).

| Source (`source` column) | Page | What it shows |
|---|---|---|
| surrey | Drop In Hockey list: calendarId `7333623a-774c-4e63-aaac-b85a2cfbd17d` · Drop In Skating list: `5b599b6d-d54f-43c1-b86a-e962d9bf107b` (cityofsurrey.perfectmind.com/23615, widgetId `b4059e75-9755-401f-a7b5-d7c75361420d`) | "N spots left", FULL / Waitlist = 0 |
| richmond | Richmond Ice Centre: calendarId `8bd697eb-ee1e-4067-b6bb-be1901a7753d` · Minoru Arenas: `5bc32e4a-6607-47f5-8513-53b2dbc4f83e` (richmondcity.perfectmind.com/23650, widgetId `15f6af07-39c5-473e-b053-96653f77a406`) | "N spots left", Full = 0 |
| delta | Arena Drop-In calendar `c9b7ca71-56dc-43e3-aec7-d976239a5660` (hockey sessions only; skates show 500) | "N spots left" |
| portmoody | Drop-in Ice Sports calendar `da287199-756a-422e-8fbc-b2e5063b77f8` | "N spots left" |
| canlan | DaySmart `event-registration?date=YYYY-MM-DD&facility_ids=1|2|8` (no JSON API) | "x/N Registered" |

## How to record

- One row per session that matches a SNAPSHOT row (same rink, day, start): use SNAPSHOT's rink and type.
- `spots_left` for city lists; `registered` + `capacity` for Canlan.
- `mins_before` = minutes from the reading to the session start. Readings of sessions later in the
  week are useful: a session already FULL days ahead counts toward "Often fills up".
- Write with Python's `csv` module.

## Labels (tools/build_busy.py)

- Readings 0–240 min before the start, on 3+ dates → quiet (<40% full) / moderate / busy (80%+).
- Seen full before the start on 2+ dates → "Often fills up · book early".

## Richmond Olympic Oval (added Nov 26, 2026)
- Drop-in ice list: https://richmondoval.ca/drop_ins/drop-in-ice/ (Mindbody widget inside the page; shows 7 days, booking opens 8 pm 7 days ahead).
- Read-only: click each day in the widget and note Drop In Stick and Puck / Drop In Public Skating times. Never press Register or sign in.
- The Oval's times change week to week: each refresh, replace the three-or-so "Richmond Olympic Oval" rows in SNAPSHOT with the coming week's sessions.

## Canlan Scotia Barn (Burnaby) note (Nov 27, 2026)
- Scotia Barn stick & puck is NOT under program_types=73; check https://apps.daysmartrecreation.com/dash/x/canlan/event-registration?date=YYYY-MM-DD&facility_ids=1 (no program filter). Read-only, never Add to cart.
- Times shift week to week (e.g. Fri Nov 27 was 12:30-1:35 vs usual 12:00-1:05). Re-check each refresh.

## Automatic collector (from Nov 28, 2026)
- .github/workflows/collect.yml runs tools/collect.py at ~4:43 am, ~11:43 am and ~6:43 pm Vancouver time.
- It reads the next 7 days from: Surrey (Drop In Hockey list), Richmond Ice Centre, Minoru, Delta, Port Moody (PerfectMind),
  the Richmond Olympic Oval (Mindbody) and Canlan Scotia Barn / Langley / North Shore (DaySmart page, never the API),
  writes dated sessions into the LIVE block in index.html, and moves the page's "Last updated" date forward.
  Where it has checked a rink/type/date, the site shows those sessions instead of the weekly SNAPSHOT pattern.
- Manual refreshes still matter: SNAPSHOT is the fallback for dates beyond what the collector saw, and for everything else.
- Test without publishing: Actions → "Collect live ice times" → Run workflow → tick "Test only" (prints page text to the log).

## Keeping /sports/ in step (Nov 29, 2026)
- After any manual change to SNAPSHOT or VALID_TO in index.html, run `python3 tools/sync_sports_ice.py` (the twice-daily workflow also runs it), so the drop-in sports finder shows the same ice times.

## Faster Monday refresh (Nov 30, 2026)
- `tools/oneoff_weekly.py` reads, in one read-only GitHub run, the next 7 days from Surrey (hockey + skating), Richmond Ice Centre,
  Minoru, Delta (all types), Port Moody (all types), New Westminster (skating + hockey) and Canlan, with the spots-left /
  registered text. Start it by putting `tools/oneoff_weekly.py` on the first line of `tools/oneoff_request.txt` and pushing;
  results arrive in `debug-oneoff/weekly.json` (delete that folder afterwards: it is published with the site).
- Vancouver, Canlan and Delta/Port Moody hockey are already read twice a day by the collector (the LIVE block).
- One-day sessions (Pro-D Days etc.): give the SNAPSHOT row a `"date": "YYYY-MM-DD"` so it shows on that day only.
- Watch for "full hockey equipment required" text: it is not a FULL session.
- Burnaby's Fri 7:45 pm Family Hockey & Ringette is not in Burnaby's online registration; only the PDF says where it is.

## Fully automatic (Dec 21, 2026)
- The collector now saves sign-up counts itself every run (`log_readings` in tools/collect.py → data/busy_log.csv:
  readings within 4 h of the start, sessions already full, and the first reading of each session) and the workflow
  runs tools/build_busy.py. The Monday one-off counts run is no longer needed.
- New West: the PerfectMind "Drop-in Skating" list is a live source (skate types + figure skating at Moody Park and
  Queen's Park). Its stick & puck / hockey stay on the weekly SNAPSHOT pattern.
- North Vancouver: NVRC's PerfectMind "Skate Schedules" list (calendarId 9290cb7e-…) and its "Ice Arena" course page
  (calendarId a1213731-…: stick & puck, drop-in hockey, figure skating) are live sources for Harry Jerome and Karen
  Magnussen. NVRC's Rink 2 sessions at Canlan North Shore stay on the weekly pattern.
- Dated holiday rows for rinks a live source covers should carry `"pre": true` so live data replaces them.
- Vancouver fix: the week label can span the new year ("Dec 27, 2026 - Jan 2, 2027").
- Monday check: look at the latest "Collect live ice times" run log for FAILED sources; only fix what broke.
