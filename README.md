# NEO Flyby Tracker

A Streamlit app of every known asteroid and comet passing within 0.2 AU of Earth (about 78 lunar distances) in a date range you pick. The pass list comes from JPL's close approach database, with JPL's impact risk list (Sentry), hazardous asteroid list and measured sizes joined on. NASA's NeoWs feed is used as a cross-check, and the dashboard shows where the two disagree.

**Live app: [neo-flyby-tracker.streamlit.app](https://neo-flyby-tracker.streamlit.app)**

Built by [robg587](https://github.com/robg587). There's a short [case study](docs/case-study.md) on how it was made.

![The app: the next pass played out on the home page, the Found late view, then Apophis in 2029 going past Earth](docs/demo.gif)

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
ANTHROPIC_API_KEY = "your-anthropic-key"
```

Optionally add `FEEDBACK_URL = "https://..."` for the "Send feedback" link, such as a free Google Form. Without it the link opens the repo's GitHub issues page. The Anthropic key turns on the AI features. Without it they are hidden and everything else works the same. Running locally, put `ANTHROPIC_API_KEY` in `.env`.

Streamlit passes top level secrets to the app as environment variables, so the code reads it the same way as the `.env` file. `.streamlit/secrets.toml` is in `.gitignore` so a local copy can't be committed.

Streamlit Cloud deploys every push to `main`. After a push it kept old copies of the `ui/` modules in memory, so `fresh_code.py` drops the project's modules whenever a file on disk changes. When the tests pass on `main`, a GitHub job moves the `live` branch to that commit, and another waits until the live footer shows that commit, then checks that the home page, the safety page and an asteroid page load. To keep untested code off the live site completely, redeploy the app from the `live` branch.

## Why JPL is the main source, not NeoWs

This project started on NASA's NeoWs feed. Checking it against JPL's close approach database (`cad.api`) for all of 2026 changed the design.

- **NeoWs misses most of the closest passes.** JPL lists 3,854 passes inside 0.2 AU in 2026. 173 of them came closer than the Moon. NeoWs has 1 of those 173. Most close passes are small asteroids found days before or after they pass, like 2026 WG2, first seen on November 19, 2026, the day it passed about 5,400 km above the surface. NeoWs adds new discoveries later than JPL.
- **NeoWs sometimes uses older orbits.** Where both list a pass, 32 NeoWs times in 2026 were more than 30 minutes off JPL's current orbit, the worst by about 3 days (2015 LM24).
- **NeoWs keeps outdated names.** When JPL finds that two designations are the same asteroid, it merges them. NeoWs can keep the old name, like 2026 GF, which JPL now files as 2001 MS3. It also listed 47 passes twice in 2026, once under an asteroid's old name and once under its newer number.

JPL is complete inside 0.2 AU: every NeoWs pass inside 0.2 AU in 2026 was found in JPL's list. Beyond 0.2 AU, JPL only stores some approaches, so the app stops there.

## What it shows

A search box at the top of every page finds any asteroid or comet in JPL's database by name, number or designation, and suggests close spellings when it finds nothing ("apofis" offers Apophis). Next to it, a switch shows distances and sizes in km and meters or in miles and feet, remembered on your device. The views sit below. The page address keeps the view, dates, time zone and filters, so any view can be shared as a link. Dates can span up to a year. Times show in your local time by default.

- **This week.** The home page. It names the next pass, says plainly whether anything is a risk, and plays out the closest pass still to come. Next to that, the next passes with countdowns. Click a name to open it.
- **All passes.** Passes near Earth, or switch to passes near the Moon, measured from the Moon's center. A table with the main columns first and a switch for all of them, or charts of miss distance vs size and a timeline. CSV download. Each row in the download carries its source, the retrieval time and JPL's orbit ID, so the numbers can be traced and cited.
- **Famous flybys.** Apophis in 2029, 2024 YR4, the record close 2020 VT4 and others, each a click from its flyby.
- **Ask.** Ask a question in your own words, like "what's the closest asteroid this month?", and get an answer from JPL's live data. Or paste a news headline in the same box and see how its claims compare with JPL's numbers.
- **Are we safe?** How asteroids are found, how JPL checks the risk, the two objects worth knowing about, what DART showed, and the small rocks we still can't see. It ends with how many of the past year's passes closer than the Moon were first seen only after they went by. The counts and the risk list are live from JPL.
- **Get alerts.** A button on the home page and on each asteroid page subscribes your calendar (Apple, Outlook or Google) or a feed reader to close passes, so you hear about them without checking back. When an asteroid gets bright enough to see in a backyard telescope or better, the feeds get the days to look. That replaced a Sky watching page that most months had nothing to show.
- **About.** Where the data comes from, every term explained, privacy, and the daily check against NASA's NeoWs feed. That check compares JPL's list with NeoWs for coverage, time disagreements, duplicates and renamed objects. It runs once a day on a fixed eight week window and is shared by every visitor, so the app makes one NeoWs call a day however many people use it.

The filters (potentially hazardous only, on the impact risk list, distance and size) sit in a Filter button above the lists they apply to. When one is on, a line says so with a button to clear it. Clicking any row in a table opens that object's page, with a Back link to where you were.

**An asteroid's page** opens with one plain sentence: when it next passes, how close, how big, and whether it's a risk. Below it the asteroid is drawn to scale next to something familiar, like a bus or the Eiffel Tower. Then its pass, with an "Add to calendar" button (Google Calendar or a .ics file for Apple Calendar and Outlook). A flyby chart draws the path past Earth to scale, from JPL Horizons position data, seen from straight above the plane the object moved in so distances stay true. JPL's 3-sigma range for the closest distance is drawn as a shaded bar. Passes inside the Moon's distance get a close up with Earth and the geostationary satellite ring drawn to scale. Below the map the pass plays out as an animation with a clock, a play button and a slider. The Moon moves too, from JPL Horizons, so you can see where it is while the object goes by. When it's off the chart, an arrow at the edge points to it. The home page animation shows the Moon the same way. "Can I see it?" uses JPL Horizons for the predicted brightness, what equipment it takes, where it is in the sky and how fast it moves, with a downloadable table of sky positions. "Use my location" asks your browser for your position once, rounds it to about 1 km before it leaves the page, and turns the sky position into plain directions like "look southeast, about a third of the way up". It can be remembered on your own device, never on the server or in the link. Further down are every close approach from 1900 to 2200, Sentry impact risk with each possible impact date, its orbit in 3D next to Earth's, and the numbers for experts: orbit quality, observation span and orbital elements. Each pass can be saved as a 1200 by 630 share image.

**AI features.** When the app has an Anthropic key, an asteroid's page can be read at three levels (for kids, for everyone, for experts), the flyby chart can be described in more detail for screen reader users, and the Ask page answers questions and checks headlines. A pasted headline goes to a tool the model fills in with the claims it finds. In every case JPL supplies the numbers and Claude only writes the words. Code pulls every number out of the text and checks it against the data. If one doesn't match, the text isn't shown and the page shows the plain facts instead. Hype check verdicts are worked out by code, not by the model. Spending is capped by a daily limit, a per-visit limit and saved answers. The flyby chart also has a plain description worked out from the path itself, with or without AI. [docs/ai-learning.md](docs/ai-learning.md) walks through the AI skills each feature uses.

Charts use colors that stay distinct for color-blind readers, work in light and dark mode, and nothing plays until you press Play.

Across the views, each pass has

- its time in UTC, your local time or TDB, plus JPL's 3-sigma uncertainty in time and distance. Newly found asteroids can be uncertain by more than a day (323 of the 3,854 passes in 2026).
- JPL's orbit quality (condition code 0 to 9) and when the object was first seen relative to the pass.
- its size, as a range estimated from brightness (albedo 0.05 to 0.25, the same formula NeoWs uses), or JPL's measured size where one exists. Comets get no size estimate, because their brightness is mostly gas and dust.
- JPL's "potentially hazardous" flag, explained as a size and orbit rule, not a risk estimate, plus its Sentry status with impact odds, Torino and Palermo ratings.
- its speed relative to Earth, and its speed without Earth's pull (v-infinity).

## Decisions worth knowing about

**Joins.** JPL's APIs share names, so JPL to JPL joins are exact: Sentry and the removed list on JPL's primary designation, the hazardous and albedo lists on the full name. NeoWs to JPL matching is harder because NeoWs IDs, names and orbits can be out of date. A NeoWs pass matches when it is the same object (by number or designation) under 7 days apart, since one asteroid can't pass Earth twice in a week. If the names differ, a pass within 3 hours and 1.5% distance matches, but only if exactly one JPL pass fits. A looser rule would be wrong: 2026 DU14 (really 2011 EC41) and 2026 CP passed within a day of each other at distances 1% apart. For anything still unmatched, the app asks JPL for the current name, up to 10 lookups.

**Failures.** If JPL's close approach list can't load, the dashboard shows an error and stops. It does not fall back to NeoWs, because NeoWs alone would quietly hide most of the closest passes. If any other source fails, that part is marked unknown and the rest still works. Failed calls are never cached, so the next page load tries again. Error messages are scrubbed so the API key never shows on screen or in logs.

**Checks.** Every JPL and NeoWs response is checked against the count the source reports. A JPL error message is never read as an empty list.

**Caching.** JPL's reference lists are cached once per UTC day. Close approach ranges that reach today or later are always fetched fresh, because JPL keeps refining orbits and finding asteroids. Past NeoWs weeks are re-fetched after a day. Cache files are written whole or not at all, so two visitors can't leave a half written file.

**Times and distances.** JPL computes times in TDB. The app converts them to UTC by subtracting 32.184 seconds plus the leap seconds so far, which comes to 69.184 seconds since 2017. TDB and TT differ by under 2 ms, which is ignored. Distances are from the center of Earth or the Moon. One lunar distance is taken as 384,400 km.

**Visibility.** Brightness comes from Horizons, which predicts it from the object's absolute magnitude. Real asteroids often differ by half a magnitude or more. A moment counts as observable when the object is at least 40° from the Sun in the sky. With a location, it also has to be 15° above the horizon with the Sun down (night, or nautical or astronomical twilight). The equipment guide is a rough rule of thumb.

## A finding

Brightness estimates miss more often than you'd think. Of the 37 asteroids with a measured size that passed within 0.2 AU in 2026, 20 fell outside the estimated range. Asteroid 1998 WT24 is estimated at 662 to 1,479 m but measures 432 m, because its surface is unusually reflective (albedo 0.65).

Close passes are mostly found late. Of the 173 passes closer than the Moon in 2026, 67 were first seen after the asteroid had already passed. Another 100 were first seen less than a week before. Only 6 were seen more than a week ahead.

## Data

- JPL close approach data, `https://ssd-api.jpl.nasa.gov/cad.api`
- JPL Sentry, `https://ssd-api.jpl.nasa.gov/sentry.api`, including its list of removed objects
- JPL Small-Body Database, `https://ssd-api.jpl.nasa.gov/sbdb_query.api` (hazardous list, albedos, orbit quality, first sighting) and `sbdb.api` (object lookups, current names)
- JPL Horizons, `https://ssd.jpl.nasa.gov/api/horizons.api` (sky position and brightness)
- NASA NeoWs feed, `https://api.nasa.gov/neo/rest/v1/feed`

## Files

- `app.py` is the entry point. It reads the page address, draws the search box, units switch and menu, and picks the view
- `ui/` holds the views, one file each, plus `core.py` with the shared loaders and helpers
- `ai/` holds the AI features: `client.py` (model, limits, saved answers), `grounding.py` (the number check), `facts.py` (what the model is given), `ask.py` (the tool loop), `hype.py` (the headline check tool) and `writer.py` (reading levels, chart descriptions)
- `jpl.py` fetches the JPL data and builds one row per pass
- `neo.py` fetches the NeoWs feed and holds the name helpers
- `crosscheck.py` matches NeoWs to JPL and reports the differences
- `bright.py` finds asteroids that will get bright enough to see, for the alerts
- `visibility.py` asks JPL Horizons where an object will be in the sky and how bright
- `flyby.py` gets a pass's path from JPL Horizons and lays it flat in its own plane
- `orbit3d.py` draws orbits from their elements for the 3D view (a simple two-body model)
- `share_card.py` draws the share images
- `scripts/eval_ai.py` runs the AI features against the live model and scores them. It costs a little money each run
- `scripts/live_check.py` checks the live services against known facts
- `scripts/app_check.py` opens the live app in a browser and waits for the home page
- `ui/safe_view.py` is the "Are we safe?" page, and `ui/size_picture.py` draws sizes to scale
- `scripts/build_site.py` builds the landing page, calendar feed and RSS feed for GitHub Pages
- `scripts/load_test.py` opens many tabs at once and times each page load
- `docs/` holds the landing page, its preview image and video, and the case study
- `tests/` covers parsing, joins, the cross-check's real edge cases, caching, failures and the dashboard itself, run headless

## Checks

The unit tests run on every push, using saved answers so they never depend on the network. Three scheduled workflows watch the live app.

- **Live data check**, daily. It checks that the next week has passes, that JPL still puts Apophis's 2029 pass at about 38,012 km and magnitude 3.1, and that the Sentry, hazardous asteroid, Small-Body Database and Horizons answers still parse. It checks NeoWs too when the repo has a `NASA_API_KEY` secret. Run it locally with `python scripts/live_check.py`.
- **App check**, every six hours. It opens the live app in a real browser and fails if the home page doesn't load or shows an error. The visits also keep Streamlit Community Cloud from putting the app to sleep.
- **Site**, daily. It rebuilds the landing page, the calendar feed and the RSS feed.

GitHub turns off scheduled workflows in a repo with no commits for 60 days. If that happens, turn them back on from the Actions tab.

## Calendar and RSS feeds

The landing page and the app's "Get alerts" button offer a calendar to subscribe to (passes.ics) and an RSS feed (passes.xml). Both list passes in the next 60 days that come closer than the Moon, or that are at least 100 m wide and within 10 lunar distances, and are rebuilt daily from JPL's list. In the RSS feed each pass is dated when it entered the 60-day window, or when the asteroid was first seen if that was later, so a late find shows up as new.

## Load test

`python scripts/load_test.py http://localhost:8501 10 25 50` opens that many tabs at once and times each until the home page is ready. On a 4 core machine running both the server and the browsers, the medians were 5.1 s for 10 tabs, 14.4 s for 25 and 28.3 s for 50, with no failures. Building the home page's flyby animation once per pass, instead of on every visit, cut server time per visit from about 0.7 s to 0.15 s.

## Privacy

No accounts, and the app stores nothing about visitors. A location entered for "Can I see it?" is rounded to about 1 km, sent only to JPL Horizons, and held in server memory for up to 6 hours with the answer. It is never written to disk or put in the page address. If you turn on "Remember on this device", it is kept in your browser's local storage, and "Forget" clears it. Questions and headlines typed into the Ask page are sent to Anthropic so Claude can answer them. Answers are kept in server memory for the rest of the day, with no record of who asked. Hosting is on Streamlit Community Cloud, which keeps its own usage data under Streamlit's privacy policy.

## Disclaimer

This is an independent project, not an official NASA or JPL product, and is not endorsed by either. For authoritative data use JPL's CNEOS site, cneos.jpl.nasa.gov.

## License

The code is under the MIT license, in `LICENSE`. The data belongs to NASA/JPL and is used under their terms.

## What I'd do differently

See the end of the [case study](docs/case-study.md). It's a draft for now.
