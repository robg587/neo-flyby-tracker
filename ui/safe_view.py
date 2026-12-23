"""Are we safe? How asteroids are found, how JPL checks the risk, and what could be done.
The counts and the risk list are live from JPL. The rest is background that changes slowly."""
import math

import streamlit as st

import jpl
from ui.core import load_counts, load_sentry, m_text, open_object, safety_line
from ui.late_view import late_section

# NASA's estimate of how many near Earth asteroids are 140 m or wider, found or not
EST_140M = 25_000


def _odds(p):
    n = 1 / p
    return f"1 in {round(n, -2 if n >= 1000 else 0):,.0f}"


def _years(text):
    a, _, b = str(text).partition("-")
    return f"in {a}" if not b or a == b else f"between {a} and {b}"


def _biggest_risks(sentry, n=2):
    """The objects with the highest Palermo rating, which weighs the odds, the size and how far off
    the date is. Those are the ones worth knowing about, unlike tiny rocks with high odds."""
    top = sentry.dropna(subset=["palermo_cum", "impact_prob"]).sort_values("palermo_cum", ascending=False).head(n)
    for _, r in top.iterrows():
        size = f"about {m_text(r['diameter_m'])} wide, " if r["diameter_m"] == r["diameter_m"] else ""
        st.markdown(f"**Asteroid {r['des']}** is {size}with odds of about {_odds(r['impact_prob'])} of "
                    f"hitting Earth {_years(r['impact_years'])}.")
        st.button(f"Open {r['des']}'s page", on_click=open_object, args=(r["des"],), key=f"safe_{r['des']}")


def safe_view():
    st.subheader("Are we safe?")
    try:
        sentry = load_sentry()
    except Exception:
        sentry = None
    line = safety_line(sentry)
    if line:
        st.markdown("🛡️ " + line)

    st.markdown("#### How asteroids are found")
    st.write("Telescopes in Arizona, Hawaii, Chile and South Africa scan the sky every clear night. They "
             "look for faint dots that move against the stars. Each sighting goes to the Minor Planet "
             "Center, and JPL works out the orbit from all of them.")
    try:
        c = load_counts()
    except Exception:
        c = None
    if c and c["all"]:
        st.write(f"So far {c['all']:,} near Earth asteroids have been found. Of those, {c['km']:,} are about "
                 "1 km or wider, the size that could do damage around the world. Astronomers think there "
                 "are about 1,000 of those in all, so nearly every one is known.")
        st.write(f"{c['big']:,} are about 140 m or wider, big enough to wreck a region. That's about "
                 f"{100 * c['big'] / EST_140M:.0f}% of the roughly {EST_140M:,} thought to exist, which is "
                 "why the search goes on.")
        st.caption("Sizes here are judged from how bright each asteroid is, the way NASA's survey goals count them.")

    st.markdown("#### How the risk is checked")
    if sentry is not None and not sentry.empty:
        sizes = sentry["diameter_m"].dropna()
        share = (f" About {math.floor(100 * (sizes < 25).mean())}% of them are under 25 m wide, small "
                 "enough that most would break up in the air." if len(sizes) else "")
        st.write(f"Every new orbit is run through JPL's Sentry system, which looks 100 years ahead for any "
                 f"chance of meeting Earth. Right now {len(sentry):,} objects are on its list.{share}")
    st.write("A new asteroid often gets a small chance of impact at first, because a few nights of "
             "sightings leave its path loose. More sightings tighten it, and the chance almost always "
             "drops to zero. That's what happened with 2024 YR4. Its odds of hitting Earth in 2032 "
             "rose to about 3% in February 2025, then fell to almost nothing within a week.")
    st.write("Each object also gets a Torino rating from 0 to 10. A 0 means no hazard. A 1 means a "
             "routine find that will very likely drop to 0. The highest rating ever given was a 4, "
             "for Apophis in 2004, before more sightings ruled out an impact.")
    if sentry is not None and not sentry.empty:
        st.markdown("#### The ones worth knowing about")
        st.write("Ranked by the Palermo scale, which weighs the odds against the size and how far off the "
                 "date is, these are the top two on the list.")
        _biggest_risks(sentry)
        st.write("Both dates are centuries away, and decades of new sightings will narrow them down.")

    st.markdown("#### What could be done")
    st.write("In 2022 NASA crashed its DART spacecraft into Dimorphos, a moonlet about 150 m wide that "
             "circles a bigger asteroid. The hit shortened its orbit by about 33 minutes. It showed that a "
             "spacecraft can change an asteroid's path. With years of warning, a small push is enough to "
             "turn a hit into a miss. NASA, the European Space Agency and others run planetary defense "
             "offices that plan for this.")

    st.markdown("#### What we can't see yet")
    st.write("Small asteroids are the gap. Rocks under about 30 m are hard to spot until they're close, "
             "and many are only found after they pass. Most burn up in the air. The one over Chelyabinsk, "
             "Russia, in 2013 was about 20 m wide. It came in unseen and broke windows across the city, "
             "and about 1,500 people were hurt, mostly by flying glass. A few small ones have been caught "
             "hours before they hit, so people knew where to look for the flash.")
    st.write("New telescopes will close the gap. The Rubin Observatory in Chile has begun its survey, and "
             "NASA's NEO Surveyor space telescope is planned to launch in 2027.")
    st.markdown("#### Found too late, in the last year")
    late_section(jpl.today_utc())
    st.caption("Counts and the risk list are live from JPL's Small-Body Database and Sentry. Background "
               "from NASA's Planetary Defense Coordination Office and CNEOS.")
