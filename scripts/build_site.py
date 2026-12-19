"""Build the small GitHub Pages site: the landing page in docs/, plus a calendar feed of
close passes made fresh from JPL each time.

    python scripts/build_site.py [output_dir]      # default: _site

The calendar (passes.ics) lists every pass in the next 60 days closer than the Moon, and any
pass by an asteroid 100 m or larger within 10 times the Moon's distance. Calendar apps that
subscribe to it re-read it about every 12 hours.
"""
import datetime as dt
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import jpl   # noqa: E402

APP_URL = "https://neo-flyby-tracker.streamlit.app"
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


def calendar(df, now):
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NEO Flyby Tracker//passes//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Close asteroid passes",
             "X-WR-CALDESC:Asteroid passes closer than the Moon\\, and big asteroids within 10 times "
             "the Moon's distance. From JPL's close approach database via the NEO Flyby Tracker.",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
    for _, r in df.iterrows():
        start = r["approach_utc"].to_pydatetime()
        size = f"About {r['size_best_m']:,.0f} m wide. " if r["size_best_m"] == r["size_best_m"] else ""
        dist = (f"{r['miss_ld']:.2f} times the Moon's distance" if r["miss_ld"] >= 1 else
                f"closer than the Moon ({r['miss_ld']:.2f} times its distance)")
        url = f"{APP_URL}/?v=object&obj={quote(r['des'])}&pass={r['approach_time']:%Y-%m-%d}"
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
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(ln) for ln in lines) + "\r\n"


def close_passes(today):
    df = jpl.build(jpl.fetch_close_approaches(today, today + dt.timedelta(days=DAYS_AHEAD)))
    keep = (df["miss_ld"] < 1) | ((df["size_best_m"] >= 100) & (df["miss_ld"] < 10))
    return df[keep].sort_values("approach_utc")


def main(out="_site"):
    out = ROOT / out
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "docs", out, ignore=shutil.ignore_patterns("*.md"))
    now = dt.datetime.now(dt.timezone.utc)
    df = close_passes(now.date())
    (out / "passes.ics").write_text(calendar(df, now), encoding="utf-8", newline="")
    print(f"Wrote {out}/passes.ics with {len(df)} passes.")


if __name__ == "__main__":
    main(*sys.argv[1:])
