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

Only NeoWs needs a key. The JPL APIs are open. Needs Python 3.11 or newer.

## Deploy on Streamlit Community Cloud

Create the app from this repo with `app.py` as the main file and Python 3.11 or newer. In Advanced settings, add the key under Secrets in TOML format, with quotes:

```toml
NASA_API_KEY = "your-key-here"
```

Streamlit passes top level secrets to the app as environment variables, so the code reads it the same way as the `.env` file. If you test secrets locally in `.streamlit/secrets.toml`, that file is in `.gitignore` so it can't be committed.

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

Each asteroid is matched on its number and also on its older provisional designation, so an asteroid JPL has recently numbered still matches when NeoWs uses its old name (NeoWs lists `2008 NP3`, JPL calls it `613995 (2008 NP3)`). A key that points to two different JPL objects is never used.

**Duplicate passes.** NeoWs sometimes lists one pass twice, once under an asteroid's old provisional record and once under its newer numbered record, with different IDs. In 2026 that happened 47 times out of 1,799 listings. The app treats the same object passing less than a day apart as one pass, keeps the numbered record, and says on screen how many it merged. In the 4 pairs checked against JPL, the numbered record matched JPL's current orbit as well or better.

**Sentry cross-check.** Every asteroid NeoWs flags as a Sentry object should be on JPL's live Sentry list or on its list of removed objects. If it's on neither, the dashboard shows a warning naming it instead of quietly showing no impact odds. Removed objects show their removal date in the table.

**Which Sentry source wins.** NeoWs has its own `is_sentry_object` flag, but it can lag behind JPL's live list. The dashboard trusts JPL's list and only falls back to the NeoWs flag if JPL can't be reached.

**Failures.** If JPL is down, the dashboard still works on NeoWs data and says what's missing. Failed calls are never cached, so the next page load tries again. Error messages are scrubbed so the API key never shows on screen.

**Checks.** Every NeoWs call compares the parsed row count to NASA's `element_count` and stops if they differ.

**Times.** Approach times come from NeoWs in TDB, the time scale JPL uses, which runs about a minute ahead of UTC. The dashboard labels them TDB.

## How the data was checked

The NeoWs numbers were compared against JPL's separate close approach database (`cad.api`) for December 19 to 25, 2026. For the 34 asteroids JPL lists (it skips passes farther than about 0.2 AU), distances agreed within 0.22% and speeds within 0.07%. Times matched to the minute for all but one. For 2016 AG9, NeoWs gives 05:27 and JPL's latest orbit gives 04:22, which suggests NeoWs can lag behind JPL's newest orbit solutions. Every Sentry match and every measured size for November and December was also checked one by one against JPL's per object records, with no mismatches. The size estimates match the standard formula with albedo 0.05 and 0.25 exactly.

Across all of 2026, NeoWs flags 89 asteroids as Sentry objects. 87 are on JPL's live list. 2010 VQ was removed from Sentry on November 30, 2026, and NeoWs hadn't caught up. 2024 BY15 isn't known to JPL by name or ID, so the dashboard warns about it, which is the cross-check doing its job.

## A finding

Brightness estimates miss more often than you'd think. Across all of 2026, 60 passing asteroids had a measured size, and 32 of them fell outside NASA's estimated range. In November and December alone it was 8 of 17. Asteroid 1998 WT24 is estimated at 662 to 1,479 m but measures 432 m, because its surface is unusually reflective (albedo 0.65).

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
