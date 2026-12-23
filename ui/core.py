"""Shared pieces: constants, cached data loaders, formatting and table helpers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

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
# The menu. An asteroid's own page ("object") is reached by search or by clicking, not from here.
VIEWS = {"next": "This week", "table": "All passes", "famous": "Famous flybys", "safe": "Are we safe?",
         "ask": "Ask", "about": "About"}
VIEW_HELP = {
    "next": "What's passing Earth in the next 7 days, or the dates you pick, with the closest one played out.",
    "table": "Every asteroid and comet passing Earth or the Moon in the dates you pick, as a table or as charts.",
    "famous": "A few flybys worth knowing about, past and future, each with its own page.",
    "safe": "How asteroids are found, how the risk is checked, what could be done, and what we still miss.",
    "ask": "Ask a question in your own words, or check a news headline against JPL's numbers.",
    "about": "Where the data comes from, today's cross-check, every term explained, and privacy.",
}
# old page addresses and where they go now
OLD_VIEWS = {"check": "about", "charts": "table", "moon": "table", "late": "safe", "sky": "next"}
DATED_VIEWS = ("next", "table")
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


@st.cache_data(ttl=24 * 3600, show_spinner="Asking JPL how many asteroids are known...")
def load_counts():
    """Known near Earth asteroids, in all and by size, for the "Are we safe?" page."""
    return jpl.count_neos()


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


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def load_names():
    return jpl.fetch_names()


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


KM_PER_MILE = 1.609344
FT_PER_M = 3.280839895


def imperial():
    """True when the reader picked miles. Everything is stored in km and m, and converted
    only for display."""
    try:
        return st.session_state.get("units") == "mi"
    except Exception:
        return False


def dist_unit():
    return "miles" if imperial() else "km"


def to_dist(km):
    """km in the reader's unit, as a number."""
    return km / KM_PER_MILE if imperial() else km


def km_text(km):
    """11,740 km or 1.02 million km, or the same in miles."""
    if km is None or not np.isfinite(km):
        return "unknown"
    d, unit = to_dist(km), dist_unit()
    return f"{d:,.0f} {unit}" if d < 1e6 else f"{d / 1e6:.2f} million {unit}"


def approx_dist(km):
    """A rounded figure for text that says "about": 38,000 km, or 23,600 miles."""
    d = to_dist(km)
    if d >= 1e6:
        return f"{d / 1e6:.1f} million {dist_unit()}"
    digits = max(0, len(f"{d:.0f}") - 3)
    return f"{round(d, -digits):,.0f} {dist_unit()}"


def size_unit():
    return "ft" if imperial() else "m"


def to_size(m):
    return m * FT_PER_M if imperial() else m


def m_text(m):
    """340 m, or 1,115 ft."""
    if m is None or not np.isfinite(m):
        return "unknown"
    return f"{to_size(m):,.0f} {size_unit()}"


def speed_text(kms):
    """7.4 km/s, or 4.6 miles/s."""
    if kms is None or not np.isfinite(kms):
        return "unknown"
    return f"{kms / KM_PER_MILE:.1f} miles/s" if imperial() else f"{kms:.1f} km/s"


def km_ticks(top):
    """Round tick values from 0 up to top, written out in words so nobody has to know that M
    means million or G billion. The step is the largest 1, 2 or 5 times a power of ten that
    still gives at least two ticks above 0."""
    nice = [m * 10 ** e for e in range(0, 13) for m in (1, 2, 5)]
    step = max([n for n in nice if n <= top / 2] or [1])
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


def dist_ticks(top_km):
    """km_ticks in the reader's unit: tick positions in km, labels in km or miles."""
    vals, text = km_ticks(to_dist(top_km))
    return [v * KM_PER_MILE if imperial() else v for v in vals], text


def whole_dist(km):
    """38,000 km or 23,612 miles, never 'million'. For chart labels and exact figures."""
    return f"{to_dist(km):,.0f} {dist_unit()}"


def size_words(row):
    """The size as honestly as the data allows: a measured size as one number, an estimate from
    brightness as its range, then a familiar thing of about the middle size. Empty for comets
    and objects with no size."""
    best = _num(row.get("size_best_m"))
    if not np.isfinite(best):
        return ""
    like = jpl.size_comparison(best)
    if imperial() and best >= 600:    # big ones are compared by width, not by a landmark
        like = f"about {best / 1000 / KM_PER_MILE:.1f} miles across"
    unit = size_unit()
    if bool(row.get("size_measured")):
        return f"{to_size(best):,.0f} {unit} across, {like}"
    lo, hi = _num(row.get("diameter_min_m")), _num(row.get("diameter_max_m"))
    if np.isfinite(lo) and np.isfinite(hi):
        return f"roughly {to_size(lo):,.0f} to {to_size(hi):,.0f} {unit} across, {like}"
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


