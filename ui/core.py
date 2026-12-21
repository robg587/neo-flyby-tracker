"""Shared pieces: constants, cached data loaders, formatting and table helpers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import streamlit as st

import crosscheck
import jpl
import neo
import visibility

APP_NAME = "NEO Flyby Tracker"
APP_URL = "https://neo-flyby-tracker.streamlit.app"
AUTHOR = "robg587"
AUTHOR_URL = "https://github.com/robg587"
REPO_URL = "https://github.com/robg587/neo-flyby-tracker"
# Okabe and Ito's palette, which stays distinct for the common kinds of color blindness
HAZARD_COLORS = {"Potentially hazardous": "#D55E00", "Not hazardous": "#0072B2", "Comet": "#999999"}
MEASURED = "Measured (JPL database)"
ESTIMATED = "Estimated from brightness"
MAX_DAYS = 366
LD_KM = neo.LUNAR_DISTANCE_KM
# The NeoWs cross-check runs once a day on a fixed eight week window around today, shared by
# every visitor, so the NASA key is used about eight times a day whatever the traffic.
CHECK_BEFORE_DAYS, CHECK_AFTER_DAYS = 28, 27
VIEWS = {"next": "Coming up", "charts": "Charts", "table": "All passes", "moon": "Moon",
         "late": "Found late", "famous": "Famous passes", "sky": "Visible", "object": "Look up",
         "about": "About"}
DATED_VIEWS = ("next", "charts", "table", "moon")
TZ = {"local": "My local time", "utc": "UTC", "tdb": "TDB (JPL's time scale)"}
SOURCE = ("JPL Solar System Dynamics and CNEOS, close approach database "
          "(https://ssd-api.jpl.nasa.gov/cad.api)")
DISCLAIMER = ("This is an independent project, not an official NASA or JPL product, and is not "
              "endorsed by either. For authoritative data use JPL's CNEOS site (cneos.jpl.nasa.gov).")

# ---- data loaders. Each is cached on its own. Streamlit never caches a call that raised,
# so a brief outage is retried on the next page load instead of sticking around.
@st.cache_data(ttl=3600, show_spinner="Asking JPL for close approaches...", max_entries=100)
def load_passes(start, end, body="Earth"):
    return jpl.fetch_close_approaches(start, end, body=body), datetime.now(timezone.utc)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL for impact risk...")
def load_sentry():
    return jpl.fetch_sentry()


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL which objects left the risk list...")
def load_removed():
    return jpl.fetch_sentry_removed()


@st.cache_data(ttl=24 * 3600, show_spinner="Asking JPL for the hazardous asteroid list...")
def load_hazardous():
    return jpl.fetch_hazardous()


@st.cache_data(ttl=24 * 3600, show_spinner="Asking JPL for measured albedos...")
def load_albedo():
    return jpl.fetch_albedo()


@st.cache_data(ttl=24 * 3600, show_spinner="Asking JPL how well each orbit is known...")
def load_orbit_info():
    return jpl.fetch_orbit_info()


@st.cache_data(ttl=24 * 3600, show_spinner="Running today's cross-check with NASA's NeoWs feed...",
               max_entries=3)
def load_daily_check(day):
    """Today's cross-check: JPL and NeoWs over eight weeks around today. Keyed on the date,
    so it runs once a day and every visitor sees the same result."""
    start, end = day - timedelta(days=CHECK_BEFORE_DAYS), day + timedelta(days=CHECK_AFTER_DAYS)
    df = jpl.build(jpl.fetch_close_approaches(start, end), hazardous=jpl.fetch_hazardous())
    neows = neo.fetch_range(start, end)
    df, report, warnings = crosscheck.compare(df, neows, resolve=lambda n: resolve(tuple(n)))
    return df[["des", "approach_time", "in_neows"]], report, warnings, (start, end)


@st.cache_data(ttl=24 * 3600, show_spinner=False, max_entries=200)
def resolve(names):
    return jpl.current_designations(list(names))


@st.cache_data(ttl=6 * 3600, show_spinner="Looking it up in JPL's Small-Body Database...", max_entries=500)
def load_object(name):
    return jpl.lookup_object(name)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL for every close approach of this object...", max_entries=500)
def load_history(des):
    return jpl.fetch_close_approaches(date(1900, 1, 1), date(2200, 12, 31), des=des)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking Sentry about impact risk...", max_entries=500)
def load_sentry_object(des):
    return jpl.fetch_sentry_object(des)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL Horizons where it will be in the sky...", max_entries=300)
def load_ephemeris(spkid, start, stop, site):
    return visibility.ephemeris(spkid, start, stop, step="30 m", site=site)


def optional(loader, what):
    """Load an extra source. On failure, warn and carry on without it."""
    try:
        return loader()
    except Exception as e:
        st.warning(f"Could not load {what}, so it is left out for now. {e}")
        return None


def one_in(p):
    """0.000123 becomes '1 in 8,130'."""
    if p is None or not np.isfinite(p) or p <= 0:
        return ""
    return f"1 in {round(1 / p):,}"


def countdown(delta):
    s = delta.total_seconds()
    if s < 0:
        return "passed"
    if s < 3600:
        return f"in {s / 60:.0f} min"
    if s < 48 * 3600:
        return f"in {s / 3600:.1f} hours"
    return f"in {s / 86400:.1f} days"


def local_zone():
    try:
        return st.context.timezone or None
    except Exception:
        return None


def shown_times(utc, tdb):
    """Times in the zone the reader picked, without a zone attached, plus its label."""
    choice = st.session_state["tz"]
    # JPL gives times to the minute, so round to the minute after converting
    if choice == "tdb":
        return tdb.dt.round("min").dt.tz_localize(None), "TDB"
    if choice == "local" and local_zone():
        return utc.dt.round("min").dt.tz_convert(local_zone()).dt.tz_localize(None), local_zone()
    return utc.dt.round("min").dt.tz_localize(None), "UTC"


def csv_with_source(table, fetched_at, note):
    """CSV for download. Each row says where it came from and when it was retrieved."""
    out = table.copy()
    out["source"] = SOURCE
    out["retrieved_utc"] = f"{fetched_at:%Y-%m-%dT%H:%M:%SZ}"
    out["note"] = note
    return out.to_csv(index=False).encode()


def km_text(km):
    """11,740 km, or 1.02 million km."""
    if km is None or not np.isfinite(km):
        return "unknown"
    return f"{km:,.0f} km" if km < 1e6 else f"{km / 1e6:.2f} million km"


def km_ticks(top, most=4):
    """Round tick values from 0 up to top, at most `most` above 0, written out in words so
    nobody has to know that M means million or G billion."""
    step = 1.0
    while top / step > most:
        for f in (2, 2.5, 2):
            step *= f
            if top / step <= most:
                break
    while top / step < 2 and step > 1:
        step /= 10
    vals = [k * step for k in range(int(top // step) + 1)]

    def words(v):
        if v == 0:
            return "0"
        if v >= 1e9:
            return f"{v / 1e9:g} billion"
        if v >= 1e6:
            return f"{v / 1e6:g} million"
        return f"{v:,.0f}"
    return vals, [words(v) for v in vals]


def size_words(row):
    """The size as honestly as the data allows: a measured size as one number, an estimate from
    brightness as its range, then a familiar thing of about the middle size. Empty for comets
    and objects with no size."""
    best = _num(row.get("size_best_m"))
    if not np.isfinite(best):
        return ""
    like = jpl.size_comparison(best)
    if bool(row.get("size_measured")):
        return f"{best:,.0f} m across, {like}"
    lo, hi = _num(row.get("diameter_min_m")), _num(row.get("diameter_max_m"))
    if np.isfinite(lo) and np.isfinite(hi):
        return f"roughly {lo:,.0f} to {hi:,.0f} m across, {like}"
    return like


def moon_times(ld):
    """'closer than the Moon', or '6.2 times the Moon's distance'."""
    if ld < 1:
        return "closer than the Moon"
    return f"{ld:.1f} times the Moon's distance" if ld < 10 else f"{ld:.0f} times the Moon's distance"


