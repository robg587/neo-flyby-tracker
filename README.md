# Near Earth Asteroid Tracker

A Streamlit dashboard showing every asteroid that passes Earth in a date range you pick. It combines NASA's NeoWs feed with two JPL sources, the Sentry impact monitoring list and measured sizes from the Small-Body Database.

![dashboard screenshot](screenshot.png)

## Run it

```bash
python -m venv venv
source venv/bin/activate        # windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then paste your key from api.nasa.gov
streamlit run app.py
```

Only NeoWs needs a key. The JPL APIs are open.

Run the tests with `pip install -r requirements-dev.txt` and then `pytest`.

## What it does

- Loops week by week, because the NeoWs feed only takes 7 days per call. Ranges up to two months work.
- Shows miss distance in lunar distances, using NASA's own value.
- Separates estimated sizes from measured ones. NeoWs estimates every size from brightness, assuming an albedo between 0.05 and 0.25, so every estimate has the same relative width. Where JPL has a real measurement, the dashboard uses it and shows it as a diamond.
- Shows which asteroids are on JPL's Sentry impact risk list, with impact odds and the Torino and Palermo ratings.
- Shows the exact time of each closest approach on a timeline.
- Explains that NASA's "potentially hazardous" flag is a size and orbit rule, not a risk estimate.

## Decisions worth knowing about

**Joining NASA and JPL data.** NeoWs and JPL use different ID formats for the same object (NeoWs `2033342` is JPL `20033342`), so the join uses the designation instead. Provisional designations start with a year, like `2015 MN116`, so the code checks for those before treating a leading number as an asteroid number. An early version got this wrong and joined everything from the same year together. There's a test for it now.

**Which Sentry source wins.** NeoWs has its own `is_sentry_object` flag, but it can lag behind JPL's live list. The dashboard trusts JPL's list and only falls back to the NeoWs flag if JPL can't be reached.

**Failures.** If JPL is down, the dashboard still works on NeoWs data and says what's missing. Failed calls are never cached, so the next page load tries again. Error messages are scrubbed so the API key never shows on screen.

**Checks.** Every NeoWs call compares the parsed row count to NASA's `element_count` and stops if they differ.

## A finding

Brightness estimates miss more often than you'd think. In November and December 2026, 16 passing asteroids had a measured size, and 7 of them fell outside NASA's estimated range. Asteroid 1998 WT24 is estimated at 662 to 1,479 m but measures 432 m, because its surface is unusually reflective (albedo 0.65).

## Data

- NASA NeoWs feed, `https://api.nasa.gov/neo/rest/v1/feed`. Docs at api.nasa.gov under "Asteroids NeoWs".
- JPL Sentry, `https://ssd-api.jpl.nasa.gov/sentry.api`. Cached for 6 hours.
- JPL Small-Body Database query API, `https://ssd-api.jpl.nasa.gov/sbdb_query.api`, near Earth objects with a known diameter. Cached for 24 hours.

Data is pulled live when you load the page. Past NeoWs weeks are cached to `data/`.

## Files

- `neo.py` fetches and cleans the NeoWs feed
- `jpl.py` fetches the JPL data and joins it on
- `app.py` is the dashboard
- `tests/` covers parsing, joining, caching, failure handling and the dashboard itself, run headless

## What I'd do differently

Fill this in after you've used it.
