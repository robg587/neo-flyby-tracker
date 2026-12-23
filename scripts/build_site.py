"""Build the small GitHub Pages site: the landing page in docs/, plus a calendar feed of
close passes made fresh from JPL each time.

    python scripts/build_site.py [output_dir]      # default: _site

The calendar (passes.ics) and the RSS feed (passes.xml) list every pass in the next 60 days closer than the Moon, and any
pass by an asteroid 100 m or larger within 10 times the Moon's distance. Calendar apps that
subscribe to it re-read it about every 12 hours. Both also get an entry for each asteroid that
gets bright enough to see in a backyard telescope or better, spanning the days it is that bright. Feed readers pick up a new item when a new pass
enters the list, for example a small asteroid found a few days before it goes by.
"""
import datetime as dt
import shutil
from email.utils import format_datetime
from xml.sax.saxutils import escape
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import bright   # noqa: E402
import jpl   # noqa: E402

APP_URL = "https://neo-flyby-tracker.streamlit.app"
SITE_URL = "https://robg587.github.io/neo-flyby-tracker"
DAYS_AHEAD = 60


def _fold(line):
    """RFC 5545: lines over 75 octets continue on the next line after a space."""
    out, raw = [], line.encode()
    while len(raw) > 75:
        cut = 75
        while (raw[cut] & 0xC0) == 0x80:      # don't split a UTF-8 character
            cut -= 1
        out.append(raw[:cut].decode())
        raw = b" " + raw[cut:]
    out.append(raw.decode())
    return "\r\n".join(out)


