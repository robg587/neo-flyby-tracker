"""Look up one object: discovery, orbit, impact risk, every pass, the flyby, can I see it."""
from datetime import date

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import jpl
import visibility

from ui.core import (
    load_ephemeris, load_history, load_object, load_sentry_object, one_in, open_object,
    pass_table, ra_hms, shown_times
)
from ui.core import _num
from ui.flyby_ui import default_pass, flyby_section
from ui.orbit_ui import orbit_section
from ui.site_store import parse_site, site_store


def object_view():
    st.text_input("Asteroid or comet", key="obj",
                  placeholder="Name, number or designation, e.g. Apophis, 433, 2026 WG2 or 169P",
                  on_change=lambda: st.session_state.update({"pass": ""}))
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
    oclass = obj.get("orbit_class") or {}
    tags = [kind, oclass.get("name", "")]
    if obj.get("neo"):
        tags.append("Near Earth object")
    if obj.get("pha"):
        tags.append("Potentially hazardous")
    st.caption(" · ".join(t for t in tags if t))
    notes = [jpl.ORBIT_CLASSES.get(oclass.get("code"), "")]
    if obj.get("neo"):
        notes.append("Near Earth object means its closest point to the Sun is within 1.3 AU, where "
                     "1 AU is Earth's average distance from the Sun, about 150 million km.")
    if obj.get("pha"):
        notes.append("Potentially hazardous is a label for asteroids about 140 m or larger whose orbits "
                     "come within 7.5 million km of Earth's orbit. It is not a prediction of impact.")
    if any(notes):
        st.caption(" ".join(n for n in notes if n))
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
                 f"{moid * jpl.AU_KM / 1e6:.2f} million") if np.isfinite(moid) else "unknown",
                help="The MOID, or minimum orbit intersection distance: the closest the two orbits "
                     "come to each other. It is not a pass. The two bodies are rarely at that spot at the same "
                     "time.")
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
    st.caption(f"Orbit fit number {orbit.get('orbit_id', '?')}, computed {str(orbit.get('soln_date', '?'))[:10]}. JPL "
               "refits the orbit as new observations come in, and every number here uses that fit. "
               f"[Open in JPL's Small-Body Database]"
               f"(https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr={des.replace(' ', '%20')})")

    with st.expander("Orbit"):
        def el(k, fmt):
            v = _num(elements.get(k))
            return fmt.format(v) if np.isfinite(v) else ""
        per = _num(elements.get("per"))
        st.dataframe(pd.DataFrame([
            ("Average distance from the Sun (semi-major axis)", el("a", "{:.4f} AU")),
            ("How stretched the orbit is (eccentricity, 0 is a circle)", el("e", "{:.4f}")),
            ("Tilt to Earth's orbit (inclination)", el("i", "{:.2f}°")), ("Closest to the Sun (perihelion)", el("q", "{:.4f} AU")),
            ("Farthest from the Sun (aphelion)", el("ad", "{:.4f} AU")),
            ("Orbital period", f"{per / 365.25:.2f} years" if np.isfinite(per) else ""),
        ], columns=["Element", "Value"]), hide_index=True)
        st.caption("1 AU (astronomical unit) is Earth's average distance from the Sun, about 149.6 "
                   "million km. Earth's own orbit has a semi-major axis of 1 AU and an eccentricity "
                   "of 0.017.")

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
        st.write("JPL lists no passes within 0.2 AU (about 30 million km) of Earth between 1900 and 2200.")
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
    nearest_ = hist.loc[hist["miss_ld"].idxmin()]
    st.caption(f"Chart summary: {len(hist)} passes within 0.2 AU (about 30 million km) between {hist['when'].min():%Y} and "
               f"{hist['when'].max():%Y}. The closest is on {nearest_['when']:%Y-%m-%d}, at "
               f"{nearest_['miss_km']:,.0f} km.")
    st.caption("Bars are JPL's 3-sigma distance range. Predictions get less certain the further "
               "they are from today, most of all after a very close pass. The dashed line is now.")
    pass_table(hist, ["time_sigma", "miss_ld", "miss_min_ld", "miss_max_ld", "miss_km", "speed_kms",
                      "speed_inf_kms"], tz_label, key="hist_table")

    # one pass up close
    st.subheader("One pass up close")
    wanted = hist.index[hist["approach_time"].dt.strftime("%Y-%m-%d") == st.session_state.get("pass", "")]
    first = int(wanted[0]) if len(wanted) else int(default_pass(hist, now))
    pick = st.selectbox("Pass", list(hist.index), index=first,
                        format_func=lambda i: f"{hist.at[i, 'when']:%Y-%m-%d} at {hist.at[i, 'miss_ld']:.2f} × the Moon's distance")
    row = hist.loc[pick]
    flyby_section(obj.get("spkid") or des, row)
    orbit_section(orbit, obj.get("fullname", des), row)

    # can I see it?
    st.subheader("Can I see it?")
    # a location saved on this device fills itself in; it never reaches the page address
    ss = st.session_state
    action = None
    if ss.get("remember_site") and ss.get("use_site"):
        action = "save"
        ss["site_loaded"] = True          # so turning it off later forgets it
    elif ss.get("site_loaded") and not ss.get("remember_site"):
        action = "forget"
    saved = parse_site(site_store(action, f"{ss.get('lat', 0.0):.2f},{ss.get('lon', 0.0):.2f}"))
    if saved and not ss.get("site_loaded"):
        ss.update({"lat": saved[0], "lon": saved[1], "use_site": True, "remember_site": True,
                   "site_loaded": True})
    with st.expander("Your location (optional, for height above your horizon)",
                     expanded=bool(ss.get("use_site"))):
        st.caption("Rounded to about 1 km and used only to ask JPL Horizons for your sky. It is "
                   "never saved on the server or put in the page address.")
        use_site = st.toggle("Use my location", key="use_site")
        l1, l2 = st.columns(2)
        lat = l1.number_input("Latitude (°, north is +)", -90.0, 90.0, 0.0, 0.1, key="lat")
        lon = l2.number_input("Longitude (°, east is +)", -180.0, 180.0, 0.0, 0.1, key="lon")
        st.toggle("Remember on this device", key="remember_site",
                  help="Saved only in this browser's storage. Turn this off to forget it.")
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
            f"moving {b['rate_arcsec_min']:,.0f} arcseconds per minute (a full Moon is about 1,800 "
            "arcseconds wide)"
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
               "Sun down." if site else ". Add your location to check your horizon and darkness.")
               + " Magnitude measures brightness, and lower numbers are brighter. The faintest "
               "stars you can see from a dark place are about magnitude 6. Right ascension and "
               "declination are positions on the sky, like longitude and latitude on Earth. Star "
               "charts and telescope apps use them.")

    # the positions themselves, for planetarium or telescope software
    cols = ["time_utc", "ra_deg", "dec_deg", "mag", "elongation_deg", "rate_arcsec_min", "delta_au"]
    if site:
        cols[4:4] = ["alt_deg", "az_deg"]
    table = eph[cols + ["observable"]].copy()
    table["time_utc"] = table["time_utc"].dt.strftime("%Y-%m-%dT%H:%MZ")
    table["source"] = "JPL Horizons (https://ssd.jpl.nasa.gov/horizons/)"
    table["observer"] = "your location, rounded to 0.01°" if site else "Earth's center"
    st.download_button("Download sky positions (CSV)", table.to_csv(index=False).encode(),
                       file_name=f"sky_positions_{des.replace(' ', '_')}.csv", mime="text/csv",
                       help="Every 30 minutes for 3 days either side of the pass: right ascension "
                            "and declination (degrees, J2000), predicted magnitude, distance from "
                            "the Sun in the sky, and how fast it moves.")

