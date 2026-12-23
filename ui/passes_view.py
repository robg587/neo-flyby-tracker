"""The views built on one date range of passes: This week, and All passes as a table or charts."""
from concurrent.futures import wait

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import jpl

from ui.core import (
    BASIC_COLUMNS, ESTIMATED, FT_PER_M, HAZARD_COLORS, MEASURED, apply_filters, decorate, download,
    filter_bar, footer, go_to, imperial, km_text, load_albedo, load_daily_check, load_hazardous,
    load_orbit_info, load_passes, load_removed, load_sentry, m_text, moon_times, open_object,
    optional, pass_table, safety_line, size_unit, size_words, warm_jpl_lists
)
from ui.calendar import alerts_button, calendar_buttons
from ui.flyby_ui import home_flyby


def passes_view(view, start, end, today):
    warming = warm_jpl_lists(today)
    try:
        cad, fetched_at = load_passes(start, end)
    except Exception as e:
        # No fallback to NeoWs on purpose: it misses most of the closest passes, so showing it
        # alone would quietly give a misleading picture.
        st.error(f"Could not load JPL's close approach list, so there is nothing reliable to show. {e}")
        return

    wait(warming)
    sentry = optional(load_sentry, "JPL's impact risk list")
    removed = optional(load_removed, "JPL's list of objects removed from the risk list") if sentry is not None else None
    hazardous = optional(load_hazardous, "JPL's hazardous asteroid list")
    albedo = optional(load_albedo, "measured albedos")
    orbit_info = optional(load_orbit_info, "JPL's orbit quality list")
    df = jpl.build(cad, sentry, removed, hazardous, albedo, orbit_info)

    # NeoWs coverage is a column in the full table only, so other views don't wait on it
    df["in_neows"] = None
    if view == "table":
        try:
            checked, _, _, window = load_daily_check(today)
            df = df.drop(columns="in_neows").merge(checked, on=["des", "approach_time"], how="left")
            inside = df["approach_time"].dt.date.between(*window)
            df["in_neows"] = df["in_neows"].where(inside, None)
        except Exception:
            pass

    filter_bar()
    df = apply_filters(df)
    if df.empty:
        st.info("No asteroids match these filters. Try a wider date range or turn a filter off.")
        footer(fetched_at)
        return
    df = decorate(df)
    tz_label = df.attrs["tz_label"]

    # ---- the one line answer --------------------------------------------------
    def describe(row):
        dist = moon_times(row["miss_ld"])
        size = f", {size_words(row)}" if size_words(row) else ""
        return f"**{row['name']}** {row['countdown']}, {dist}{size}"


    if view == "next":
        now = pd.Timestamp.now(tz="UTC")
        upcoming = df[df["approach_utc"] >= now].sort_values("approach_utc")
        if not upcoming.empty:
            st.markdown("### Next up: " + describe(upcoming.iloc[0]) + ".")
        line = safety_line(sentry)
        if line:
            st.markdown("🛡️ " + line)
        a1, a2, _ = st.columns([1, 1, 3])
        with a1:
            alerts_button("home_alerts")
        a2.button("How do we know?", icon=":material/shield:", on_click=go_to, args=("safe",), key="home_safe")
        if not upcoming.empty:
            first, second = st.columns([1, 1], gap="large")
            with first:   # the flyby first, so phones show it near the top
                nearest = upcoming.loc[upcoming["miss_ld"].idxmin()]
                # the closest within the dates picked, which the heading says, since a closer pass
                # can fall just after them
                st.subheader(f"Closest still to come by {end:%b} {end.day}")
                st.markdown(describe(nearest) + ".")
                home_flyby(nearest)
                o1, o2 = st.columns(2)
                o1.button(f"More about {nearest['name']}", key="home_open", on_click=open_object,
                          args=(nearest["des"], f"{nearest['approach_time']:%Y-%m-%d}"), width="stretch")
                with o2:
                    calendar_buttons(nearest, key="home_cal")
            with second:
                st.subheader("Coming up next")
                st.caption(f"Soonest first. Times are {tz_label}. Click a name to open its page.")
                for i, (_, r) in enumerate(upcoming.head(6).iterrows()):
                    size = size_words(r) or r["kind"].lower()
                    flags = (" · potentially hazardous" if r["hazardous"] else "") + \
                            (" · on the impact risk list" if r["on_sentry_list"] else "")
                    with st.container(key=f"next_row_{i}"):
                        st.button(f"**{r['name']}**", key=f"next_open_{i}", type="tertiary",
                                  on_click=open_object, args=(r["des"], f"{r['approach_time']:%Y-%m-%d}"))
                        st.markdown(f"{r['countdown']} · {r['when']:%b %d, %H:%M}  \n"
                                    f"{moon_times(r['miss_ld'])[0].upper() + moon_times(r['miss_ld'])[1:]} "
                                    f"({km_text(r['miss_km'])}) · {size}{flags}")
                if len(upcoming) > 6:
                    st.caption(f"And {len(upcoming) - 6} more, in the table further down.")
        else:
            st.info("Every pass in this date range has already happened. Pick dates from today on "
                    "to see what's coming.")

    # ---- summary numbers -------------------------------------------------------
    with st.container(key="summary"):
        c1, c2, c3, c4 = st.columns(4)
    c1.metric("Passes", f"{len(df):,}")
    c2.metric("Closer than the Moon", f"{int((df['miss_ld'] < 1).sum()):,}")
    closest = df.loc[df["miss_ld"].idxmin()]
    c3.metric("Closest", km_text(closest["miss_km"]), help="From Earth's center.")
    c3.caption(f"{closest['name']}, {moon_times(closest['miss_ld'])}")
    if df["size_best_m"].notna().any():
        biggest = df.loc[df["size_best_m"].idxmax()]
        c4.metric("Largest", m_text(biggest["size_best_m"]))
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
        st.caption("Of these, " + ". ".join(r[0].upper() + r[1:] if i else r for i, r in enumerate(risk)) + ".")

    close = df[df["miss_ld"] < 1]
    if not close.empty and close["found_days_before"].notna().any():
        after = int((close["found_days_before"] < 0).sum())
        week = int(close["found_days_before"].between(0, 7).sum())
        st.caption(f"Of the {len(close)} passes closer than the Moon here, {after} were first seen after "
                   f"they had already passed and {week} less than a week before. Small asteroids are "
                   "faint until they are very close.")

    # ---- coming up: the rest -----------------------------------------------------
    if view == "next":
        if not upcoming.empty:
            with st.expander(f"All {len(upcoming)} passes still to come, as a table"):
                pass_table(upcoming, ["countdown", "name", "kind", "miss_ld", "miss_km", "size_best_m",
                                      "size_source", "speed_kms", "hazardous", "sentry_status",
                                      "orbit_quality", "found", "time_sigma"], tz_label, key="next_table",
                           basic=["countdown"] + BASIC_COLUMNS)
        return footer(fetched_at)

    st.segmented_control("Show as", ["table", "charts"], key="layout", required=True,
                         format_func={"table": "Table", "charts": "Charts"}.get)
    # ---- charts ----------------------------------------------------------------
    if st.session_state["layout"] == "charts":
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
        sized = df[df["size_best_m"].notna()].copy()
        if imperial():      # the chart reads in feet; the column names stay as they are
            for col in ("size_best_m", "diameter_min_m", "diameter_max_m", "diameter_measured_m",
                        "diameter_sigma_m"):
                sized[col] = sized[col].astype(float) * FT_PER_M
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
            labels={"miss_ld": "Distance (× Moon's distance)", "size_best_m": f"Diameter ({size_unit()})",
                    "hazard_label": "", "size_source": "Size", "when": f"Closest approach ({tz_label})",
                    "time_sigma": "Timing uncertainty", "miss_km": "Miss distance (km, from Earth's center)",
                    "miss_min_ld": "Could be as close as (× Moon's)", "miss_max_ld": "Or as far as (× Moon's)",
                    "speed_kms": "Speed relative to Earth (km/s)", "orbit_quality": "Orbit quality",
                    "diameter_min_m": f"Estimate, min ({size_unit()})",
                    "diameter_max_m": f"Estimate, max ({size_unit()})",
                    "diameter_measured_m": f"Measured ({size_unit()})", "impact_odds": "Impact odds"},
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
        if not sized.empty:
            big, near_ = sized.loc[sized["size_best_m"].idxmax()], sized.loc[sized["miss_ld"].idxmin()]
            st.caption(f"Chart summary: {len(sized)} passes with a size. Sizes run from about "
                       f"{sized['size_best_m'].min():,.0f} {size_unit()} to {big['size_best_m']:,.0f} {size_unit()} ({big['name']}). "
                       f"The closest is {near_['name']} at {near_['miss_ld']:.2f} times the Moon's distance. "
                       f"{int((sized['miss_ld'] < 1).sum())} are closer than the Moon.")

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
        days_ = df["when"].dt.date.value_counts()
        st.caption(f"Chart summary: {len(df)} passes from {df['when'].min():%b %d} to "
                   f"{df['when'].max():%b %d}. The busiest day is {days_.index[0]:%b %d}, with "
                   f"{days_.iloc[0]} passes.")

    # ---- full table --------------------------------------------------------------
    else:
        st.subheader("All passes, largest first")
        pass_table(df, ["name", "kind", "time_sigma", "miss_ld", "miss_min_ld", "miss_max_ld", "miss_km",
                        "speed_kms", "speed_inf_kms", "size_best_m", "size_source", "diameter_min_m",
                        "diameter_max_m", "hazardous", "sentry_status", "impact_odds", "if_it_hit", "torino_max",
                        "palermo_cum", "orbit_quality", "found", "data_arc_days", "in_neows", "jpl_url"],
                   tz_label, key="all_table", basic=BASIC_COLUMNS + ["speed_kms"])
        download(df, fetched_at, f"close_approaches_{start}_{end}",
                 "Distances from Earth's center. 3-sigma ranges from JPL. Estimated sizes assume albedo 0.05 to 0.25.")

    footer(fetched_at)