def _esc(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _bright_words(b):
    title = f"{b['name']} is bright enough to see with {b['needs']}"
    url = f"{APP_URL}/?v=object&obj={quote(b['des'])}&pass={b['approach_time']:%Y-%m-%d}&jump=see"
    desc = (f"Brightest about magnitude {b['best_mag']:.1f} on {b['best_time']:%b %d} (UTC). It stays brighter "
            f"than magnitude {bright.LIMIT_MAG} from {b['first']:%b %d} to {b['last']:%b %d}, while far enough "
            f"from the Sun in the sky. {b.get('where', '')} Open its page with your location for where "
            f"to look: {url}").replace("  ", " ")
    return title, desc, url


def calendar(df, now, bright_list=()):
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NEO Flyby Tracker//passes//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Close asteroid passes",
             "X-WR-CALDESC:Asteroid passes closer than the Moon\\, big asteroids within 10 times "
             "the Moon's distance\\, and asteroids bright enough to see. From JPL's close approach database via the NEO Flyby Tracker.",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
    for _, r in df.iterrows():
        start = r["approach_utc"].to_pydatetime()
        size, dist, url = _words(r)
        desc = (f"{size}Closest approach {r['miss_km']:,.0f} km from Earth's center, {dist}. "
                f"Timing uncertainty {r['time_sigma'] or 'under a minute'}. Times and distances are "
                f"JPL's prediction as of {now:%Y-%m-%d}. Path and details: {url}")
        lines += ["BEGIN:VEVENT",
                  f"UID:{r['des'].replace(' ', '')}-{r['approach_time']:%Y%m%d}@neo-flyby-tracker",
                  f"DTSTAMP:{stamp}",
                  f"DTSTART:{start:%Y%m%dT%H%M00Z}",
                  f"DTEND:{(start + dt.timedelta(minutes=15)):%Y%m%dT%H%M00Z}",
                  f"SUMMARY:{_esc(r['name'] + ' passes Earth, ' + dist)}",
                  f"DESCRIPTION:{_esc(desc)}", f"URL:{url}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    for b in bright_list:
        title, desc, url = _bright_words(b)
        lines += ["BEGIN:VEVENT",
                  f"UID:bright-{b['des'].replace(' ', '')}-{b['approach_time']:%Y%m%d}@neo-flyby-tracker",
                  f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{b['first']:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{(b['last'] + dt.timedelta(days=1)):%Y%m%d}",
                  f"SUMMARY:{_esc(title)}", f"DESCRIPTION:{_esc(desc)}", f"URL:{url}",
                  "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(ln) for ln in lines) + "\r\n"


def _words(r):
    size = f"About {r['size_best_m']:,.0f} m wide. " if r["size_best_m"] == r["size_best_m"] else ""
    dist = (f"{r['miss_ld']:.2f} times the Moon's distance" if r["miss_ld"] >= 1 else
            f"closer than the Moon ({r['miss_ld']:.2f} times its distance)")
    url = f"{APP_URL}/?v=object&obj={quote(r['des'])}&pass={r['approach_time']:%Y-%m-%d}"
    return size, dist, url


def rss(df, now, bright_list=()):
    """An RSS 2.0 feed of the same passes. Each pass keeps one id, so a reader shows it once.
    Its date is when it entered the feed's window (60 days before the pass), or when the
    asteroid was first seen if that was later, so newly found passes show up as new."""
    items = []
    for _, r in df.iterrows():
        size, dist, url = _words(r)
        start = r["approach_utc"].to_pydatetime()
        entered = start - dt.timedelta(days=DAYS_AHEAD)
        seen = r.get("first_obs")
        if seen is not None and seen == seen:
            entered = max(entered, pd.Timestamp(seen).tz_localize("UTC").to_pydatetime())
        entered = min(entered, now)
        title = f"{r['name']} passes Earth {start:%b} {start.day}, {dist}"
        desc = (f"{size}Closest approach on {start:%Y-%m-%d at %H:%M} UTC, {r['miss_km']:,.0f} km from "
                f"Earth's center. Timing uncertainty {r['time_sigma'] or 'under a minute'}. JPL's "
                f"prediction as of {now:%Y-%m-%d}. Nothing here is a threat to Earth.")
        items.append(
            "<item>"
            f"<title>{escape(title)}</title><link>{escape(url)}</link>"
            f"<guid isPermaLink=\"false\">{escape(r['des'].replace(' ', ''))}-{r['approach_time']:%Y%m%d}</guid>"
            f"<pubDate>{format_datetime(entered)}</pubDate><description>{escape(desc)}</description>"
            "</item>")
    for b in bright_list:
        title, desc, url = _bright_words(b)
        first = pd.Timestamp(b["first"]).tz_localize("UTC") if pd.Timestamp(b["first"]).tzinfo is None \
            else pd.Timestamp(b["first"])
        entered = min(first.to_pydatetime() - dt.timedelta(days=DAYS_AHEAD), now)
        items.append(
            "<item>"
            f"<title>{escape(title)}</title><link>{escape(url)}</link>"
            f"<guid isPermaLink=\"false\">bright-{escape(b['des'].replace(' ', ''))}-{b['approach_time']:%Y%m%d}</guid>"
            f"<pubDate>{format_datetime(entered)}</pubDate><description>{escape(desc)}</description>"
            "</item>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            "<title>Close asteroid passes</title>"
            f"<link>{APP_URL}</link>"
            "<description>Asteroid passes closer than the Moon, big asteroids within 10 times the "
            "Moon's distance, and asteroids bright enough to see, from JPL. Updated daily.</description>"
            f"<lastBuildDate>{format_datetime(now)}</lastBuildDate><ttl>720</ttl>"
            + "".join(items) + "</channel></rss>\n")


def close_passes(today):
    try:
        orbit_info = jpl.fetch_orbit_info()       # for when each asteroid was first seen
    except Exception as e:
        print(f"No first sighting dates: {e}")
        orbit_info = None
    df = jpl.build(jpl.fetch_close_approaches(today, today + dt.timedelta(days=DAYS_AHEAD)), orbit_info=orbit_info)
    keep = (df["miss_ld"] < 1) | ((df["size_best_m"] >= 100) & (df["miss_ld"] < 10))
    return df[keep].sort_values("approach_utc")


def main(out="_site"):
    out = ROOT / out
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "docs", out, ignore=shutil.ignore_patterns("*.md"))
    now = dt.datetime.now(dt.timezone.utc)
    df = close_passes(now.date())
    try:
        bright_list = bright.bright_passes(now.date(), DAYS_AHEAD)
    except Exception as e:      # the close passes still go out without it
        print(f"No bright asteroid check today: {e}")
        bright_list = []
    (out / "passes.ics").write_text(calendar(df, now, bright_list), encoding="utf-8", newline="")
    (out / "passes.xml").write_text(rss(df, now, bright_list), encoding="utf-8")
    print(f"Wrote {out}/passes.ics and passes.xml with {len(df)} passes and {len(bright_list)} bright ones.")


if __name__ == "__main__":
    main(*sys.argv[1:])
