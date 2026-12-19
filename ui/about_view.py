"""About: who built it, where the data comes from, today's check against NeoWs, privacy."""
import streamlit as st

from ui.core import AUTHOR, AUTHOR_URL, REPO_URL, load_daily_check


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

    st.subheader("Privacy")
    st.markdown(
        "There are no accounts, and the app stores nothing about you on its server.\n\n"
        "If you enter a location under \"Can I see it?\", it is rounded to about 1 km and sent to "
        "JPL Horizons to work out your sky. The answer is held in the server's memory for up to 6 "
        "hours so repeat views are fast, then dropped. Your location is never written to the "
        "server's disk or put in the page address. If you tick \"Remember on this device\", it is "
        "saved in your own browser's storage, and \"Forget\" removes it.\n\n"
        "If you use \"Ask about this asteroid\", your question and JPL's data for that object are "
        "sent to Anthropic, which makes the Claude AI model, to write the answer. Nothing else about "
        "you is sent. Answers are kept in server memory for the rest of the UTC day, so the same "
        "question asked again is answered without a new request. Anthropic handles the request under "
        "[its privacy policy](https://www.anthropic.com/legal/privacy).\n\n"
        "The app is hosted on Streamlit Community Cloud, which keeps its own usage data under "
        "[Streamlit's privacy policy](https://streamlit.io/privacy-policy). Data requests go "
        "from the server to NASA and JPL, not from your browser.")