def ra_hms(deg):
    if not np.isfinite(deg):
        return ""
    h = deg / 15
    return f"{int(h):02d}h {int(h % 1 * 60):02d}m"


def footer(fetched_at=None):
    st.divider()
    st.markdown(f"Built by [{AUTHOR}]({AUTHOR_URL}) · [Source code]({REPO_URL}) · "
                "[About the data and privacy](?v=about)")
    when = f"Data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC. " if fetched_at else ""
    st.caption(
        f"{when}Sources are JPL's close approach database, Sentry, Small-Body Database and "
        "Horizons (ssd-api.jpl.nasa.gov, ssd.jpl.nasa.gov) and NASA NeoWs (api.nasa.gov). "
        "Distances are measured from the center of Earth or the Moon. One lunar distance is "
        "384,400 km. Ranges are JPL's 3-sigma values. " + DISCLAIMER
    )


def safety_line(sentry):
    """One plain sentence on impact risk, from JPL's current Sentry list."""
    if sentry is None or sentry.empty:
        return None
    rated = sentry[sentry["torino_max"] > 0]
    if rated.empty:
        return ("**No known asteroid has a meaningful chance of hitting Earth in the next 100 "
                f"years.** All {len(sentry):,} objects on JPL's impact watch list are rated 0 on "
                "the Torino scale, which means no hazard.")
    top = int(rated["torino_max"].max())
    return (f"**{len(rated)} of the {len(sentry):,} objects on JPL's impact watch list "
            f"{'is' if len(rated) == 1 else 'are'} rated above 0 on the Torino scale** (highest "
            f"{top} of 10). Ratings above 0 almost always drop back to 0 as new observations "
            "narrow the orbit.")


