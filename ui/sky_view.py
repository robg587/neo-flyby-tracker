"""Sky watching: which passes in the next 30 days get bright enough to see, and with what."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import streamlit as st

import jpl
import visibility
from ui.core import m_text, open_object, shown_times

CANDIDATES = 8          # Horizons is asked about this many of the likeliest passes
WINDOW_DAYS = 30


def _best_case_mag(h, miss_km):
    """The brightest it could be at closest approach: fully lit, 1 AU from the Sun. Real
    brightness is fainter, often much fainter, so this only picks which passes to check."""
    return h + 5 * np.log10(miss_km / jpl.AU_KM)


def _check(row):
    ca = pd.Timestamp(row["approach_utc"]).floor("h")
    try:
        eph = visibility.ephemeris(jpl.horizons_id(row["des"]), (ca - pd.Timedelta(days=3)).to_pydatetime(),
                                   (ca + pd.Timedelta(days=3)).to_pydatetime(), step="1 h")
    except Exception:
        return None
    best = visibility.summary(eph, with_site=False, step_min=60)
    out = {k: row[k] for k in ("des", "name", "approach_utc", "approach_time", "miss_ld", "size_best_m")}
    if best is None:
        out.update(best_mag=np.nan, best_time=pd.NaT, equipment="Too close to the Sun in the sky to see.")
    else:
        out.update(best_mag=float(best["best"]["mag"]), best_time=best["best"]["time_utc"],
                   equipment=best["equipment"])
    return out


@st.cache_data(ttl=6 * 3600, max_entries=5,
               show_spinner="Asking JPL Horizons how bright this month's passes will get...")
def load_visible(today):
    cad = jpl.fetch_close_approaches(today, today + timedelta(days=WINDOW_DAYS))
    df = jpl.build(cad)
    df = df[(df["kind"] != "Comet") & df["h_mag"].notna()
            & (df["approach_utc"] > pd.Timestamp.now(tz="UTC"))].copy()
    df["best_case"] = _best_case_mag(df["h_mag"], df["miss_km"])
    picks = df.nsmallest(CANDIDATES, "best_case")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [r for r in pool.map(_check, [r for _, r in picks.iterrows()]) if r is not None]
    return pd.DataFrame(rows), len(df), datetime.now(timezone.utc)


def sky_view(today):
    st.subheader("Sky watching")
    try:
        found, n_passes, fetched_at = load_visible(today)
    except Exception as e:
        st.error(f"Could not load this month's passes from JPL. {e}")
        return
    if found.empty:
        st.info("JPL Horizons couldn't give brightness predictions just now. Try again in a few minutes.")
        return
    found = found.sort_values("best_mag", na_position="last").reset_index(drop=True)
    eye = int((found["best_mag"] <= 6).sum())
    binos = int(found["best_mag"].between(6, 9, inclusive="right").sum())
    if eye or binos:
        parts = ([f"{eye} for the naked eye"] if eye else []) + ([f"{binos} for binoculars"] if binos else [])
        st.markdown(f"### {' and '.join(parts).capitalize()} in the next {WINDOW_DAYS} days.")
    else:
        st.markdown(f"### Nothing passing in the next {WINDOW_DAYS} days gets bright enough for the "
                    "eye or binoculars.")
        st.write("That's normal. Most months none do, because most passing asteroids are small. "
                 "Here are the brightest, with what it takes to see each one.")

    peak = pd.to_datetime(found["best_time"], utc=True).fillna(pd.to_datetime(found["approach_utc"], utc=True))
    when, tz_label = shown_times(peak, peak + pd.Timedelta(seconds=69.184))
    for i, r in found.iterrows():
        with st.container(border=True):
            a, b = st.columns([4, 1], vertical_alignment="center")
            if np.isfinite(r["best_mag"]):
                bright = (f"Brightest about magnitude **{r['best_mag']:.1f}**, on "
                          f"{when.iloc[i]:%b %d at %H:%M} ({tz_label}). {r['equipment']}")
            else:
                bright = r["equipment"]
            size = f", about {m_text(r['size_best_m'])} wide" if np.isfinite(r["size_best_m"]) else ""
            a.markdown(f"**{r['name']}**{size}, passing at {r['miss_ld']:.1f} times the Moon's "
                       f"distance  \n{bright}")
            b.button("Where to look", key=f"sky_{i}", on_click=open_object,
                     args=(r["des"], f"{r['approach_time']:%Y-%m-%d}", "see"), width="stretch")
    st.caption(
        f"How this works: of the {n_passes} asteroid passes JPL lists for the next {WINDOW_DAYS} "
        f"days, the {CANDIDATES} likeliest to be bright, from size and distance, are checked with "
        "JPL Horizons. Brightness is the predicted peak while the asteroid is at least "
        f"{visibility.MIN_ELONGATION}° from the Sun in the sky, seen from Earth in general. Open one "
        "for where to look from your own location. Real asteroids often differ from predictions "
        "by half a magnitude or more. Lower magnitude means brighter. The faintest stars you can "
        "see from a dark place are about magnitude 6. "
        f"Data retrieved {fetched_at:%Y-%m-%d %H:%M} UTC.")
