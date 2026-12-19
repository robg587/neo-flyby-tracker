# Near Earth Asteroid Tracker

A Streamlit dashboard of every known asteroid passing within 0.2 AU of Earth (about 78 lunar distances) in a date range you pick. The pass list comes from JPL's close approach database, with JPL's impact risk list (Sentry), hazardous asteroid list and measured sizes joined on. NASA's NeoWs feed is used as a cross-check, and the dashboard shows where the two disagree.

![dashboard screenshot](screenshot.png)

## Run it

```bash
python -m venv venv
source venv/bin/activate        # windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then paste your key from api.nasa.gov
streamlit run app.py
```

Needs Python 3.11 or newer. The NASA key is only used for the NeoWs cross-check. Without it the dashboard still works on JPL data and says the cross-check was skipped.

Run the tests with `pip install -r requirements-dev.txt` and then `pytest`. They use recorded data shapes, not the network.

## Deploy on Streamlit Community Cloud

Create the app from this repo with `app.py` as the main file and Python 3.11 or newer. In Advanced settings, add the key under Secrets in TOML format, with quotes:

```toml
NASA_API_KEY = "your-key-here"
```

Streamlit passes top level secrets to the app as environment variables, so the code reads it the same way as the `.env` file. `.streamlit/secrets.toml` is in `.gitignore` so a local copy can't be committed.

## Why JPL is the main source, not NeoWs

This project started on NASA's NeoWs feed. Checking it against JPL's close approach database (`cad.api`) for all of 2026 changed the design.

- **NeoWs misses most of the closest passes.** JPL lists 3,854 passes inside 0.2 AU in 2026. 173 of them came closer than the Moon. NeoWs has 1 of those 173. Most close passes are small asteroids found days before or after they pass, like 2026 WG2, first seen on November 19, 2026, the day it passed about 5,400 km above the surface. NeoWs adds new discoveries later than JPL.
- **NeoWs sometimes uses older orbits.** Where both list a pass, 32 NeoWs times in 2026 were more than 30 minutes off JPL's current orbit, the worst by about 3 days (2015 LM24).
- **NeoWs keeps outdated names.** When JPL finds that two designations are the same asteroid, it merges them. NeoWs can keep the old name, like 2026 GF, which JPL now files as 2001 MS3. It also listed 47 passes twice in 2026, once under an asteroid's old name and once under its newer number.

JPL is complete inside 0.2 AU: every NeoWs pass inside 0.2 AU in 2026 was found in JPL's list. Beyond 0.2 AU, JPL only stores some approaches, so the app stops there.

## What it shows

- Every pass with its time, distance, speed and JPL's 3-sigma uncertainty in time and distance. Newly found asteroids can be uncertain by more than a day (323 of the 3,854 passes in 2026).
- Size as a range estimated from brightness (albedo 0.05 to 0.25, the same formula NeoWs uses), or JPL's measured size where one exists, drawn as a diamond.
- JPL's current "potentially hazardous" list, explained as a size and orbit rule, not a risk estimate.
- JPL's Sentry impact risk list, with impact odds, Torino and Palermo ratings, and the date an object was removed from the list.
- The cross-check with NeoWs: coverage, time disagreements, duplicates, renamed objects.

## Decisions worth knowing about

**Joins.** JPL's APIs share names, so JPL to JPL joins are exact: Sentry and the removed list on JPL's primary designation, the hazardous and albedo lists on the full name. NeoWs to JPL matching is harder because NeoWs IDs, names and orbits can be out of date. A NeoWs pass matches when it is the same object (by number or designation) under 7 days apart, since one asteroid can't pass Earth twice in a week. If the names differ, a pass within 3 hours and 1.5% distance matches, but only if exactly one JPL pass fits. A looser rule would be wrong: 2026 DU14 (really 2011 EC41) and 2026 CP passed within a day of each other at distances 1% apart. For anything still unmatched, the app asks JPL for the current name, up to 10 lookups.

**Failures.** If JPL's close approach list can't load, the dashboard shows an error and stops. It does not fall back to NeoWs, because NeoWs alone would quietly hide most of the closest passes. If any other source fails, that part is marked unknown and the rest still works. Failed calls are never cached, so the next page load tries again. Error messages are scrubbed so the API key never shows on screen or in logs.

**Checks.** Every JPL and NeoWs response is checked against the count the source reports. A JPL error message is never read as an empty list.

**Caching.** JPL's reference lists are cached once per UTC day. Close approach ranges that reach today or later are always fetched fresh, because JPL keeps refining orbits and finding asteroids. Past NeoWs weeks are re-fetched after a day. Cache files are written whole or not at all, so two visitors can't leave a half written file.

**Times and distances.** Times are TDB, JPL's time scale, about a minute ahead of UTC. Distances are from Earth's center. One lunar distance is taken as 384,400 km.

## A finding

Brightness estimates miss more often than you'd think. Of the 37 asteroids with a measured size that passed within 0.2 AU in 2026, 20 fell outside the estimated range. Asteroid 1998 WT24 is estimated at 662 to 1,479 m but measures 432 m, because its surface is unusually reflective (albedo 0.65).

## Data

- JPL close approach data, `https://ssd-api.jpl.nasa.gov/cad.api`
- JPL Sentry, `https://ssd-api.jpl.nasa.gov/sentry.api`, including its list of removed objects
- JPL Small-Body Database, `https://ssd-api.jpl.nasa.gov/sbdb_query.api` (hazardous list, albedos) and `sbdb.api` (current names)
- NASA NeoWs feed, `https://api.nasa.gov/neo/rest/v1/feed`

## Files

- `jpl.py` fetches the JPL data and builds one row per pass
- `neo.py` fetches the NeoWs feed and holds the name helpers
- `crosscheck.py` matches NeoWs to JPL and reports the differences
- `app.py` is the dashboard
- `tests/` covers parsing, joins, the cross-check's real edge cases, caching, failures and the dashboard itself, run headless

## What I'd do differently

Fill this in after you've used it.