_warmed = {"day": None}
_POOL = ThreadPoolExecutor(max_workers=5, thread_name_prefix="jpl-warm")


def _attempt(fn):
    try:
        fn()
    except Exception:   # the cached loaders retry, then warn and carry on
        pass


def warm_jpl_lists(today):
    """Start fetching JPL's slow lists side by side, once a day per server, and return the
    futures. Call it, load the passes, then wait on them: the first visitor waits for the
    slowest fetch instead of all of them in a row. Each fetch saves to JPL's daily disk
    cache, which the cached loaders then read."""
    if _warmed["day"] == today:
        return []
    _warmed["day"] = today
    return [_POOL.submit(_attempt, fn) for fn in (jpl.fetch_sentry, jpl.fetch_sentry_removed,
                                                  jpl.fetch_hazardous, jpl.fetch_albedo,
                                                  jpl.fetch_orbit_info)]


def open_object(des, pass_day=""):
    st.session_state["view"] = "object"
    st.session_state["obj"] = des
    st.session_state["pass"] = pass_day      # YYYY-MM-DD, or "" for the default pass


def apply_filters(df, use_distance=True):
    q = st.session_state["q"].strip().lower()
    if q:
        df = df[df["full_name"].str.lower().str.contains(q, regex=False)]
    if st.session_state["haz"]:
        df = df[df["hazardous"]]
    if st.session_state["sentry"]:
        df = df[df["on_sentry_list"]]
    if use_distance and st.session_state["maxld"] > 0:
        df = df[df["miss_ld"] < st.session_state["maxld"]]
    if st.session_state["minm"] > 0:
        df = df[df["size_best_m"] >= st.session_state["minm"]]
    return df


def decorate(df):
    df = df.copy()
    df["hazard_label"] = np.where(df["kind"] == "Comet", "Comet",
                                  np.where(df["hazardous"], "Potentially hazardous", "Not hazardous"))
    df["size_source"] = np.where(df["size_measured"], MEASURED,
                                 np.where(df["size_best_m"].notna(), ESTIMATED, ""))
    df["impact_odds"] = df["impact_prob"].map(one_in)
    df["if_it_hit"] = np.where(df["on_sentry_list"], df["size_best_m"].map(jpl.likely_effect), "")
    df["when"], tz_label = shown_times(df["approach_utc"], df["approach_time"])
    df["countdown"] = (df["approach_utc"] - pd.Timestamp.now(tz="UTC")).map(countdown)
    df.attrs["tz_label"] = tz_label
    return df


