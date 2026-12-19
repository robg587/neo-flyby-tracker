"""Streamlit dashboard for asteroids and comets passing Earth. Run with: streamlit run app.py"""
import logging
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import crosscheck
import flyby
import jpl
import neo
import visibility

logging.basicConfig(level=logging.INFO)

HAZARD_COLORS = {"Potentially hazardous": "#d62728", "Not hazardous": "#1f77b4", "Comet": "#7f7f7f"}
MEASURED = "Measured (JPL database)"
ESTIMATED = "Estimated from brightness"
MAX_DAYS = 366
LD_KM = neo.LUNAR_DISTANCE_KM
# The NeoWs cross-check runs once a day on a fixed eight week window around today, shared by
# every visitor, so the NASA key is used about eight times a day whatever the traffic.
CHECK_BEFORE_DAYS, CHECK_AFTER_DAYS = 28, 27
VIEWS = {"next": "Coming up", "charts": "Charts", "table": "All passes", "moon": "Moon",
         "object": "Look up", "check": "Data check"}
TZ = {"utc": "UTC", "local": "My local time", "tdb": "TDB (JPL's time scale)"}
SOURCE = ("JPL Solar System Dynamics and CNEOS, close approach database "
          "(https://ssd-api.jpl.nasa.gov/cad.api)")
DISCLAIMER = ("This is an independent project, not an official NASA or JPL product, and is not "
              "endorsed by either. For authoritative data use JPL's CNEOS site (cneos.jpl.nasa.gov).")

st.set_page_config(page_title="Asteroid Tracker", page_icon="☄️", layout="wide")
# On phones Streamlit stacks every column. Keep the four summary numbers in a 2 by 2 grid instead.
st.html("""<style>
@media (max-width: 640px) {
  .st-key-summary [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; gap: 0.5rem 1rem; }
  .st-key-summary [data-testid="stColumn"] { flex: 1 1 calc(50% - 1rem) !important;
                                             min-width: calc(50% - 1rem) !important; }
  [data-testid="stMetricValue"] { font-size: 1.6rem; }
  h3 { font-size: 1.3rem; }
}
</style>""")


# ---- the page address holds the view and filters, so links can be shared ------
def _qp(key, default, cast=str):
    try:
        return cast(st.query_params[key]) if key in st.query_params else default
    except (TypeError, ValueError):
        return default


def _init(key, value):
    if key not in st.session_state:
        st.session_state[key] = value


today = neo.today_utc()
_start = _qp("from", today, date.fromisoformat)
_end = _qp("to", _start + timedelta(days=6), date.fromisoformat)
_init("view", _qp("v", "next") if _qp("v", "next") in VIEWS else "next")
_init("dates", (_start, max(_end, _start)))
_init("tz", _qp("tz", "utc") if _qp("tz", "utc") in TZ else "utc")
_init("haz", _qp("haz", "0") == "1")
_init("sentry", _qp("sentry", "0") == "1")
_init("q", _qp("q", ""))
_init("maxld", max(_qp("maxld", 0.0, float), 0.0))
_init("minm", max(_qp("minm", 0.0, float), 0.0))
_init("obj", _qp("obj", ""))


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


# ---- sidebar ----------------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    picked = st.date_input("Date range", key="dates", help=f"Up to {MAX_DAYS} days.")
    st.selectbox("Show times in", list(TZ), format_func=TZ.get, key="tz")
    if st.session_state["tz"] == "local" and not local_zone():
        st.caption("Your browser didn't share a time zone, so times are in UTC.")
    st.subheader("Filters")
    st.text_input("Search names", key="q", placeholder="e.g. 2026 WG2 or Apophis")
    st.toggle("Only potentially hazardous", key="haz")
    st.toggle("Only on JPL's impact risk list", key="sentry")
    st.number_input("Closer than (× the Moon's distance)", min_value=0.0, step=1.0, key="maxld",
                    help="0 shows every pass JPL lists, out to 0.2 AU (about 78 times the Moon's "
                         "distance, or 78 lunar distances).")
    st.number_input("At least this wide (m)", min_value=0.0, step=10.0, key="minm",
                    help="Uses the measured size, or the middle of the estimate.")
    ok_dates = isinstance(picked, tuple) and len(picked) == 2
    days = (picked[1] - picked[0]).days + 1 if ok_dates else 0

    with st.expander("What the terms mean"):
        st.markdown(
            "**Potentially hazardous.** A rule, not a risk estimate. It applies to asteroids that "
            "are fairly large (absolute magnitude 22 or brighter, roughly 140 m or more) and whose "
            "orbit comes within about 7.5 million km of Earth's orbit. Comets aren't rated this way.\n\n"
            "**Impact risk list (Sentry).** JPL's Sentry system checks every known near Earth "
            "asteroid for possible impacts over the next 100 or so years. An object stays on the "
            "list until new observations rule its impacts out. The **Torino scale** (0 to 10) is "
            "the public rating, where 0 means no meaningful risk. The **Palermo scale** compares "
            "the risk to the normal background rate. Below -2 means no likely consequences, and "
            "-2 to 0 means it merits careful monitoring.\n\n"
            "**Orbit quality.** JPL's condition code, from 0 (orbit very well known) to 9 (barely "
            "known). It comes mostly from how long and how often the object has been observed. "
            "Poor orbits give wider distance and time ranges.\n\n"
            "**First seen.** The earliest observation JPL uses. For older objects this can be an "
            "image found later in archives, so it may come before the official discovery.\n\n"
            "**Uncertainty.** Ranges shown are JPL's 3-sigma values.\n\n"
            "**Time.** JPL computes in TDB, which runs 69.2 seconds ahead of UTC. This app "
            "converts to UTC or your local time unless you pick TDB."
        )
    st.caption("The page address keeps your view and filters, so you can copy it to share.")
    with st.expander("Privacy"):
        st.markdown(
            "There are no accounts, and the app stores nothing "
            "about you.\n\n"
            "If you turn on your location under \"Can I see it?\", it is rounded to about 1 km "
            "and sent to JPL Horizons to work out your sky. The answer is held in the server's "
            "memory for up to 6 hours so repeat views are fast, then dropped. Your location is "
            "never written to disk or put in the page address.\n\n"
            "The app is hosted on Streamlit Community Cloud, which keeps its own usage data under "
            "[Streamlit's privacy policy](https://streamlit.io/privacy-policy). Data requests go "
            "from the server to NASA and JPL, not from your browser."
        )

# keep the address in step with the settings
st.query_params.from_dict({k: v for k, v in {
    "v": st.session_state["view"],
    "from": picked[0].isoformat() if ok_dates else None,
    "to": picked[1].isoformat() if ok_dates else None,
    "tz": st.session_state["tz"] if st.session_state["tz"] != "utc" else None,
    "haz": "1" if st.session_state["haz"] else None,
    "sentry": "1" if st.session_state["sentry"] else None,
    "q": st.session_state["q"] or None,
    "maxld": f"{st.session_state['maxld']:g}" if st.session_state["maxld"] else None,
    "minm": f"{st.session_state['minm']:g}" if st.session_state["minm"] else None,
    "obj": st.session_state["obj"] if st.session_state["view"] == "object" and st.session_state["obj"] else None,
}.items() if v is not None})

st.title("☄️ Near Earth Asteroid Tracker")
st.caption("Every known asteroid and comet passing within 30 million km of Earth, about 78 times "
           "the Moon's distance. Data from NASA's Jet Propulsion Laboratory (JPL), updated as JPL "
           "finds new objects and refines orbits.")
view = st.radio("View", list(VIEWS), format_func=VIEWS.get, key="view", horizontal=True,
                label_visibility="collapsed")


def footer(fetched_at=None):
    st.divider()
    when = f"Data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC. " if fetched_at else ""
    st.caption(
        f"{when}Sources are JPL's close approach database, Sentry, Small-Body Database and "
        "Horizons (ssd-api.jpl.nasa.gov, ssd.jpl.nasa.gov) and NASA NeoWs (api.nasa.gov). "
        "Distances are measured from the center of Earth or the Moon. One lunar distance is "
        "384,400 km. Ranges are JPL's 3-sigma values. " + DISCLAIMER
    )


def open_object(des):
    st.session_state["view"] = "object"
    st.session_state["obj"] = des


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
    "name": "Name",
    "kind": "Type",
    "countdown": "When",
    "time_sigma": st.column_config.TextColumn("Timing uncertainty", help="JPL's 3-sigma range for the "
                                              "time of closest approach."),
    "miss_ld": st.column_config.NumberColumn("Distance (× Moon's)", format="%.3f",
                                             help="Times the Moon's average distance, 384,400 km "
                                                  "(a lunar distance, LD)."),
    "miss_min_ld": st.column_config.NumberColumn("Could be as close as (× Moon's)", format="%.3f",
                                                 help="JPL's 3-sigma low end."),
    "miss_max_ld": st.column_config.NumberColumn("Or as far as (× Moon's)", format="%.3f",
                                                 help="JPL's 3-sigma high end."),
    "miss_km": st.column_config.NumberColumn("Distance (km)", format="localized"),
    "speed_kms": st.column_config.NumberColumn("Speed (km/s)", format="%.1f",
                                               help="Relative to Earth at closest approach."),
    "speed_inf_kms": st.column_config.NumberColumn("Speed without Earth's pull (km/s)", format="%.1f",
                                                   help="v-infinity: the speed it would have if "
                                                        "Earth's gravity didn't speed it up."),
    "size_best_m": st.column_config.NumberColumn("Diameter (m)", format="%.0f"),
    "size_source": "Size source",
    "diameter_min_m": st.column_config.NumberColumn("Estimate, min (m)", format="%.0f"),
    "diameter_max_m": st.column_config.NumberColumn("Estimate, max (m)", format="%.0f"),
    "hazardous": st.column_config.CheckboxColumn("Potentially hazardous"),
    "sentry_status": st.column_config.TextColumn("Impact risk list", help="JPL's Sentry list."),
    "impact_odds": st.column_config.TextColumn("Impact odds", help="Sentry's combined odds over "
                                               "all possible dates in the next 100 or so years."),
    "if_it_hit": st.column_config.TextColumn("If it hit", help="What an object this size would "
                                             "likely do. Shown only for objects on Sentry's list."),
    "torino_max": st.column_config.NumberColumn("Torino", format="%d", help="0 to 10. 0 means no hazard."),
    "palermo_cum": st.column_config.NumberColumn("Palermo", format="%.2f", help="Risk compared with "
                                                 "the normal background. Below -2 means no likely consequences."),
    "orbit_quality": st.column_config.TextColumn("Orbit quality (0 best, 9 worst)"),
    "found": "First seen",
    "data_arc_days": st.column_config.NumberColumn("Observed over (days)", format="localized"),
    "in_neows": st.column_config.CheckboxColumn("In NASA NeoWs", help="From today's cross-check, "
                                                "which covers eight weeks around today. Blank outside that window."),
    "jpl_url": st.column_config.LinkColumn("JPL page", display_text="open"),
}


def pass_table(df, columns, tz_label, key):
    shown = df[["when"] + columns].copy()
    if "miss_km" in shown:
        shown["miss_km"] = shown["miss_km"].round().astype("Int64")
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


def look_up_picker(df, key):
    names = df.drop_duplicates("des")
    if names.empty:
        return
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    pick = c1.selectbox("Look up one of these", names["des"], key=key,
                        format_func=dict(zip(names["des"], names["name"])).get)
    c2.button("Open", key=f"{key}_go", on_click=open_object, args=(pick,), width="stretch")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


# ============================================================================
# The flyby view
# ============================================================================
@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL Horizons for the path past Earth...", max_entries=300)
def load_flyby(spkid, center_tdb, half_span_s):
    return flyby.to_flyby_plane(flyby.fetch_vectors(spkid, center_tdb, half_span_s))


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL Horizons where the Moon was...", max_entries=300)
def load_moon(center_tdb, half_span_s):
    return flyby.fetch_vectors(None, center_tdb, half_span_s, command="301")


def default_pass(hist, now):
    """The pass to show first: one within a year of today, the coming one before a past one,
    else the next one, else the last."""
    near = hist[(hist["approach_utc"] - now).abs() <= pd.Timedelta(days=365)]
    future = hist[hist["approach_utc"] >= now]
    if not near.empty:
        ahead = near[near["approach_utc"] >= now]
        return ahead.index[0] if not ahead.empty else near.index[-1]
    return future.index[0] if not future.empty else hist.index[-1]


def _tick_step(half_span_s):
    for step in (600, 1800, 3600, 3 * 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 5 * 86400):
        if half_span_s / step <= 4:
            return step
    return 10 * 86400


def _offset_label(seconds):
    sign = "+" if seconds > 0 else "-"
    s = abs(seconds)
    if s < 3600:
        return f"{sign}{s / 60:.0f} min"
    if s < 86400:
        return f"{sign}{s / 3600:.0f} h"
    return f"{sign}{s / 86400:.0f} d"


