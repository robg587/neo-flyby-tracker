"""Streamlit dashboard for asteroids passing Earth. Run with: streamlit run app.py"""
import logging
from datetime import datetime, timedelta, timezone

import numpy as np
import plotly.express as px
import streamlit as st

import crosscheck
import jpl
import neo

logging.basicConfig(level=logging.INFO)

HAZARD_COLORS = {"Potentially hazardous": "#d62728", "Not hazardous": "#1f77b4"}
MEASURED = "Measured (JPL database)"
ESTIMATED = "Estimated from brightness"
MAX_DAYS = 62

st.set_page_config(page_title="Asteroid Tracker", page_icon="☄️", layout="wide")
st.title("☄️ Near Earth Asteroid Tracker")
st.caption(
    "Every known asteroid passing within 0.2 AU of Earth (about 78 lunar distances), from JPL's "
    "close approach database, cross-checked against NASA's NeoWs feed."
)


# Each source is cached on its own. Streamlit never caches a call that raised, so a brief
# outage is retried on the next page load instead of sticking around.
@st.cache_data(ttl=3600, show_spinner="Asking JPL for close approaches...")
def load_passes(start, end):
    return jpl.fetch_close_approaches(start, end), datetime.now(timezone.utc)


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


@st.cache_data(ttl=3600, show_spinner="Cross-checking with NASA's NeoWs feed...")
def load_neows(start, end):
    return neo.fetch_range(start, end)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def resolve(names):
    return jpl.current_designations(list(names))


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


with st.sidebar:
    st.header("Filters")
    today = neo.today_utc()
    picked = st.date_input("Date range", (today, today + timedelta(days=6)))
    hazardous_only = st.toggle("Only potentially hazardous", value=False)
    sentry_only = st.toggle("Only on JPL's impact risk list", value=False)

    st.markdown(
        "**Potentially hazardous.** A rule, not a risk estimate. It applies to asteroids that are "
        "fairly large (absolute magnitude 22 or brighter, roughly 140 m or more) and whose orbit "
        "comes within about 7.5 million km of Earth's orbit. This app uses JPL's current list."
    )
    st.markdown(
        "**JPL's impact risk list (Sentry).** JPL's Sentry system checks every known near Earth "
        "asteroid for possible impacts over the next 100 or so years. An object stays on the "
        "list until new observations rule its impacts out. The **Torino scale** (0 to 10) "
        "is the public facing rating, where 0 means no meaningful risk. The **Palermo scale** "
        "compares the risk to the normal background rate. Below -2 means no likely consequences, "
        "and -2 to 0 means it merits careful monitoring."
    )
    st.markdown(
        "**Uncertainty.** Newly found asteroids have short observation records, so their exact "
        "distance and timing are less certain. Ranges shown are JPL's 3-sigma values."
    )

if not isinstance(picked, tuple) or len(picked) != 2:
    st.info("Pick an end date to load data.")
    st.stop()
start, end = picked
if (end - start).days >= MAX_DAYS:
    st.warning(f"Please pick a range shorter than {MAX_DAYS} days.")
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
df = jpl.build(cad, sentry, removed, hazardous, albedo)

# cross-check with NeoWs; the app works without it (no key, or NeoWs down)
report, cross_warnings, neows_error = None, [], ""
try:
    neows = load_neows(start, end)
    df, report, cross_warnings = crosscheck.compare(df, neows, resolve=lambda n: resolve(tuple(n)))
except Exception as e:
    df["in_neows"] = None
    neows_error = str(e)
for w in cross_warnings:
    st.warning(w)

if hazardous_only:
    df = df[df["hazardous"]]
if sentry_only:
    df = df[df["on_sentry_list"]]
if df.empty:
    st.info("No asteroids match these filters. Try a wider date range or turn a filter off.")
    st.stop()

df = df.copy()
df["hazard_label"] = df["hazardous"].map({True: "Potentially hazardous", False: "Not hazardous"})
df["size_source"] = np.where(df["size_measured"], MEASURED, ESTIMATED)
df["impact_odds"] = df["impact_prob"].map(one_in)

# ---- summary numbers -------------------------------------------------------
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Passes", f"{len(df):,}")
c2.metric("Closer than the Moon", f"{int((df['miss_ld'] < 1).sum()):,}")
c3.metric("Potentially hazardous", f"{int(df['hazardous'].sum()):,}" if hazardous is not None else "unknown")
c4.metric("On impact risk list", f"{int(df['on_sentry_list'].sum()):,}" if sentry is not None else "unknown")
closest = df.loc[df["miss_ld"].idxmin()]
c5.metric("Closest pass", f"{closest['miss_ld']:.2f} LD", help="Lunar distances. 1 LD is 384,400 km.")
c5.caption(f"{closest['name']}, {closest['miss_km']:,.0f} km from Earth's center")
biggest = df.loc[df["size_best_m"].idxmax()]
c6.metric("Largest", f"{biggest['size_best_m']:,.0f} m")
c6.caption(f"{biggest['name']}, {'measured' if biggest['size_measured'] else 'middle of estimate'}")

# ---- chart 1: distance vs size ---------------------------------------------
st.subheader("Miss distance vs size")
st.caption(
    "Most of these asteroids have never been measured. For those, size is estimated from "
    "brightness, which depends on how reflective the surface is (albedo). The bar runs from a "
    "dark surface (albedo 0.05, larger) to a bright one (albedo 0.25, smaller). Diamonds are "
    "asteroids with a measured size from JPL, with the measurement's own error bar where one "
    "is published. Both axes are log scale."
)
est = df["size_source"] == ESTIMATED
sigma = df["diameter_sigma_m"].astype(float).fillna(0)
fig = px.scatter(
    df, x="miss_ld", y="size_best_m",
    color="hazard_label", color_discrete_map=HAZARD_COLORS,
    symbol="size_source", symbol_map={ESTIMATED: "circle", MEASURED: "diamond"},
    error_y=np.where(est, df["diameter_max_m"] - df["size_best_m"], sigma),
    error_y_minus=np.where(est, df["size_best_m"] - df["diameter_min_m"], sigma),
    hover_name="name",
    hover_data={"approach_time": "|%Y-%m-%d %H:%M TDB", "time_sigma": True, "miss_km": ":,.0f",
                "miss_min_ld": ":.3f", "miss_max_ld": ":.3f", "speed_kms": ":.1f",
                "diameter_min_m": ":,.0f", "diameter_max_m": ":,.0f",
                "diameter_measured_m": ":,.0f", "impact_odds": True,
                "miss_ld": ":.3f", "size_best_m": False, "hazard_label": False, "size_source": True},
    labels={"miss_ld": "Miss distance (lunar distances)", "size_best_m": "Diameter (m)",
            "hazard_label": "", "size_source": "Size", "approach_time": "Closest approach",
            "time_sigma": "Time uncertainty (3σ)", "miss_km": "Miss distance (km)",
            "miss_min_ld": "Distance, 3σ low (LD)", "miss_max_ld": "Distance, 3σ high (LD)",
            "speed_kms": "Speed relative to Earth (km/s)",
            "diameter_min_m": "Estimate, min (m)", "diameter_max_m": "Estimate, max (m)",
            "diameter_measured_m": "Measured (m)", "impact_odds": "Impact odds (Sentry)"},
    log_x=True, log_y=True,
)
fig.update_traces(marker=dict(size=9))
# Plotly places line labels wrongly on log axes, so draw the line and label separately.
# On a log axis, annotation positions are log10 of the value (log10(1) = 0).
fig.add_vline(x=1, line_dash="dot")
fig.add_annotation(x=0, xref="x", y=1, yref="paper", text="Moon's distance",
                   showarrow=False, xanchor="left", yanchor="top", xshift=4)
fig.update_layout(height=560, legend=dict(orientation="h", yanchor="top", y=-0.18, title_text=""),
                  margin=dict(t=20, b=10))
st.plotly_chart(fig, width="stretch")

# ---- how good are the brightness estimates? --------------------------------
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

# ---- chart 2: timeline -----------------------------------------------------
st.subheader("When they pass")
st.caption(
    "Time of closest approach. Times are in TDB, the time scale JPL uses, which runs about a "
    "minute ahead of UTC. Dot size shows diameter. Lower means closer. Distances are from Earth's center."
)
fig2 = px.scatter(
    df, x="approach_time", y="miss_ld", size="size_best_m", size_max=30,
    color="hazard_label", color_discrete_map=HAZARD_COLORS,
    hover_name="name",
    hover_data={"approach_time": "|%Y-%m-%d %H:%M TDB", "time_sigma": True, "miss_ld": ":.3f",
                "size_best_m": ":,.0f", "speed_kms": ":.1f", "hazard_label": False},
    labels={"approach_time": "Closest approach (TDB)", "miss_ld": "Miss distance (lunar distances)",
            "time_sigma": "Time uncertainty (3σ)", "size_best_m": "Diameter (m)",
            "speed_kms": "Speed relative to Earth (km/s)", "hazard_label": ""},
    log_y=True,
)
fig2.add_hline(y=1, line_dash="dot")
fig2.add_annotation(y=0, yref="y", x=1, xref="paper", text="Moon's distance",
                    showarrow=False, xanchor="right", yanchor="bottom")
fig2.update_layout(height=460, legend=dict(orientation="h", yanchor="top", y=-0.2, title_text=""),
                   margin=dict(t=20, b=10))
st.plotly_chart(fig2, width="stretch")

# ---- full table ------------------------------------------------------------
st.subheader("All passes, largest first")
table = df[["name", "approach_time", "time_sigma", "miss_ld", "miss_min_ld", "miss_max_ld", "miss_km",
            "speed_kms", "size_best_m", "size_source", "diameter_min_m", "diameter_max_m",
            "hazardous", "sentry_status", "impact_odds", "torino_max", "palermo_cum",
            "in_neows", "jpl_url"]].copy()
table["approach_time"] = table["approach_time"].dt.tz_localize(None)
table["miss_km"] = table["miss_km"].round().astype(int)
st.dataframe(
    table, hide_index=True, width="stretch",
    column_config={
        "name": "Name",
        "approach_time": st.column_config.DatetimeColumn("Closest approach (TDB)", format="YYYY-MM-DD HH:mm"),
        "time_sigma": "Time ± (3σ)",
        "miss_ld": st.column_config.NumberColumn("Distance (lunar distances)", format="%.3f"),
        "miss_min_ld": st.column_config.NumberColumn("3σ low (LD)", format="%.3f"),
        "miss_max_ld": st.column_config.NumberColumn("3σ high (LD)", format="%.3f"),
        "miss_km": st.column_config.NumberColumn("Distance (km)", format="localized"),
        "speed_kms": st.column_config.NumberColumn("Speed (km/s)", format="%.1f"),
        "size_best_m": st.column_config.NumberColumn("Diameter (m)", format="%.0f"),
        "size_source": "Size source",
        "diameter_min_m": st.column_config.NumberColumn("Estimate, min (m)", format="%.0f"),
        "diameter_max_m": st.column_config.NumberColumn("Estimate, max (m)", format="%.0f"),
        "hazardous": st.column_config.CheckboxColumn("Potentially hazardous"),
        "sentry_status": "Sentry list",
        "impact_odds": "Impact odds (Sentry)",
        "torino_max": st.column_config.NumberColumn("Torino", format="%d"),
        "palermo_cum": st.column_config.NumberColumn("Palermo", format="%.2f"),
        "in_neows": st.column_config.CheckboxColumn("In NASA NeoWs"),
        "jpl_url": st.column_config.LinkColumn("JPL page", display_text="open"),
    },
)

# ---- cross-check -----------------------------------------------------------
st.subheader("Cross-check with NASA's NeoWs feed")
if report is None:
    st.write(
        "NASA's NeoWs feed could not be loaded, so the cross-check was skipped. Everything above "
        f"comes from JPL and is unaffected. ({neows_error})"
    )
else:
    lines = [
        f"NeoWs lists {report['jpl_in_neows']:,} of the {report['jpl_passes']:,} passes JPL has in "
        "this window, before filters.",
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

st.caption(
    f"JPL close approach data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC. Sources are JPL's close "
    "approach database, Sentry and Small-Body Database (ssd-api.jpl.nasa.gov) and NASA NeoWs "
    "(api.nasa.gov). Impact odds are JPL's cumulative probability over all possible impact dates. "
    "Distances are measured from Earth's center. One lunar distance is 384,400 km. Distance and "
    "time ranges are JPL's 3-sigma values."
)
