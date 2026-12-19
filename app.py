"""Streamlit dashboard for near Earth asteroids. Run with: streamlit run app.py"""
from datetime import timedelta

import numpy as np
import plotly.express as px
import streamlit as st

import jpl
import neo

HAZARD_COLORS = {"Potentially hazardous": "#d62728", "Not flagged": "#1f77b4"}
MEASURED = "Measured (JPL database)"
ESTIMATED = "Estimated from brightness"

st.set_page_config(page_title="Asteroid Tracker", page_icon="☄️", layout="wide")
st.title("☄️ Near Earth Asteroid Tracker")
st.caption("Every asteroid passing Earth in your chosen window, from NASA's NeoWs API and JPL.")


# Each source is cached on its own. Streamlit never caches a call that raised,
# so a brief JPL outage is retried on the next page load instead of sticking for an hour.
@st.cache_data(ttl=3600, show_spinner="Asking NASA...")
def load_neows(start, end):
    return neo.fetch_range(start, end)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL for impact risk...")
def load_sentry():
    return jpl.fetch_sentry()


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL which objects left the risk list...")
def load_removed():
    return jpl.fetch_sentry_removed()


@st.cache_data(ttl=24 * 3600, show_spinner="Asking JPL for measured sizes...")
def load_measured():
    return jpl.fetch_measured()


def load(start, end):
    return jpl.enrich(load_neows(start, end), sentry=load_sentry, measured=load_measured,
                      removed=load_removed)


def one_in(p):
    """0.000123 becomes '1 in 8,130'. Easier to read than scientific notation."""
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
        "**Potentially hazardous.** A rule, not a risk estimate. NASA uses it for asteroids "
        "that are fairly large (absolute magnitude 22 or brighter, roughly 140 m or more) and whose "
        "orbit comes within about 7.5 million km of Earth's orbit."
    )
    st.markdown(
        "**JPL's impact risk list (Sentry).** JPL's Sentry system checks every known near Earth "
        "asteroid for possible impacts over the next 100 or so years. An object stays on the "
        "list until new observations rule its impacts out. The **Torino scale** (0 to 10) "
        "is the public facing rating, where 0 means no meaningful risk. The **Palermo scale** "
        "compares the risk to the normal background rate. Below -2 means no likely consequences, "
        "and -2 to 0 means it merits careful monitoring."
    )

if not isinstance(picked, tuple) or len(picked) != 2:
    st.info("Pick an end date to load data.")
    st.stop()
start, end = picked
if (end - start).days > 62:
    st.warning("Please pick a range of two months or less. Each week is one API call.")
    st.stop()

try:
    df, warnings = load(start, end)
except Exception as e:  # show the reason instead of a stack trace
    st.error(f"Could not load data. {e}")
    st.stop()
for w in warnings:
    st.warning(w)

if hazardous_only:
    df = df[df["hazardous"]]
if sentry_only:
    df = df[df["on_sentry_list"]]

if df.empty:
    st.info("No asteroids match these filters. Try a wider date range or turn a filter off.")
    st.stop()

dupes = df.attrs.get("duplicates_removed", 0)
df = df.copy()
df["hazard_label"] = df["hazardous"].map({True: "Potentially hazardous", False: "Not flagged"})
df["size_source"] = np.where(df["size_measured"], MEASURED, ESTIMATED)
df["impact_odds"] = df["impact_prob"].map(one_in)

# ---- summary numbers -------------------------------------------------------
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Close approaches", f"{len(df):,}")
c2.metric("Flagged hazardous", f"{int(df['hazardous'].sum()):,}")
c3.metric("On impact risk list", f"{int(df['on_sentry_list'].sum()):,}")
closest = df.loc[df["lunar_distances"].idxmin()]
c4.metric("Closest pass (lunar distances)", f"{closest['lunar_distances']:.2f}")
c4.caption(f"{closest['name']}, {closest['miss_km']:,.0f} km")
biggest = df.loc[df["size_best_m"].idxmax()]
c5.metric("Largest", f"{biggest['size_best_m']:,.0f} m")
c5.caption(f"{biggest['name']}, {'measured' if biggest['size_measured'] else 'middle of estimate'}")
if dupes:
    st.caption(
        f"NASA's feed listed {dupes} pass{'es' if dupes != 1 else ''} twice, under an asteroid's old "
        "name and its newer number. Each pass is counted once here.")