def feedback_url():
    """Where "Send feedback" goes: a form set as FEEDBACK_URL in the app's secrets, or else
    the repository's issue page, which needs a GitHub account."""
    from ai.client import _secret
    url = _secret("FEEDBACK_URL")
    return url if url and url.startswith("https://") else f"{REPO_URL}/issues/new"


def code_version(root=Path(__file__).resolve().parent.parent):
    """The commit the app is running, short form, read from the checkout's .git folder. Empty when
    there's no .git folder. The live check after each push waits until this shows the new commit."""
    git = root / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        if (git / ref).exists():
            return (git / ref).read_text().strip()[:7]
        for line in (git / "packed-refs").read_text().splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7]
    except OSError:
        pass
    return ""


def footer(fetched_at=None):
    st.divider()
    st.markdown(f"Built by [{AUTHOR}]({AUTHOR_URL}) · [Source code]({REPO_URL}) · "
                f"[About the data and privacy](?v=about) · **[Send feedback]({feedback_url()})**")
    when = f"Data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC. " if fetched_at else ""
    st.caption(
        f"{when}Sources are JPL's close approach database, Sentry, Small-Body Database and "
        "Horizons (ssd-api.jpl.nasa.gov, ssd.jpl.nasa.gov) and NASA NeoWs (api.nasa.gov). "
        "Distances are measured from the center of Earth or the Moon. One lunar distance is "
        "384,400 km. Ranges are JPL's 3-sigma values. " + DISCLAIMER
        + (f" Version {code_version()}." if code_version() else "")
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
    # the hazardous list is read from the orbit info, so it isn't fetched on its own
    return [_POOL.submit(_attempt, fn) for fn in (jpl.fetch_sentry, jpl.fetch_sentry_removed,
                                                  jpl.fetch_albedo, jpl.fetch_orbit_info)]


def open_object(des, pass_day="", jump=""):
    """Open an asteroid's own page. Remembers where the reader came from, for the Back link.
    jump names a section to scroll to once the page has drawn, such as "see"."""
    ss = st.session_state
    if ss.get("view") != "object":
        ss["back_to"] = ss.get("view", "next")
    ss["view"] = "object"
    ss["nav"] = None                  # no menu item is lit while an asteroid's page is open
    ss["obj"] = des
    ss["pass"] = pass_day             # YYYY-MM-DD, or "" for the default pass
    ss["jump"] = jump
    ss["table_nonce"] = ss.get("table_nonce", 0) + 1     # clears row selections in every table


def go_to(view):
    ss = st.session_state
    ss["view"] = view
    ss["nav"] = view
    ss["more_open"] = False


FILTER_DEFAULTS = {"haz": False, "sentry": False, "maxld": 0.0, "minm": 0.0}


def clear_filters():
    st.session_state.update(FILTER_DEFAULTS)


def filter_bar(note_dist=True):
    """The filters, in a button above the list, and a plain note of any that are on, so a
    forgotten filter can't quietly hide passes."""
    ss = st.session_state
    c1, c2, c3 = st.columns([1, 3, 1], vertical_alignment="center")
    with c1.popover("Filter", icon=":material/filter_list:", width="stretch"):
        st.toggle("Only potentially hazardous", key="haz",
                  help="Asteroids about 140 m or larger whose orbits come within 7.5 million km "
                       "of Earth's orbit. A label, not a prediction of impact.")
        st.toggle("Only on JPL's impact risk list", key="sentry",
                  help="Objects with a possible impact in the next 100 or so years that JPL "
                       "hasn't yet ruled out.")
        if note_dist:
            st.number_input("Closer than (× the Moon's distance)", min_value=0.0, step=1.0, key="maxld",
                            help="0 shows every pass, out to about 78 times the Moon's distance.")
        st.number_input("At least this wide (m)", min_value=0.0, step=10.0, key="minm",
                        help="Uses the measured size, or the middle of the estimate.")
    on = []
    if ss["haz"]:
        on.append("only potentially hazardous")
    if ss["sentry"]:
        on.append("only on the impact risk list")
    if note_dist and ss["maxld"] > 0:
        on.append(f"closer than {ss['maxld']:g} × the Moon's distance")
    if ss["minm"] > 0:
        on.append(f"at least {ss['minm']:g} m wide")
    if on:
        c2.markdown("Showing " + ", ".join(on) + ".")
        c3.button("Clear filters", on_click=clear_filters, icon=":material/close:", key="clear_filters")


def apply_filters(df, use_distance=True):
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


BASIC_COLUMNS = ["name", "miss_ld", "miss_km", "size_best_m", "hazardous"]


def _unit_columns(shown, config):
    """Convert distances, sizes and speeds to miles, feet and miles/s for readers who picked miles."""
    if not imperial():
        return
    if "miss_km" in shown:
        shown["miss_km"] = (shown["miss_km"] / KM_PER_MILE).round().astype("Int64")
        config["miss_km"] = st.column_config.NumberColumn(
            "Distance (miles)", format="localized", help="At closest approach, from the center of Earth "
            "(or the Moon, in the Near the Moon view). Earth's radius is 3,959 miles.")
    for c, label in (("size_best_m", "Diameter (ft)"), ("diameter_min_m", "Estimate, min (ft)"),
                     ("diameter_max_m", "Estimate, max (ft)")):
        if c in shown:
            shown[c] = shown[c] * FT_PER_M
            config[c] = st.column_config.NumberColumn(label, format="%.0f", help="Width in feet.")
    for c, label in (("speed_kms", "Speed (miles/s)"), ("speed_inf_kms", "Speed without Earth's pull (miles/s)")):
        if c in shown:
            shown[c] = shown[c] / KM_PER_MILE
            config[c] = st.column_config.NumberColumn(label, format="%.1f", help="Relative to Earth.")


def pass_table(df, columns, tz_label, key, basic=None, on_open=None):
    """A table of passes. With basic, it starts with those few columns and a switch shows the
    rest. Clicking a row opens that object's page, or calls on_open(row) when given."""
    if basic:
        show_all = st.toggle("Show all columns", key=f"{key}_all",
                             help="The full set of JPL's numbers, including uncertainty ranges, "
                                  "impact risk, orbit quality and links.")
        columns = columns if show_all else [c for c in basic if c in df.columns]
    data = df.reset_index(drop=True)
    shown = data[["when"] + columns].copy()
    if "miss_km" in shown:
        shown["miss_km"] = shown["miss_km"].round().astype("Int64")
    for c in ("hazardous", "in_neows"):    # a check for yes, blank for no, nothing to click
        if c in shown:
            shown[c] = shown[c].map(lambda v: "✓" if v is True or v == 1 else "")
    config = {c: PASS_COLUMNS[c] for c in columns if c in PASS_COLUMNS}
    _unit_columns(shown, config)
    config["when"] = st.column_config.DatetimeColumn(f"Closest approach ({tz_label})", format="YYYY-MM-DD HH:mm")
    nonce = st.session_state.get("table_nonce", 0)
    wkey = f"{key}_{nonce}"

    def opened():       # runs before the page redraws, so it may change the view
        rows = st.session_state[wkey].selection.rows
        if not rows:
            return
        row = data.iloc[rows[0]]
        if on_open:
            on_open(row)
            st.session_state["table_nonce"] = nonce + 1
        else:
            open_object(row["des"], f"{row['approach_time']:%Y-%m-%d}")

    st.dataframe(shown, hide_index=True, width="stretch", column_config=config,
                 key=wkey, on_select=opened, selection_mode="single-row")
    st.caption("Click a row's box to open it. Click a column header to sort.")


def download(df, fetched_at, file_stem, note):
    out = df.drop(columns=["when", "countdown", "hazard_label", "jpl_url"], errors="ignore").copy()
    out["approach_utc"] = out["approach_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out = out.rename(columns={"approach_time": "approach_tdb"})
    out["approach_tdb"] = out["approach_tdb"].dt.strftime("%Y-%m-%dT%H:%M TDB")
    st.download_button("Download as CSV, with source", csv_with_source(out, fetched_at, note),
                       file_name=f"{file_stem}.csv", mime="text/csv",
                       help="Every row includes the source, the retrieval time and JPL's orbit ID, "
                            "so the numbers can be traced and cited.")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan

