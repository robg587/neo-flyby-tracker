"""How many of the year's closest passes were spotted only after they went by."""
from datetime import timedelta

import numpy as np
import plotly.express as px
import streamlit as st

import jpl
from ui.core import (load_orbit_info, load_passes, optional,
                     pass_table, shown_times)

BUCKETS = ["After it passed", "The same day", "1 to 7 days before", "8 to 30 days before",
           "More than a month before"]


def bucket(days):
    if not np.isfinite(days):
        return None
    if days < 0:
        return BUCKETS[0]
    if days == 0:
        return BUCKETS[1]
    if days <= 7:
        return BUCKETS[2]
    if days <= 30:
        return BUCKETS[3]
    return BUCKETS[4]


def late_section(today):
    """On the "Are we safe?" page: how many of the year's closest passes were found late."""
    start, end = today - timedelta(days=365), today - timedelta(days=1)
    try:
        cad, fetched_at = load_passes(start, end)
    except Exception as e:
        st.error(f"Could not load JPL's close approach list. {e}")
        return
    orbit_info = optional(load_orbit_info, "JPL's list of when each object was first seen")
    if orbit_info is None:
        return
    df = jpl.build(cad, orbit_info=orbit_info)
    df = df[(df["miss_ld"] < 1) & df["found_days_before"].notna()].copy()
    if df.empty:
        st.info("JPL lists no passes closer than the Moon in the last year.")
        return
    df["found_when"] = df["found_days_before"].map(bucket)
    counts = df["found_when"].value_counts().reindex(BUCKETS, fill_value=0)
    n, after, same = len(df), int(counts[BUCKETS[0]]), int(counts[BUCKETS[1]])
    week = int(counts[BUCKETS[2]])
    st.markdown(
        f"**{after} of the {n} asteroids that passed closer than the Moon in the last year "
        f"were first seen after they had already gone by.**")
    st.write(
        f"Another {same} were first seen the same day, and {week} less than a week ahead. Only "
        f"{n - after - same - week} were known more than a week before. Most of these are small, "
        "a few meters to a few tens of meters, and too faint to spot until they are very close. "
        "None of them was a danger, but it shows how short the warning can be. First seen means the "
        "earliest image JPL uses, which can be an old archive image found after the discovery, so the "
        "real number found after passing is probably a little higher.")

    chart = counts.rename_axis("found_when").reset_index(name="asteroids")
    fig = px.bar(chart, x="found_when", y="asteroids", text="asteroids",
                 labels={"found_when": "First seen", "asteroids": "Asteroids"},
                 color_discrete_sequence=["#0072B2"])
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_layout(height=380, margin=dict(t=30, b=10))
    st.plotly_chart(fig, width="stretch")
    st.caption(
        f"Chart summary: of {n} passes closer than the Moon from {start} to {end}, "
        + ", ".join(f"{int(counts[b])} {b.lower()}" for b in BUCKETS) + ". "
        "First seen is the earliest observation JPL uses, counted in whole days, so a few that "
        "show as the same day were really found hours after.")

    df["when"], tz_label = shown_times(df["approach_utc"], df["approach_time"])
    late = df[df["found_days_before"] < 0].sort_values("approach_utc", ascending=False)
    if not late.empty:
        with st.expander("The ones spotted after they passed, most recent first"):
            pass_table(late, ["name", "miss_ld", "miss_km", "size_best_m", "found"], tz_label, key="late_table")
    st.caption(f"Data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC from JPL.")