# ---- chart 1: distance vs size ---------------------------------------------
st.subheader("Miss distance vs size")
st.caption(
    "Most of these asteroids have never been measured. For those, NASA estimates size from "
    "brightness, which depends on how reflective the surface is (albedo). The bar runs from a "
    "dark surface (albedo 0.05, larger) to a bright one (albedo 0.25, smaller). Diamonds are "
    "asteroids with a measured size from JPL, with the measurement's own error bar where one "
    "is published. Both axes are log scale."
)
est = df["size_source"] == ESTIMATED
sigma = df["diameter_sigma_m"].astype(float).fillna(0)
err_plus = np.where(est, df["diameter_max_m"] - df["size_best_m"], sigma)
err_minus = np.where(est, df["size_best_m"] - df["diameter_min_m"], sigma)
fig = px.scatter(
    df, x="lunar_distances", y="size_best_m",
    color="hazard_label", color_discrete_map=HAZARD_COLORS,
    symbol="size_source", symbol_map={ESTIMATED: "circle", MEASURED: "diamond"},
    error_y=err_plus, error_y_minus=err_minus,
    hover_name="name",
    hover_data={"date": "|%Y-%m-%d", "miss_km": ":,.0f", "speed_kms": ":.1f",
                "diameter_min_m": ":,.0f", "diameter_max_m": ":,.0f",
                "diameter_measured_m": ":,.0f", "impact_odds": True,
                "lunar_distances": ":.2f", "size_best_m": False,
                "hazard_label": False, "size_source": True},
    labels={"lunar_distances": "Miss distance (lunar distances)",
            "size_best_m": "Diameter (m)", "hazard_label": "", "size_source": "Size",
            "miss_km": "Miss distance (km)", "speed_kms": "Speed (km/s)",
            "diameter_min_m": "Estimate, min (m)", "diameter_max_m": "Estimate, max (m)",
            "diameter_measured_m": "Measured (m)", "impact_odds": "Impact odds (Sentry)"},
    log_x=True, log_y=True,
)
fig.update_traces(marker=dict(size=9))
# Plotly places line labels wrongly on log axes, so draw the line and label separately.
# On a log axis, annotation positions are given as log10 of the value (log10(1) = 0).
fig.add_vline(x=1, line_dash="dot")
fig.add_annotation(x=0, xref="x", y=1, yref="paper", text="Moon's distance",
                   showarrow=False, xanchor="left", yanchor="top", xshift=4)
# legend under the chart so it never covers data on a narrow phone screen
fig.update_layout(height=560, legend=dict(orientation="h", yanchor="top", y=-0.18, title_text=""),
                  margin=dict(t=20, b=10))
st.plotly_chart(fig, width="stretch")

# ---- how good are the brightness estimates? --------------------------------
measured = df[df["size_measured"]]
if not measured.empty:
    outside = ((measured["diameter_measured_m"] < measured["diameter_min_m"]) |
               (measured["diameter_measured_m"] > measured["diameter_max_m"]))
    with st.expander(f"How good are the brightness estimates? {int(outside.sum())} of the "
                     f"{len(measured)} measured asteroids here fall outside NASA's estimated range."):
        st.write(
            "The estimate assumes the surface reflects between 5% and 25% of sunlight. Very dark "
            "asteroids come out bigger than the range, very shiny ones smaller. The albedo column "
            "shows the measured value."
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
    "Exact time of closest approach. Times are in TDB, the time scale JPL uses, which runs "
    "about a minute ahead of UTC. Dot size shows diameter. Lower means closer."
)
fig2 = px.scatter(
    df, x="approach_time", y="lunar_distances", size="size_best_m", size_max=30,
    color="hazard_label", color_discrete_map=HAZARD_COLORS,
    hover_name="name",
    hover_data={"approach_time": "|%Y-%m-%d %H:%M TDB", "lunar_distances": ":.2f",
                "size_best_m": ":,.0f", "speed_kms": ":.1f", "hazard_label": False},
    labels={"approach_time": "Closest approach (TDB)", "lunar_distances": "Miss distance (lunar distances)",
            "size_best_m": "Diameter (m)", "speed_kms": "Speed (km/s)", "hazard_label": ""},
    log_y=True,
)
fig2.add_hline(y=1, line_dash="dot")
fig2.add_annotation(y=0, yref="y", x=1, xref="paper", text="Moon's distance",
                    showarrow=False, xanchor="right", yanchor="bottom")
fig2.update_layout(height=460, legend=dict(orientation="h", yanchor="top", y=-0.2, title_text=""),
                   margin=dict(t=20, b=10))
st.plotly_chart(fig2, width="stretch")

# ---- full table ------------------------------------------------------------
st.subheader("All approaches, largest first")
table = df[["name", "approach_time", "size_best_m", "size_source", "diameter_min_m", "diameter_max_m",
            "miss_km", "lunar_distances", "speed_kms", "hazardous", "sentry_status", "impact_odds", "torino_max",
            "palermo_cum", "jpl_url"]].copy()
table["approach_time"] = table["approach_time"].dt.tz_localize(None)
table["miss_km"] = table["miss_km"].round().astype(int)
st.dataframe(
    table, hide_index=True, width="stretch",
    column_config={
        "name": "Name",
        "approach_time": st.column_config.DatetimeColumn("Closest approach (TDB)", format="YYYY-MM-DD HH:mm"),
        "size_best_m": st.column_config.NumberColumn("Diameter (m)", format="%.0f"),
        "size_source": "Size source",
        "diameter_min_m": st.column_config.NumberColumn("Estimate, min (m)", format="%.0f"),
        "diameter_max_m": st.column_config.NumberColumn("Estimate, max (m)", format="%.0f"),
        "miss_km": st.column_config.NumberColumn("Miss distance (km)", format="localized"),
        "lunar_distances": st.column_config.NumberColumn("Miss distance (lunar distances)", format="%.2f"),
        "speed_kms": st.column_config.NumberColumn("Speed (km/s)", format="%.1f"),
        "hazardous": st.column_config.CheckboxColumn("Hazardous flag"),
        "sentry_status": "Sentry list",
        "impact_odds": "Impact odds (Sentry)",
        "torino_max": st.column_config.NumberColumn("Torino", format="%d"),
        "palermo_cum": st.column_config.NumberColumn("Palermo", format="%.2f"),
        "jpl_url": st.column_config.LinkColumn("JPL page", display_text="open"),
    },
)

st.caption(
    "Data from NASA NeoWs (api.nasa.gov), JPL Sentry and the JPL Small-Body Database "
    "(ssd-api.jpl.nasa.gov). Impact odds are JPL's cumulative probability over all possible "
    "impact dates. One lunar distance is about 384,400 km."
)