def flyby_figure(path, miss_km, name, extent=None, height=620):
    i = path.attrs["ca_index"]
    ca_time = path["time_tdb"].iloc[i]
    if extent is None:
        extent = max(path["u"].abs().max(), path["v"].abs().max()) * 1.08
    fig = go.Figure()
    # rings for scale: Earth to scale, geostationary satellites, the Moon's distance
    for radius, label, dash, show in (
            (flyby.GEO_RADIUS_KM, "Geostationary satellites", "dash", extent < 12 * flyby.GEO_RADIUS_KM),
            (LD_KM, "Moon's distance", "dot", extent > 0.8 * LD_KM)):
        if show:
            cx, cy = flyby.circle(radius)
            fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", name=label, hoverinfo="name",
                                     line=dict(color="#9e9e9e", dash=dash, width=1)))
    fig.add_shape(type="circle", x0=-flyby.EARTH_RADIUS_KM, y0=-flyby.EARTH_RADIUS_KM,
                  x1=flyby.EARTH_RADIUS_KM, y1=flyby.EARTH_RADIUS_KM,
                  fillcolor="#2f6fb5", line=dict(color="#2f6fb5"))
    # legend entry only; the disc itself is the shape above, drawn to scale
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name="Earth (to scale)",
                             marker=dict(size=8, color="#2f6fb5")))
    # the path, with hover in plain words
    secs = (path["time_tdb"] - ca_time).dt.total_seconds()
    hover = [f"{_offset_label(t) if abs(t) >= 60 else 'closest approach'}<br>"
             f"{d:,.0f} km from Earth's center<br>{v:.1f} km/s"
             for t, d, v in zip(secs, path["dist_km"], path["speed_kms"])]
    fig.add_trace(go.Scatter(x=path["u"], y=path["v"], mode="lines", name=name,
                             line=dict(color="#d62728", width=3), hovertext=hover, hoverinfo="text"))
    # time marks either side of closest approach
    inside = (path["u"].abs() <= extent) & (path["v"].abs() <= extent)
    step = _tick_step(secs[inside].abs().max())
    reach = secs[inside].abs().max()
    marks = [k * step for k in range(-int(reach // step), int(reach // step) + 1) if k]
    idx = [int((secs - m).abs().idxmin()) for m in marks]
    fig.add_trace(go.Scatter(x=path["u"].iloc[idx], y=path["v"].iloc[idx], mode="markers+text",
                             text=[_offset_label(m) for m in marks], textposition="middle right",
                             marker=dict(size=6, color="#d62728"), name="Time from closest approach",
                             hoverinfo="skip", textfont=dict(size=11)))
    # direction of travel
    j = min(len(path) - 1, i + max(3, len(path) // 6))
    k = min(len(path) - 1, j + 3)
    fig.add_annotation(x=path["u"].iloc[k], y=path["v"].iloc[k], ax=path["u"].iloc[j], ay=path["v"].iloc[j],
                       xref="x", yref="y", axref="x", ayref="y", showarrow=True, arrowhead=3,
                       arrowsize=1.5, arrowcolor="#d62728", text="")
    # closest approach
    fig.add_trace(go.Scatter(x=[path["u"].iloc[i]], y=[path["v"].iloc[i]], mode="markers",
                             marker=dict(size=11, color="#d62728", line=dict(color="white", width=2)),
                             name="Closest approach", hoverinfo="name"))
    fig.add_annotation(x=path["u"].iloc[i], y=path["v"].iloc[i], text=f"{miss_km:,.0f} km",
                       showarrow=False, xanchor="left", xshift=10, font=dict(size=13))
    fig.update_xaxes(range=[-extent, extent], title_text="km", tickformat="~s", zeroline=False)
    fig.update_yaxes(range=[-extent, extent], title_text="km", tickformat="~s", zeroline=False,
                     scaleanchor="x", scaleratio=1)
    fig.update_layout(height=height, margin=dict(t=20, b=10), legend=dict(orientation="h", y=-0.12),
                      plot_bgcolor="white")
    return fig


def flyby_animation(path, miss_km, name, moon=None, extent=None, height=640):
    """The pass played out: a moving dot with a trail and a clock, and the Moon where it
    really was, laid onto the same plane. Plotly runs the frames in the browser."""
    i_ca = path.attrs["ca_index"]
    ca_time = path["time_tdb"].iloc[i_ca]
    if extent is None:
        extent = max(path["u"].abs().max(), path["v"].abs().max()) * 1.08
    utc = jpl.tdb_to_utc(path["time_tdb"].dt.tz_localize("UTC")).reset_index(drop=True)
    secs = (path["time_tdb"] - ca_time).dt.total_seconds().reset_index(drop=True)
    idx = flyby.frame_indices(len(path))
    if i_ca not in idx:
        idx = sorted(idx + [i_ca])

    fig = go.Figure()
    for radius, label, dash, show in (
            (flyby.GEO_RADIUS_KM, "Geostationary satellites", "dash", extent < 12 * flyby.GEO_RADIUS_KM),
            (LD_KM, "Moon's distance", "dot", extent > 0.8 * LD_KM)):
        if show:
            cx, cy = flyby.circle(radius)
            fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", name=label, hoverinfo="skip",
                                     line=dict(color="#9e9e9e", dash=dash, width=1)))
    fig.add_shape(type="circle", x0=-flyby.EARTH_RADIUS_KM, y0=-flyby.EARTH_RADIUS_KM,
                  x1=flyby.EARTH_RADIUS_KM, y1=flyby.EARTH_RADIUS_KM,
                  fillcolor="#2f6fb5", line=dict(color="#2f6fb5"))
    fig.add_trace(go.Scatter(x=path["u"], y=path["v"], mode="lines", name="Full path",
                             line=dict(color="#d62728", width=1, dash="dot"), hoverinfo="skip"))
    show_moon = moon is not None and len(moon) == len(path)
    if show_moon:
        fig.add_trace(go.Scatter(x=moon["u"], y=moon["v"], mode="lines", name="Moon's path",
                                 line=dict(color="#7f7f7f", width=1), hoverinfo="skip"))

    def moving(k):
        """The traces that change from frame to frame: trail, dot, and the Moon."""
        out = [go.Scatter(x=path["u"].iloc[: k + 1], y=path["v"].iloc[: k + 1], mode="lines",
                          line=dict(color="#d62728", width=3), name=name, hoverinfo="skip"),
               go.Scatter(x=[path["u"].iloc[k]], y=[path["v"].iloc[k]], mode="markers",
                          marker=dict(size=12, color="#d62728", line=dict(color="white", width=2)),
                          name=name, showlegend=False, hoverinfo="skip")]
        if show_moon:
            out.append(go.Scatter(x=[moon["u"].iloc[k]], y=[moon["v"].iloc[k]], mode="markers",
                                  marker=dict(size=12, color="#bdbdbd", line=dict(color="#616161", width=1)),
                                  name="Moon", hoverinfo="skip"))
        return out + [clock(k)]

    def clock(k):
        """Time and distance, as a text trace in the top left so it moves with the frames."""
        t = secs.iloc[k]
        when = "closest approach" if abs(t) < 60 else _offset_label(t).replace("+", "+ ").replace("-", "- ")
        return go.Scatter(x=[-extent * 0.97], y=[extent * 0.97], mode="text", textposition="bottom right",
                          text=[f"<b>{utc.iloc[k]:%Y-%m-%d %H:%M} UTC</b> ({when})<br>"
                                f"{path['dist_km'].iloc[k]:,.0f} km from Earth's center"],
                          textfont=dict(size=13), showlegend=False, hoverinfo="skip")

    first = idx[0]
    base = len(fig.data)
    for tr in moving(first):
        fig.add_trace(tr)
    moving_ids = list(range(base, len(fig.data)))
    fig.frames = [go.Frame(data=moving(k), traces=moving_ids, name=str(k)) for k in idx]
    play = dict(frame=dict(duration=70, redraw=False), transition=dict(duration=0),
                fromcurrent=True, mode="immediate")
    fig.update_layout(
        updatemenus=[dict(type="buttons", direction="left", x=0, y=-0.09, xanchor="left", yanchor="top",
                          pad=dict(t=0, r=10), showactive=False,
                          buttons=[dict(label="▶ Play", method="animate", args=[None, play]),
                                   dict(label="❚❚ Pause", method="animate",
                                        args=[[None], dict(frame=dict(duration=0, redraw=False),
                                                           mode="immediate")])])],
        sliders=[dict(active=0, x=0.24, len=0.76, y=-0.09, yanchor="top", pad=dict(t=0),
                      currentvalue=dict(visible=False), tickcolor="rgba(0,0,0,0)",
                      font=dict(color="rgba(0,0,0,0)"),
                      steps=[dict(method="animate", label=str(k),
                                  args=[[str(k)], dict(frame=dict(duration=0, redraw=False),
                                                       mode="immediate")]) for k in idx])],
        height=height, margin=dict(t=20, b=110), plot_bgcolor="white",
        legend=dict(orientation="h", y=-0.2), uirevision="flyby")
    fig.update_xaxes(range=[-extent, extent], title_text=None, tickformat="~s", zeroline=False)
    fig.update_yaxes(range=[-extent, extent], title_text=None, tickformat="~s", zeroline=False,
                     scaleanchor="x", scaleratio=1)
    return fig


def flyby_section(spkid, row):
    st.markdown("**The flyby**")
    miss_km, speed = float(row["miss_km"]), float(row["speed_kms"] or 0)
    half = flyby.half_span_seconds(miss_km, speed)
    try:
        path = load_flyby(spkid, row["approach_time"].tz_localize(None).to_pydatetime(), half)
    except Exception as e:
        st.warning(f"Could not get the path from JPL Horizons. {e}")
        return
    if path.empty:
        st.write("JPL Horizons returned no positions for this pass.")
        return
    name = row.get("name", "Path")
    near, zoom = None, None
    if miss_km < LD_KM:
        # close passes get a second chart zoomed in on Earth, with its own finer path
        zoom = max(2.5 * miss_km, 3 * flyby.EARTH_RADIUS_KM)
        try:
            near = load_flyby(spkid, row["approach_time"].tz_localize(None).to_pydatetime(),
                              1.6 * zoom / max(speed, 0.5))
        except Exception:
            near = None
        left, right = st.columns(2)
        with left:
            st.caption("Close up, Earth to scale")
            if near is not None and not near.empty:
                st.plotly_chart(flyby_figure(near, miss_km, name, extent=zoom, height=480), width="stretch")
            else:
                st.write("The close up could not be loaded.")
        with right:
            st.caption("Wider view, out past the Moon's distance")
            st.plotly_chart(flyby_figure(path, miss_km, name, height=480), width="stretch")
    else:
        st.plotly_chart(flyby_figure(path, miss_km, name), width="stretch")
    alt = miss_km - flyby.EARTH_RADIUS_KM
    where = (f"{alt:,.0f} km above the surface" if alt < 2 * flyby.GEO_RADIUS_KM else
             f"{row['miss_ld']:.2f} times the Moon's distance")
    lines = [f"Closest approach was {miss_km:,.0f} km from Earth's center, {where}."]
    if miss_km < flyby.GEO_RADIUS_KM:
        lines.append("That is inside the ring of geostationary satellites.")
    elif miss_km < LD_KM:
        lines.append("That is inside the Moon's orbit.")
    # Only inside the Moon's distance, over a few days, is the bend mostly Earth's pull. Farther
    # out, a geocentric path also curves because Earth and the object both circle the Sun.
    bend = flyby.bend_degrees(path)
    if miss_km < LD_KM and half <= 3 * 86400 and bend >= 1:
        lines.append(f"Earth's gravity bent its path by about {bend:.0f}° as it went by.")
    lo, hi = row["miss_min_ld"] * LD_KM, row["miss_max_ld"] * LD_KM
    if hi - lo > 1:
        lines.append(f"JPL's 3-sigma range for the closest distance is {lo:,.0f} to {hi:,.0f} km.")
    st.write(" ".join(lines))
    st.caption("Seen from straight above the plane the object moved in, with Earth at the center. "
               "Distances are to scale. The dotted circle marks the Moon's distance, not where the "
               "Moon was. Marks show time before (-) and after (+) closest approach. Path from JPL "
               "Horizons, using JPL's current orbit.")

    # the same pass, played out
    st.markdown("**Watch it go by**")
    center = row["approach_time"].tz_localize(None).to_pydatetime()
    if miss_km < LD_KM and near is not None and not near.empty:
        # the close up: the Moon is far off this scale, so it is left out
        st.plotly_chart(flyby_animation(near, miss_km, name, extent=zoom), width="stretch")
        st.caption("The close up, played out. Press Play or drag the slider. Earth is to scale.")
    else:
        try:
            moon = flyby.project(load_moon(center, half), path)
        except Exception:
            moon = None
        st.plotly_chart(flyby_animation(path, miss_km, name, moon=moon), width="stretch")
        moon_note = ""
        if moon is not None:
            tilt = float(moon["off_plane_km"].median())
            moon_note = (" The gray dot is the Moon where it really was at each moment, from JPL "
                         "Horizons. It is drawn flat onto the same plane, so it can look closer to the "
                         f"path than it was. It sat about {tilt:,.0f} km above or below that plane.")
        st.caption("Press Play or drag the slider." + moon_note)
    future = row["approach_utc"] > pd.Timestamp.now(tz="UTC")
    st.caption(("Predicted" if future else "Computed") + " from JPL's current orbit for this "
               "object. Positions are JPL's best estimate, not a certainty.")


# ============================================================================
# Look up one object
# ============================================================================
def object_view():
    st.text_input("Asteroid or comet", key="obj",
                  placeholder="Name, number or designation, e.g. Apophis, 433, 2026 WG2 or 169P")
    name = st.session_state["obj"].strip()
    if not name:
        st.info("Type a name above, or open one from the Coming up or All passes views.")
        return
    try:
        entry, matches = load_object(name)
    except Exception as e:
        st.error(f"Could not reach JPL's Small-Body Database. {e}")
        return
    if entry is None:
        if matches:
            st.write(f"\"{name}\" matches more than one object. Pick one.")
            for label, des in matches[:20]:
                st.button(label, key=f"m_{des}", on_click=open_object, args=(des,))
        else:
            st.warning(f"JPL's Small-Body Database has nothing called \"{name}\".")
        return

    obj, orbit = entry["object"], entry.get("orbit", {})
    phys = {p["name"]: p for p in entry.get("phys_par", [])}
    elements = {e["name"]: e.get("value") for e in orbit.get("elements", [])}
    kind = "Comet" if str(obj.get("kind", "")).startswith("c") else jpl.object_kind(obj.get("fullname", ""))
    des = obj["des"]

    st.header(obj.get("fullname", des))
    tags = [kind, (obj.get("orbit_class") or {}).get("name", "")]
    if obj.get("neo"):
        tags.append("Near Earth object")
    if obj.get("pha"):
        tags.append("Potentially hazardous")
    st.caption(" · ".join(t for t in tags if t))
    disc = entry.get("discovery") or {}
    if disc.get("discovery"):
        st.write(disc["discovery"])

    arc = _num(orbit.get("data_arc"))
    if not np.isfinite(arc):
        try:   # JPL leaves the arc blank for very short records
            arc = (date.fromisoformat(orbit["last_obs"]) - date.fromisoformat(orbit["first_obs"])).days
        except (KeyError, TypeError, ValueError):
            pass
    moid = _num(orbit.get("moid"))
    c = st.columns(5)
    quality = jpl.orbit_quality_label(orbit.get("condition_code"))
    c[0].metric("Orbit quality", quality.split(" ")[0] if quality else "unknown",
                help="JPL's condition code, 0 (very well known) to 9 (barely known).")
    if quality:
        c[0].caption(quality.split(" ", 1)[1].strip("()") + ", on a scale of 0 best to 9 worst")
    arc_text = (f"{arc / 365.25:.1f} years" if arc >= 730 else f"{arc:,.0f} days") if np.isfinite(arc) else "unknown"
    c[1].metric("Observed over", arc_text,
                help=f"First seen {orbit.get('first_obs', '?')}, last seen {orbit.get('last_obs', '?')}.")
    c[2].metric("Observations used", f"{int(orbit['n_obs_used']):,}" if orbit.get("n_obs_used") else "unknown")
    c[3].metric("Orbit gap (km)",
                (f"{moid * jpl.AU_KM:,.0f}" if moid * jpl.AU_KM < 1e6 else
                 f"{moid * jpl.AU_KM / 1e6:.2f}M") if np.isfinite(moid) else "unknown",
                help="The MOID, or minimum orbit intersection distance: the closest the two orbits "
                     "come to each other. It is not a pass. The two bodies are rarely at that spot at the same "
                     "time. M means million.")
    h = _num(phys.get("H", {}).get("value"))
    d_meas = _num(phys.get("diameter", {}).get("value"))
    if np.isfinite(d_meas):
        c[4].metric("Size", f"{d_meas * 1000:,.0f} m", help="Measured, from JPL's database.")
    elif np.isfinite(h) and kind != "Comet":
        lo, hi = jpl.size_from_h(h, jpl.ALBEDO_BRIGHT), jpl.size_from_h(h, jpl.ALBEDO_DARK)
        c[4].metric("Size", f"{lo:,.0f} to {hi:,.0f} m", help="Estimated from brightness (H), "
                    "assuming the surface reflects 5% to 25% of sunlight.")
    else:
        c[4].metric("Size", "unknown")
    st.caption(f"Orbit solution {orbit.get('orbit_id', '?')} from {orbit.get('soln_date', '?')}. "
               f"[Open in JPL's Small-Body Database]"
               f"(https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr={des.replace(' ', '%20')})")

    with st.expander("Orbit"):
        def el(k, fmt):
            v = _num(elements.get(k))
            return fmt.format(v) if np.isfinite(v) else ""
        per = _num(elements.get("per"))
        st.dataframe(pd.DataFrame([
            ("Semi-major axis", el("a", "{:.4f} AU")), ("Eccentricity", el("e", "{:.4f}")),
            ("Inclination", el("i", "{:.2f}°")), ("Closest to the Sun (perihelion)", el("q", "{:.4f} AU")),
            ("Farthest from the Sun (aphelion)", el("ad", "{:.4f} AU")),
            ("Orbital period", f"{per / 365.25:.2f} years" if np.isfinite(per) else ""),
        ], columns=["Element", "Value"]), hide_index=True)

    # impact risk
    st.subheader("Impact risk")
    try:
        summary, impacts = load_sentry_object(des)
    except Exception as e:
        summary, impacts = None, None
        st.warning(f"Could not reach JPL's Sentry system. {e}")
    else:
        if summary is None:
            st.write("Not on JPL's Sentry impact risk list. Sentry has found no possible impact "
                     "in the next 100 or so years with current observations.")
        elif "removed" in summary:
            st.write(f"Taken off JPL's Sentry list on {summary['removed']}, after new observations "
                     "ruled out the impacts it had been watching.")
        else:
            p = _num(summary.get("ip"))
            size = _num(summary.get("diameter")) * 1000
            torino = summary.get("ts_max", "?")
            st.write(
                f"On JPL's Sentry list. Combined impact odds over all {summary.get('n_imp', '?')} "
                f"possible dates are {one_in(p)} ({p:.2e}). Torino scale {torino}"
                + (", which means no hazard" if str(torino) == "0" else "")
                + f". Palermo scale {summary.get('ps_cum', '?')}. Last observed {summary.get('last_obs', '?')}.")
            if np.isfinite(size):
                st.info(f"**For scale.** Sentry puts it at about {size:,.0f} m wide, "
                        f"{jpl.size_comparison(size)}. An object this size {jpl.likely_effect(size)}. "
                        "For comparison, the asteroid that exploded over Chelyabinsk, Russia in 2013 "
                        "was about 20 m. It broke windows across the city but did not reach the ground in one piece.")
            st.caption("Sentry lists every possible impact it can't yet rule out, even very unlikely "
                       "ones. Almost every object on the list is eventually removed as new "
                       "observations narrow its orbit.")
            if impacts is not None and not impacts.empty:
                top = impacts.sort_values("ip", ascending=False).head(10)
                top = top.assign(odds=top["ip"].map(one_in))
                top = top[[c for c in ["date", "odds", "ip", "ps", "ts", "energy"] if c in top]]
                st.dataframe(top, hide_index=True, column_config={
                    "date": "Possible impact date (TDB)", "odds": "Odds",
                    "ip": st.column_config.NumberColumn("Probability", format="%.2e"),
                    "ps": st.column_config.NumberColumn("Palermo", format="%.2f"),
                    "ts": "Torino",
                    "energy": st.column_config.NumberColumn("Energy (megatons TNT)", format="%.2e"),
                })

    # every close approach
    st.subheader("Every close approach to Earth, 1900 to 2200")
    try:
        hist = load_history(des)
    except Exception as e:
        st.warning(f"Could not load this object's close approaches. {e}")
        return
    if hist.empty:
        st.write("JPL lists no passes within 0.2 AU of Earth between 1900 and 2200.")
        return
    hist = jpl.build(hist).sort_values("approach_time").reset_index(drop=True)
    hist["when"], tz_label = shown_times(hist["approach_utc"], hist["approach_time"])
    now = pd.Timestamp.now(tz="UTC")
    fig = px.scatter(hist, x="when", y="miss_ld", log_y=True,
                     error_y=hist["miss_max_ld"] - hist["miss_ld"],
                     error_y_minus=hist["miss_ld"] - hist["miss_min_ld"],
                     hover_data={"time_sigma": True, "miss_km": ":,.0f", "speed_kms": ":.1f"},
                     labels={"when": f"Closest approach ({tz_label})", "miss_ld": "Distance (× Moon's distance)",
                             "time_sigma": "Timing uncertainty", "miss_km": "Distance (km)", "speed_kms": "Speed (km/s)"})
    fig.add_hline(y=1, line_dash="dot")
    fig.add_annotation(y=0, yref="y", x=1, xref="paper", text="Moon's distance",
                       showarrow=False, xanchor="right", yanchor="bottom")
    fig.add_vline(x=now.tz_localize(None).to_pydatetime(), line_dash="dash", line_color="gray")
    fig.update_yaxes(dtick=1)   # powers of ten only; plotly's in-between labels read as "5, 2"
    fig.update_layout(height=380, margin=dict(t=20, b=10))
    st.plotly_chart(fig, width="stretch")
    st.caption("Bars are JPL's 3-sigma distance range. Predictions get less certain the further "
               "they are from today, most of all after a very close pass. The dashed line is now.")
    pass_table(hist, ["time_sigma", "miss_ld", "miss_min_ld", "miss_max_ld", "miss_km", "speed_kms",
                      "speed_inf_kms"], tz_label, key="hist_table")

    # one pass up close
    st.subheader("One pass up close")
    pick = st.selectbox("Pass", list(hist.index), index=int(default_pass(hist, now)),
                        format_func=lambda i: f"{hist.at[i, 'when']:%Y-%m-%d} at {hist.at[i, 'miss_ld']:.2f} × the Moon's distance")
    row = hist.loc[pick]
    flyby_section(obj.get("spkid") or des, row)

    # can I see it?
    st.subheader("Can I see it?")
    with st.expander("Your location (optional, for height above your horizon)"):
        st.caption("Rounded to about 1 km and used only to ask JPL Horizons for your sky. It is "
                   "not saved or kept in the page address.")
        use_site = st.toggle("Use my location", key="use_site")
        l1, l2 = st.columns(2)
        lat = l1.number_input("Latitude (°, north is +)", -90.0, 90.0, 0.0, 0.1, key="lat")
        lon = l2.number_input("Longitude (°, east is +)", -180.0, 180.0, 0.0, 0.1, key="lon")
    site = (round(lat, 2), round(lon, 2), 0.0) if use_site else None
    if not site and row["miss_ld"] < 1:
        st.caption("This pass is close enough that where you stand on Earth changes where it "
                   "appears in the sky by a lot. Add your location for positions you can use.")
    ca = row["approach_utc"].floor("30min")
    try:
        eph = load_ephemeris(obj.get("spkid") or des, (ca - pd.Timedelta(days=3)).to_pydatetime(),
                             (ca + pd.Timedelta(days=3)).to_pydatetime(), site)
    except Exception as e:
        st.warning(f"Could not get a sky position from JPL Horizons. {e}")
        return
    if eph.empty or eph["mag"].isna().all():
        st.write("JPL Horizons has no brightness prediction for this object.")
        return
    best = visibility.summary(eph, with_site=site is not None)
    eph["when"], tz_label = shown_times(eph["time_utc"], eph["time_utc"] + pd.Timedelta(seconds=69.184))
    where = "from your location" if site else "from Earth"
    if best is None:
        st.write(f"In the 3 days either side of this pass, it is never well placed {where}. It "
                 "is either too close to the Sun in the sky" + (", below the horizon, or up only "
                 "in daylight." if site else "."))
    else:
        b = best["best"]
        b_when = eph.loc[eph["time_utc"] == b["time_utc"], "when"].iloc[0]
        st.write(
            f"At its brightest while observable {where}, it reaches about magnitude "
            f"**{b['mag']:.1f}** on {b_when:%Y-%m-%d %H:%M} ({tz_label}). **{best['equipment']}** "
            f"It will be {b['elongation_deg']:.0f}° from the Sun in the "
            f"sky, near right ascension {ra_hms(b['ra_deg'])} and declination {b['dec_deg']:+.1f}°, "
            f"moving {b['rate_arcsec_min']:,.0f} arcseconds per minute"
            + (f", {b['alt_deg']:.0f}° above your horizon." if site else ".")
            + f" It is observable for about {best['hours']:.0f} hours in this 6 day window.")
        if b["rate_arcsec_min"] > 60:
            st.caption("That is fast. It crosses more than a full Moon's width every half hour, "
                       "so it needs a wide field and short exposures.")
    obs = visibility.observable(eph, site is not None)
    eph["observable"] = eph["time_utc"].isin(obs["time_utc"]).map({True: "Observable", False: "Not observable"})
    fig = px.scatter(eph, x="when", y="mag", color="observable",
                     color_discrete_map={"Observable": "#2ca02c", "Not observable": "#c7c7c7"},
                     labels={"when": tz_label, "mag": "Predicted magnitude (lower is brighter)", "observable": ""})
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=320, margin=dict(t=20, b=10), legend=dict(orientation="h", y=-0.25))
    st.plotly_chart(fig, width="stretch")
    st.caption("Predicted brightness from JPL Horizons. Real asteroids often differ by half a "
               f"magnitude or more. Observable means at least {visibility.MIN_ELONGATION}° from "
               "the Sun in the sky" + (f", {visibility.MIN_ALTITUDE}° above your horizon and the "
               "Sun down." if site else ". Add your location to check your horizon and darkness."))


# ============================================================================
# Passes near the Moon
# ============================================================================
def moon_view(start, end):
    try:
        cad, fetched_at = load_passes(start, end, body="Moon")
    except Exception as e:
        st.error(f"Could not load JPL's list of passes near the Moon. {e}")
        return
    hazardous = optional(load_hazardous, "JPL's hazardous asteroid list")
    df = jpl.build(cad, None, None, hazardous, optional(load_albedo, "measured albedos"),
                   optional(load_orbit_info, "JPL's orbit quality list"))
    df = apply_filters(df, use_distance=False)
    st.caption("Passes within 0.01 AU (about 1.5 million km) of the Moon's center, the range JPL "
               "keeps for the Moon. The Moon's radius is 1,737 km. Filters for hazard, size and "
               "name apply here too.")
    if df.empty:
        st.info("No passes near the Moon match in this date range.")
        footer(fetched_at)
        return
    df = decorate(df).sort_values("approach_utc")
    c = st.columns(3)
    c[0].metric("Passes near the Moon", f"{len(df):,}")
    closest = df.loc[df["miss_km"].idxmin()]
    c[1].metric("Closest", f"{closest['miss_km']:,.0f} km")
    c[1].caption(f"{closest['name']}, from the Moon's center")
    c[2].metric("Largest", f"{df['size_best_m'].max():,.0f} m" if df["size_best_m"].notna().any() else "unknown")
    fig = px.scatter(df, x="when", y="miss_km", size=df["size_best_m"].fillna(df["size_best_m"].min()),
                     size_max=25, color="hazard_label", color_discrete_map=HAZARD_COLORS,
                     hover_name="name", hover_data={"size_best_m": ":,.0f", "speed_kms": ":.1f"},
                     labels={"when": f"Closest approach to the Moon ({df.attrs['tz_label']})",
                             "miss_km": "Distance from the Moon's center (km)", "hazard_label": "",
                             "size_best_m": "Diameter (m)", "speed_kms": "Speed (km/s)"})
    fig.update_yaxes(range=[0, jpl.MOON_MAX_DIST_AU * jpl.AU_KM * 1.05])   # 0 to the 0.01 AU JPL keeps
    fig.update_layout(height=420, margin=dict(t=20, b=10), legend=dict(orientation="h", y=-0.2, title_text=""))
    st.plotly_chart(fig, width="stretch")
    pass_table(df, ["name", "kind", "miss_km", "time_sigma", "speed_kms", "size_best_m", "size_source",
                    "hazardous", "orbit_quality", "found", "jpl_url"], df.attrs["tz_label"], key="moon_table")
    download(df, fetched_at, f"moon_passes_{start}_{end}",
             "Distances are from the Moon's center. miss_ld uses 384,400 km only as a scale.")
    look_up_picker(df, "moon_pick")
    footer(fetched_at)


# ============================================================================
# Main
# ============================================================================
if view == "object":
    object_view()
    footer()
    st.stop()

if not ok_dates:
    st.info("Pick an end date to load data.")
    st.stop()
start, end = picked
if days > MAX_DAYS:
    st.warning(f"Please pick a range of {MAX_DAYS} days or less.")
    st.stop()

if view == "moon":
    moon_view(start, end)
    st.stop()

try:
    cad, fetched_at = load_passes(start, end)
except Exception as e:
    # No fallback to NeoWs on purpose: it misses most of the closest passes, so showing it
    # alone would quietly give a misleading picture.
    st.error(f"Could not load JPL's close approach list, so there is nothing reliable to show. {e}")
    st.stop()

sentry = optional(load_sentry, "JPL's impact risk list")
removed = optional(load_removed, "JPL's list of objects removed from the risk list") if sentry is not None else None
hazardous = optional(load_hazardous, "JPL's hazardous asteroid list")
albedo = optional(load_albedo, "measured albedos")
orbit_info = optional(load_orbit_info, "JPL's orbit quality list")
df = jpl.build(cad, sentry, removed, hazardous, albedo, orbit_info)

# cross-check with NeoWs; the app works without it (no key, NeoWs down, or turned off)
report, cross_warnings, neows_error, window = None, [], "", None
try:
    checked, report, cross_warnings, window = load_daily_check(today)
    df = df.merge(checked, on=["des", "approach_time"], how="left")
    inside = df["approach_time"].dt.date.between(*window)
    df["in_neows"] = df["in_neows"].where(inside, None)
except Exception as e:
    df["in_neows"] = None
    neows_error = str(e)

df = apply_filters(df)
if df.empty:
    st.info("No asteroids match these filters. Try a wider date range or turn a filter off.")
    footer(fetched_at)
    st.stop()
df = decorate(df)
tz_label = df.attrs["tz_label"]

# ---- the one line answer --------------------------------------------------
def describe(row):
    dist = moon_times(row["miss_ld"])
    size = (f", {jpl.size_comparison(row['size_best_m'])}" if np.isfinite(row["size_best_m"]) else "")
    return f"**{row['name']}** {row['countdown']}, {dist}{size}"


if view == "next":
    now = pd.Timestamp.now(tz="UTC")
    upcoming = df[df["approach_utc"] >= now].sort_values("approach_utc")
    if not upcoming.empty:
        st.markdown("### Next up: " + describe(upcoming.iloc[0]) + ".")
        nearest = upcoming.loc[upcoming["miss_ld"].idxmin()]
        if nearest.name != upcoming.index[0]:
            st.markdown("Closest still to come: " + describe(nearest) + ".")

# ---- summary numbers -------------------------------------------------------
with st.container(key="summary"):
    c1, c2, c3, c4 = st.columns(4)
c1.metric("Passes", f"{len(df):,}")
c2.metric("Closer than the Moon", f"{int((df['miss_ld'] < 1).sum()):,}")
closest = df.loc[df["miss_ld"].idxmin()]
c3.metric("Closest", f"{closest['miss_km'] / 1e6:.2f}M km" if closest["miss_km"] >= 1e6
          else f"{closest['miss_km']:,.0f} km", help="From Earth's center. M means million.")
c3.caption(f"{closest['name']}, {moon_times(closest['miss_ld'])}")
if df["size_best_m"].notna().any():
    biggest = df.loc[df["size_best_m"].idxmax()]
    c4.metric("Largest", f"{biggest['size_best_m']:,.0f} m")
    c4.caption(f"{biggest['name']}, {'measured' if biggest['size_measured'] else 'estimated'}")

# hazard and impact risk counts, always with what they mean
risk = []
if hazardous is None:
    risk.append("the potentially hazardous count is unknown because that JPL list didn't load")
else:
    n = int(df["hazardous"].sum())
    risk.append(f"{n} {'is' if n == 1 else 'are'} on JPL's potentially hazardous list, a label for "
                "large asteroids whose orbits come near Earth's, not a prediction of impact")
if sentry is None:
    risk.append("the impact risk count is unknown because that JPL list didn't load")
else:
    on_list = df[df["on_sentry_list"]]
    n = len(on_list)
    if n:
        top = int(on_list["torino_max"].max()) if on_list["torino_max"].notna().any() else None
        torino = (", all rated 0 on the Torino scale, meaning no hazard" if top == 0 else
                  f", with a highest Torino rating of {top}" if top is not None else "")
        risk.append(f"{n} {'is' if n == 1 else 'are'} on JPL's impact risk list, which holds any "
                    f"object with a possible impact not yet ruled out{torino}")
    else:
        risk.append("none are on JPL's impact risk list")
if risk:
    st.caption("Of these, " + ". ".join(risk) + ".")

close = df[df["miss_ld"] < 1]
if not close.empty and close["found_days_before"].notna().any():
    after = int((close["found_days_before"] < 0).sum())
    week = int(close["found_days_before"].between(0, 7).sum())
    st.caption(f"Of the {len(close)} passes closer than the Moon here, {after} were first seen after "
               f"they had already passed and {week} less than a week before. Small asteroids are "
               "faint until they are very close.")

# ---- coming up -------------------------------------------------------------
if view == "next":
    now = pd.Timestamp.now(tz="UTC")
    upcoming = df[df["approach_utc"] >= now].sort_values("approach_utc")
    st.subheader("Coming up next")
    if upcoming.empty:
        st.info("Every pass in this date range has already happened. Pick dates from today on "
                "to see what's coming.")
    else:
        st.caption(f"Soonest first. Times are {tz_label}.")
        for _, r in upcoming.head(8).iterrows():
            size = (f"about {r['size_best_m']:,.0f} m, {jpl.size_comparison(r['size_best_m']).replace('about ', '')}"
                    if np.isfinite(r["size_best_m"]) else r["kind"].lower())
            flags = (" · potentially hazardous" if r["hazardous"] else "") + \
                    (" · on the impact risk list" if r["on_sentry_list"] else "")
            st.markdown(f"**{r['countdown']}** · {r['when']:%b %d, %H:%M} · **{r['name']}**  \n"
                        f"{moon_times(r['miss_ld'])[0].upper() + moon_times(r['miss_ld'])[1:]} ({km_text(r['miss_km'])}) · {size}{flags}")
        if len(upcoming) > 8:
            st.caption(f"And {len(upcoming) - 8} more. All of them are in the table below.")
        look_up_picker(upcoming, "next_pick")
        with st.expander("Every column, as a table"):
            pass_table(upcoming, ["countdown", "name", "kind", "miss_ld", "miss_km", "size_best_m",
                                  "size_source", "speed_kms", "hazardous", "sentry_status",
                                  "orbit_quality", "found", "time_sigma"], tz_label, key="next_table")

# ---- charts ----------------------------------------------------------------
elif view == "charts":
    st.subheader("Miss distance vs size")
    st.caption(
        "Most of these asteroids have never been measured. For those, size is estimated from "
        "brightness, which depends on how reflective the surface is (albedo). The bar runs from a "
        "dark surface (albedo 0.05, larger) to a bright one (albedo 0.25, smaller). Diamonds are "
        "asteroids with a measured size from JPL, with the measurement's own error bar where one "
        "is published. Both axes are log scale."
        + (" Comets are left out, because their brightness comes mostly from gas and dust and "
           "doesn't give a size." if (df["kind"] == "Comet").any() else "")
    )
    sized = df[df["size_best_m"].notna()]
    est = sized["size_source"] == ESTIMATED
    sigma = sized["diameter_sigma_m"].astype(float).fillna(0)
    fig = px.scatter(
        sized, x="miss_ld", y="size_best_m",
        color="hazard_label", color_discrete_map=HAZARD_COLORS,
        symbol="size_source", symbol_map={ESTIMATED: "circle", MEASURED: "diamond"},
        error_y=np.where(est, sized["diameter_max_m"] - sized["size_best_m"], sigma),
        error_y_minus=np.where(est, sized["size_best_m"] - sized["diameter_min_m"], sigma),
        hover_name="name",
        hover_data={"when": "|%Y-%m-%d %H:%M", "time_sigma": True, "miss_km": ":,.0f",
                    "miss_min_ld": ":.3f", "miss_max_ld": ":.3f", "speed_kms": ":.1f",
                    "diameter_min_m": ":,.0f", "diameter_max_m": ":,.0f",
                    "diameter_measured_m": ":,.0f", "impact_odds": True, "orbit_quality": True,
                    "miss_ld": ":.3f", "size_best_m": False, "hazard_label": False, "size_source": True},
        labels={"miss_ld": "Distance (× Moon's distance)", "size_best_m": "Diameter (m)",
                "hazard_label": "", "size_source": "Size", "when": f"Closest approach ({tz_label})",
                "time_sigma": "Timing uncertainty", "miss_km": "Miss distance (km)",
                "miss_min_ld": "Could be as close as (× Moon's)", "miss_max_ld": "Or as far as (× Moon's)",
                "speed_kms": "Speed relative to Earth (km/s)", "orbit_quality": "Orbit quality",
                "diameter_min_m": "Estimate, min (m)", "diameter_max_m": "Estimate, max (m)",
                "diameter_measured_m": "Measured (m)", "impact_odds": "Impact odds"},
        log_x=True, log_y=True,
    )
    fig.update_traces(marker=dict(size=9))
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(dtick=1)
    # Plotly places line labels wrongly on log axes, so draw the line and label separately.
    # On a log axis, annotation positions are log10 of the value (log10(1) = 0).
    fig.add_vline(x=1, line_dash="dot")
    fig.add_annotation(x=0, xref="x", y=1, yref="paper", text="Moon's distance",
                       showarrow=False, xanchor="left", yanchor="top", xshift=4)
    fig.update_layout(height=560, legend=dict(orientation="h", yanchor="top", y=-0.18, title_text=""),
                      margin=dict(t=20, b=10))
    st.plotly_chart(fig, width="stretch")

    measured = df[df["size_measured"]]
    if not measured.empty:
        outside = ((measured["diameter_measured_m"] < measured["diameter_min_m"]) |
                   (measured["diameter_measured_m"] > measured["diameter_max_m"]))
        n_out, n = int(outside.sum()), len(measured)
        summary = (f"The one measured asteroid here {'falls outside' if n_out else 'is inside'} the estimated range."
                   if n == 1 else f"{n_out} of the {n} measured asteroids here fall outside the estimated range.")
        with st.expander(f"How good are the brightness estimates? {summary}"):
            st.write(
                "The estimate assumes the surface reflects between 5% and 25% of sunlight. Very dark "
                "asteroids come out bigger than the range, very shiny ones smaller. The albedo column "
                "shows the measured value where JPL has one."
            )
            st.dataframe(
                measured[["name", "diameter_min_m", "diameter_max_m", "diameter_measured_m",
                          "diameter_sigma_m", "albedo"]].assign(outside_range=outside.values),
                hide_index=True, width="stretch",
                column_config={
                    "name": "Name",
                    "diameter_min_m": st.column_config.NumberColumn("Estimate, min (m)", format="%.0f"),
                    "diameter_max_m": st.column_config.NumberColumn("Estimate, max (m)", format="%.0f"),
                    "diameter_measured_m": st.column_config.NumberColumn("Measured (m)", format="%.0f"),
                    "diameter_sigma_m": st.column_config.NumberColumn("± (m)", format="%.0f"),
                    "albedo": st.column_config.NumberColumn("Albedo", format="%.3f"),
                    "outside_range": st.column_config.CheckboxColumn("Outside estimate"),
                },
            )

    st.subheader("When they pass")
    st.caption(f"Time of closest approach, in {tz_label}. Dot size shows diameter. Lower means "
               "closer. Distances are from Earth's center.")
    fig2 = px.scatter(
        df, x="when", y="miss_ld", size=df["size_best_m"].fillna(df["size_best_m"].min()), size_max=30,
        color="hazard_label", color_discrete_map=HAZARD_COLORS,
        hover_name="name",
        hover_data={"when": "|%Y-%m-%d %H:%M", "time_sigma": True, "miss_ld": ":.3f",
                    "size_best_m": ":,.0f", "speed_kms": ":.1f", "hazard_label": False},
        labels={"when": f"Closest approach ({tz_label})", "miss_ld": "Distance (× Moon's distance)",
                "time_sigma": "Timing uncertainty", "size_best_m": "Diameter (m)",
                "speed_kms": "Speed relative to Earth (km/s)", "hazard_label": ""},
        log_y=True,
    )
    fig2.update_yaxes(dtick=1)
    fig2.add_hline(y=1, line_dash="dot")
    fig2.add_annotation(y=0, yref="y", x=1, xref="paper", text="Moon's distance",
                        showarrow=False, xanchor="right", yanchor="bottom")
    fig2.update_layout(height=460, legend=dict(orientation="h", yanchor="top", y=-0.2, title_text=""),
                       margin=dict(t=20, b=10))
    st.plotly_chart(fig2, width="stretch")

# ---- full table --------------------------------------------------------------
elif view == "table":
    st.subheader("All passes, largest first")
    st.caption("Click a column header to sort by it.")
    pass_table(df, ["name", "kind", "time_sigma", "miss_ld", "miss_min_ld", "miss_max_ld", "miss_km",
                    "speed_kms", "speed_inf_kms", "size_best_m", "size_source", "diameter_min_m",
                    "diameter_max_m", "hazardous", "sentry_status", "impact_odds", "if_it_hit", "torino_max",
                    "palermo_cum", "orbit_quality", "found", "data_arc_days", "in_neows", "jpl_url"],
               tz_label, key="all_table")
    download(df, fetched_at, f"close_approaches_{start}_{end}",
             "Distances from Earth's center. 3-sigma ranges from JPL. Estimated sizes assume albedo 0.05 to 0.25.")
    look_up_picker(df, "all_pick")

# ---- cross-check -------------------------------------------------------------
elif view == "check":
    st.subheader("Cross-check with NASA's NeoWs feed")
    if report is None:
        st.write("Today's cross-check could not run, so nothing is compared here. Everything in "
                 f"the other views comes from JPL and is unaffected. ({neows_error})")
    else:
        for w in cross_warnings:
            st.warning(w)
        st.caption(f"Runs once a day for every visitor, over the eight weeks from {window[0]} to "
                   f"{window[1]}. It doesn't follow the date range in the sidebar.")
        lines = [
            f"NeoWs lists {report['jpl_in_neows']:,} of the {report['jpl_passes']:,} passes JPL has in "
            "this window.",
        ]
        if report["under_1ld"]:
            lines.append(
                f"Of the {report['under_1ld']} passes closer than the Moon, NeoWs has "
                f"{report['under_1ld_in_neows']}. Most close passes are small asteroids found days "
                "before or after they pass, and NeoWs adds new discoveries later than JPL.")
        if report["time_off_30min"]:
            lines.append(
                f"Where both list a pass, NeoWs's time is more than 30 minutes off for "
                f"{report['time_off_30min']} of them (worst {report['time_off_max_min'] / 60:.1f} hours), "
                "most likely because it is using an older orbit.")
        if report["duplicates_removed"]:
            lines.append(f"NeoWs listed {report['duplicates_removed']} pass(es) twice, under an "
                         "asteroid's old name and its newer number.")
        if report["matched_after_rename"]:
            lines.append(f"{report['matched_after_rename']} NeoWs pass(es) use a designation JPL has "
                         "since merged into another, and were matched by asking JPL for the current name.")
        if report["hazard_differs"]:
            lines.append(f"NeoWs and JPL disagree on the hazardous flag for {report['hazard_differs']} "
                         "asteroid(s). This app uses JPL's current list.")
        if report["neows_not_in_jpl"] == 0:
            lines.append("Every NeoWs pass inside 0.2 AU was found in JPL's list.")
        st.write(" ".join(lines))

footer(fetched_at)
