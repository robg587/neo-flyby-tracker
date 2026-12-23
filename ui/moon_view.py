"""Passes near the Moon."""

import plotly.express as px
import streamlit as st

import jpl

from ui.core import (
    HAZARD_COLORS, apply_filters, decorate, filter_bar, download, footer, load_albedo, load_hazardous,
    dist_ticks, dist_unit, km_text, load_orbit_info, load_passes, optional, pass_table
)


def moon_view(start, end):
    try:
        cad, fetched_at = load_passes(start, end, body="Moon")
    except Exception as e:
        st.error(f"Could not load JPL's list of passes near the Moon. {e}")
        return
    hazardous = optional(load_hazardous, "JPL's hazardous asteroid list")
    df = jpl.build(cad, None, None, hazardous, optional(load_albedo, "measured albedos"),
                   optional(load_orbit_info, "JPL's orbit quality list"))
    filter_bar(note_dist=False)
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
                             "miss_km": f"Distance from the Moon's center ({dist_unit()})", "hazard_label": "",
                             "size_best_m": "Diameter (m)", "speed_kms": "Speed (km/s)"})
    top = jpl.MOON_MAX_DIST_AU * jpl.AU_KM * 1.05      # 0 to the 0.01 AU JPL keeps
    vals, text = dist_ticks(top)
    fig.update_yaxes(range=[0, top], tickvals=vals, ticktext=text)
    fig.update_layout(height=420, margin=dict(t=20, b=10), legend=dict(orientation="h", y=-0.2, title_text=""))
    st.plotly_chart(fig, width="stretch")
    st.caption(f"Chart summary: {len(df)} passes near the Moon. The closest is {closest['name']} at "
               f"{km_text(closest['miss_km'])} from the Moon's center.")
    pass_table(df, ["name", "kind", "miss_km", "time_sigma", "speed_kms", "size_best_m", "size_source",
                    "hazardous", "orbit_quality", "found", "jpl_url"], df.attrs["tz_label"], key="moon_table",
               basic=["name", "miss_km", "size_best_m", "hazardous"])
    download(df, fetched_at, f"moon_passes_{start}_{end}",
             "Distances are from the Moon's center. miss_ld uses 384,400 km only as a scale.")
    footer(fetched_at)

