"""About: who built it, where the data comes from, today's check against NeoWs, privacy."""
import streamlit as st

import visibility

from ui.core import AUTHOR, AUTHOR_URL, REPO_URL, load_daily_check


TERMS = """
**Asteroid, comet, interstellar object.** The Type column. An asteroid is a rocky or metal body
with no visible tail. A comet is an icy body that grows a cloud and tail near the Sun. An
interstellar object came from outside the solar system. The app takes the type from JPL's name for
the object. Almost every close pass is an asteroid, because comets rarely come this near Earth.

**Names.** A number in front, like 99942 Apophis, means the orbit is known well enough for the
object to be numbered, and some are also given a name. A name like 2026 YO1 is provisional. It is
the year of discovery, a letter for the half-month (Y is December 16 to 31), and a letter and
number that count the order of discovery within that half-month.

**Distances.** Distances are measured from the center of Earth, or from the center of the Moon in
the Moon view. Earth's radius is 6,371 km. **km** is kilometers and **m** is meters.

**Moon's distance (LD, lunar distance).** 384,400 km, the Moon's average distance from Earth.
"2 times the Moon's distance" means 768,800 km.

**AU (astronomical unit).** Earth's average distance from the Sun, about 149.6 million km. 0.2 AU
is about 30 million km, the farthest pass this app lists.

**Geostationary satellites.** The ring on the flyby chart where weather and TV satellites orbit,
35,786 km above the surface (42,164 km from Earth's center).

**Speed (km/s).** Kilometers per second, relative to Earth at closest approach.

**Diameter.** Width in meters. A few objects have measured sizes. The rest are estimated from
brightness, which also depends on how much sunlight the surface reflects (its albedo). So the app
gives a range, from a bright surface (smaller) to a dark one (larger).

**H (absolute magnitude).** How bright an object would be at a standard distance from the Sun and
Earth. JPL uses it to estimate size. Lower H means bigger.

**Magnitude.** How bright something looks in the sky. Lower numbers are brighter. The faintest stars
you can see from a dark place are about magnitude 6.

**Right ascension and declination.** Positions on the sky, like longitude and latitude on Earth.
Star charts and telescope apps use them. **Arcseconds** measure small angles on the sky. A full Moon
is about 1,800 arcseconds wide. **Degrees (°)** measure larger ones.

**Observable.** At least {elong}° from the Sun in the sky. With your location given, also at least
{alt}° above your horizon while the Sun is down.

**3-sigma range.** JPL's uncertainty range. The true value falls inside it about 99.7% of the time.

**Orbit quality.** JPL's condition code, from 0 (orbit very well known) to 9 (barely known).

**Orbit gap (MOID).** The closest the object's orbit comes to Earth's orbit. It is not a pass.
The two are rarely at that spot at the same time.

**Orbit classes.** Atira orbits stay inside Earth's orbit. Aten orbits cross Earth's orbit but stay
mostly inside it. Apollo orbits cross Earth's orbit but stay mostly outside it. Amor orbits come near
Earth's orbit from outside without crossing it.

**Near Earth object.** An asteroid or comet whose closest point to the Sun is within 1.3 AU.

**Potentially hazardous.** A label for asteroids about 140 m or larger whose orbits come within 7.5
million km of Earth's orbit. It is not a prediction of impact.

**Sentry, Torino and Palermo.** Sentry is JPL's system that checks for possible impacts over the
next 100 or so years. The Torino scale rates them from 0 (no hazard) to 10. The Palermo scale
compares the risk with the normal background rate. Below -2 means no likely consequences.

**Times.** Shown in your local time unless you pick UTC (world standard time) or TDB. TDB is the
time scale JPL computes in, 69.2 seconds ahead of UTC. On the flyby chart, "6 hours before" means 6
hours before closest approach.
""".format(elong=visibility.MIN_ELONGATION, alt=visibility.MIN_ALTITUDE)


def about_view(today):
    st.subheader("About this app")
    st.markdown(
        f"Built by [{AUTHOR}]({AUTHOR_URL}) as an independent project. The code, tests and design "
        f"notes are on [GitHub]({REPO_URL}), along with a short case study of how it was built "
        "and checked.")

    st.subheader("Where the data comes from")
    st.markdown(
        "Everything comes straight from NASA's Jet Propulsion Laboratory (JPL), the same group "
        "that computes the orbits NASA publishes. The list of passes comes from JPL's close "
        "approach database. Impact risk comes from Sentry, JPL's impact monitoring system. Orbits, "
        "sizes and discovery details come from JPL's Small-Body Database. Paths past Earth and "
        "positions in the sky come from JPL Horizons.\n\n"
        "NASA also runs a simpler feed called NeoWs. This app doesn't use it for the main list, "
        "because NeoWs adds new discoveries later than JPL and misses many of the closest passes. "
        "It is used as a daily cross-check instead, below.\n\n"
        "A separate check runs every day on GitHub. It asks the live JPL services for facts that "
        "are well pinned down, such as Apophis's pass in April 2029, and flags any answer that "
        "changes or breaks.")

    st.subheader("Today's check against NASA's NeoWs feed")
    try:
        _, report, cross_warnings, window = load_daily_check(today)
    except Exception as e:
        st.write("Today's check could not run, so nothing is compared here. Everything else in "
                 f"the app comes from JPL and is unaffected. ({e})")
    else:
        for w in cross_warnings:
            st.warning(w)
        st.caption(f"Runs once a day for every visitor, over the eight weeks from {window[0]} to "
                   f"{window[1]}.")
        lines = [f"NeoWs lists {report['jpl_in_neows']:,} of the {report['jpl_passes']:,} passes JPL "
                 "has in this window."]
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

    st.subheader("Terms and units")
    st.markdown(TERMS)

    st.subheader("Privacy")
    st.markdown(
        "There are no accounts, and the app stores nothing about you on its server.\n\n"
        "If you enter a location under \"Can I see it?\", it is rounded to about 1 km and sent to "
        "JPL Horizons to work out your sky. The answer is held in the server's memory for up to 6 "
        "hours so repeat views are fast, then dropped. Your location is never written to the "
        "server's disk or put in the page address. If you tick \"Remember on this device\", it is "
        "saved in your own browser's storage, and \"Forget\" removes it.\n\n"
        "If you use the Ask page, your question or headline is sent to Anthropic so Claude can answer "
        "it, under [Anthropic's privacy policy](https://www.anthropic.com/legal/privacy). The app "
        "keeps answers in server memory for the rest of the day so repeat questions are free, and "
        "doesn't store who asked. Don't type personal details into it.\n\n"
        "\"Send feedback\" opens a form or page on another site. What you write there goes to that "
        "site, not to this app.\n\n"
        "The app is hosted on Streamlit Community Cloud, which keeps its own usage data under "
        "[Streamlit's privacy policy](https://streamlit.io/privacy-policy). Data requests go "
        "from the server to NASA and JPL, not from your browser.")