PASS_COLUMNS = {
    "name": st.column_config.TextColumn("Name", help="JPL's name. A number in front, like 99942, means "
                                        "the orbit is known well enough to be numbered. Otherwise it is "
                                        "the provisional name, the year it was found plus letters."),
    "kind": st.column_config.TextColumn("Type", help="Asteroid, Comet or Interstellar object, as JPL "
                                        "classes it. Nearly every pass is an asteroid. Comets rarely come "
                                        "this close to Earth, and only a few interstellar objects are known."),
    "countdown": st.column_config.TextColumn("When", help="How long until closest approach."),
    "time_sigma": st.column_config.TextColumn("Timing uncertainty", help="JPL's 3-sigma range for the "
                                              "time of closest approach."),
    "miss_ld": st.column_config.NumberColumn("Distance (× Moon's)", format="%.3f",
                                             help="Times the Moon's average distance, 384,400 km "
                                                  "(a lunar distance, LD)."),
    "miss_min_ld": st.column_config.NumberColumn("Could be as close as (× Moon's)", format="%.3f",
                                                 help="JPL's 3-sigma low end."),
    "miss_max_ld": st.column_config.NumberColumn("Or as far as (× Moon's)", format="%.3f",
                                                 help="JPL's 3-sigma high end."),
    "miss_km": st.column_config.NumberColumn("Distance (km)", format="localized",
                                             help="At closest approach, from the center of Earth "
                                                  "(or the Moon, in the Moon view). Earth's radius is 6,371 km."),
    "speed_kms": st.column_config.NumberColumn("Speed (km/s)", format="%.1f",
                                               help="Relative to Earth at closest approach."),
    "speed_inf_kms": st.column_config.NumberColumn("Speed without Earth's pull (km/s)", format="%.1f",
                                                   help="v-infinity: the speed it would have if "
                                                        "Earth's gravity didn't speed it up."),
    "size_best_m": st.column_config.NumberColumn("Diameter (m)", format="%.0f",
                                                 help="Width in meters. A measured size if JPL has one. "
                                                      "Otherwise the middle of the estimate from brightness."),
    "size_source": st.column_config.TextColumn("Size source", help="Measured (by radar, infrared or "
                                               "similar, from JPL's database) or estimated from brightness. "
                                               "Estimates can be off by a factor of two either way."),
    "diameter_min_m": st.column_config.NumberColumn("Estimate, min (m)", format="%.0f"),
    "diameter_max_m": st.column_config.NumberColumn("Estimate, max (m)", format="%.0f"),
    "hazardous": st.column_config.TextColumn("Potentially hazardous", help="A label for asteroids about "
                                                 "140 m or larger whose orbits come within 7.5 million km "
                                                 "of Earth's orbit. It is not a prediction of impact."),
    "sentry_status": st.column_config.TextColumn("Impact risk list", help="JPL's Sentry list."),
    "impact_odds": st.column_config.TextColumn("Impact odds", help="Sentry's combined odds over "
                                               "all possible dates in the next 100 or so years."),
    "if_it_hit": st.column_config.TextColumn("If it hit", help="What an object this size would "
                                             "likely do. Shown only for objects on Sentry's list."),
    "torino_max": st.column_config.NumberColumn("Torino", format="%d", help="0 to 10. 0 means no hazard."),
    "palermo_cum": st.column_config.NumberColumn("Palermo", format="%.2f", help="Risk compared with "
                                                 "the normal background. Below -2 means no likely consequences."),
    "orbit_quality": st.column_config.TextColumn("Orbit quality (0 best, 9 worst)", help="JPL's condition "
                                                 "code. It mostly reflects how long and how often the "
                                                 "object has been observed."),
    "found": st.column_config.TextColumn("First seen", help="The earliest observation JPL uses, and how "
                                         "long before or after the pass that was."),
    "data_arc_days": st.column_config.NumberColumn("Observed over (days)", format="localized"),
    "in_neows": st.column_config.TextColumn("In NASA NeoWs", help="From today's cross-check, "
                                                "which covers eight weeks around today. Blank outside that window."),
    "jpl_url": st.column_config.LinkColumn("JPL page", display_text="open"),
}


def pass_table(df, columns, tz_label, key):
    shown = df[["when"] + columns].copy()
    if "miss_km" in shown:
        shown["miss_km"] = shown["miss_km"].round().astype("Int64")
    for c in ("hazardous", "in_neows"):    # a check for yes, blank for no, nothing to click
        if c in shown:
            shown[c] = shown[c].map(lambda v: "✓" if v is True or v == 1 else "")
    config = {c: PASS_COLUMNS[c] for c in columns if c in PASS_COLUMNS}
    config["when"] = st.column_config.DatetimeColumn(f"Closest approach ({tz_label})", format="YYYY-MM-DD HH:mm")
    st.dataframe(shown, hide_index=True, width="stretch", column_config=config, key=key)


def download(df, fetched_at, file_stem, note):
    out = df.drop(columns=["when", "countdown", "hazard_label", "jpl_url"], errors="ignore").copy()
    out["approach_utc"] = out["approach_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out = out.rename(columns={"approach_time": "approach_tdb"})
    out["approach_tdb"] = out["approach_tdb"].dt.strftime("%Y-%m-%dT%H:%M TDB")
    st.download_button("Download as CSV, with source", csv_with_source(out, fetched_at, note),
                       file_name=f"{file_stem}.csv", mime="text/csv",
                       help="Every row includes the source, the retrieval time and JPL's orbit ID, "
                            "so the numbers can be traced and cited.")


def look_up_picker(df, key, label):
    """A list of the objects in df, and a button that opens the chosen one's own page."""
    names = df.drop_duplicates("des")
    if names.empty:
        return
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    pick = c1.selectbox(label, names["des"], key=key,
                        format_func=dict(zip(names["des"], names["name"])).get,
                        help="Opens that object's own page, with its size, orbit, every known "
                             "pass from 1900 to 2200, and where to find it in the sky.")
    c2.button("Open", key=f"{key}_go", on_click=open_object, args=(pick,), width="stretch")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan

