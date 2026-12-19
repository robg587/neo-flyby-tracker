"""Streamlit dashboard for asteroids and comets passing Earth. Run with: streamlit run app.py"""
from datetime import date, timedelta

import streamlit as st

import neo
from ui.core import *  # noqa: F401,F403
from ui.moon_view import moon_view
from ui.object_view import object_view
from ui.passes_view import passes_view

logging.basicConfig(level=logging.INFO)

st.set_page_config(page_title="Asteroid Tracker", page_icon="☄️", layout="wide")
# On phones Streamlit stacks every column. Keep the four summary numbers in a 2 by 2 grid instead.
st.html("""<style>
@media (max-width: 640px) {
  .st-key-summary [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; gap: 0.5rem 1rem; }
  .st-key-summary [data-testid="stColumn"] { flex: 1 1 calc(50% - 1rem) !important;
                                             min-width: calc(50% - 1rem) !important; }
  [data-testid="stMetricValue"] { font-size: 1.6rem; }
  h3 { font-size: 1.3rem; }
}
</style>""")


# ---- the page address holds the view and filters, so links can be shared ------
def _qp(key, default, cast=str):
    try:
        return cast(st.query_params[key]) if key in st.query_params else default
    except (TypeError, ValueError):
        return default


def _init(key, value):
    if key not in st.session_state:
        st.session_state[key] = value


today = neo.today_utc()
_start = _qp("from", today, date.fromisoformat)
_end = _qp("to", _start + timedelta(days=6), date.fromisoformat)
_init("view", _qp("v", "next") if _qp("v", "next") in VIEWS else "next")
_init("dates", (_start, max(_end, _start)))
_init("tz", _qp("tz", "utc") if _qp("tz", "utc") in TZ else "utc")
_init("haz", _qp("haz", "0") == "1")
_init("sentry", _qp("sentry", "0") == "1")
_init("q", _qp("q", ""))
_init("maxld", max(_qp("maxld", 0.0, float), 0.0))
_init("minm", max(_qp("minm", 0.0, float), 0.0))
_init("obj", _qp("obj", ""))



# ---- sidebar ----------------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    picked = st.date_input("Date range", key="dates", help=f"Up to {MAX_DAYS} days.")
    st.selectbox("Show times in", list(TZ), format_func=TZ.get, key="tz")
    if st.session_state["tz"] == "local" and not local_zone():
        st.caption("Your browser didn't share a time zone, so times are in UTC.")
    st.subheader("Filters")
    st.text_input("Search names", key="q", placeholder="e.g. 2026 WG2 or Apophis")
    st.toggle("Only potentially hazardous", key="haz")
    st.toggle("Only on JPL's impact risk list", key="sentry")
    st.number_input("Closer than (× the Moon's distance)", min_value=0.0, step=1.0, key="maxld",
                    help="0 shows every pass JPL lists, out to 0.2 AU (about 78 times the Moon's "
                         "distance, or 78 lunar distances).")
    st.number_input("At least this wide (m)", min_value=0.0, step=10.0, key="minm",
                    help="Uses the measured size, or the middle of the estimate.")
    ok_dates = isinstance(picked, tuple) and len(picked) == 2
    days = (picked[1] - picked[0]).days + 1 if ok_dates else 0

    with st.expander("What the terms mean"):
        st.markdown(
            "**Potentially hazardous.** A rule, not a risk estimate. It applies to asteroids that "
            "are fairly large (absolute magnitude 22 or brighter, roughly 140 m or more) and whose "
            "orbit comes within about 7.5 million km of Earth's orbit. Comets aren't rated this way.\n\n"
            "**Impact risk list (Sentry).** JPL's Sentry system checks every known near Earth "
            "asteroid for possible impacts over the next 100 or so years. An object stays on the "
            "list until new observations rule its impacts out. The **Torino scale** (0 to 10) is "
            "the public rating, where 0 means no meaningful risk. The **Palermo scale** compares "
            "the risk to the normal background rate. Below -2 means no likely consequences, and "
            "-2 to 0 means it merits careful monitoring.\n\n"
            "**Orbit quality.** JPL's condition code, from 0 (orbit very well known) to 9 (barely "
            "known). It comes mostly from how long and how often the object has been observed. "
            "Poor orbits give wider distance and time ranges.\n\n"
            "**First seen.** The earliest observation JPL uses. For older objects this can be an "
            "image found later in archives, so it may come before the official discovery.\n\n"
            "**Uncertainty.** Ranges shown are JPL's 3-sigma values.\n\n"
            "**Time.** JPL computes in TDB, which runs 69.2 seconds ahead of UTC. This app "
            "converts to UTC or your local time unless you pick TDB."
        )
    st.caption("The page address keeps your view and filters, so you can copy it to share.")
    with st.expander("Privacy"):
        st.markdown(
            "There are no accounts, and the app stores nothing "
            "about you.\n\n"
            "If you turn on your location under \"Can I see it?\", it is rounded to about 1 km "
            "and sent to JPL Horizons to work out your sky. The answer is held in the server's "
            "memory for up to 6 hours so repeat views are fast, then dropped. Your location is "
            "never written to disk or put in the page address.\n\n"
            "The app is hosted on Streamlit Community Cloud, which keeps its own usage data under "
            "[Streamlit's privacy policy](https://streamlit.io/privacy-policy). Data requests go "
            "from the server to NASA and JPL, not from your browser."
        )

# keep the address in step with the settings
st.query_params.from_dict({k: v for k, v in {
    "v": st.session_state["view"],
    "from": picked[0].isoformat() if ok_dates else None,
    "to": picked[1].isoformat() if ok_dates else None,
    "tz": st.session_state["tz"] if st.session_state["tz"] != "utc" else None,
    "haz": "1" if st.session_state["haz"] else None,
    "sentry": "1" if st.session_state["sentry"] else None,
    "q": st.session_state["q"] or None,
    "maxld": f"{st.session_state['maxld']:g}" if st.session_state["maxld"] else None,
    "minm": f"{st.session_state['minm']:g}" if st.session_state["minm"] else None,
    "obj": st.session_state["obj"] if st.session_state["view"] == "object" and st.session_state["obj"] else None,
}.items() if v is not None})

st.title("☄️ Near Earth Asteroid Tracker")
st.caption("Every known asteroid and comet passing within 30 million km of Earth, about 78 times "
           "the Moon's distance. Data from NASA's Jet Propulsion Laboratory (JPL), updated as JPL "
           "finds new objects and refines orbits.")
view = st.radio("View", list(VIEWS), format_func=VIEWS.get, key="view", horizontal=True,
                label_visibility="collapsed")


# ============================================================================
# Main
# ============================================================================
if view == "object":
    object_view()
    footer()
    st.stop()

if not ok_dates:
    st.info("Pick an end date to load data.")
    st.stop()
start, end = picked
if days > MAX_DAYS:
    st.warning(f"Please pick a range of {MAX_DAYS} days or less.")
    st.stop()

if view == "moon":
    moon_view(start, end)
    st.stop()

passes_view(view, start, end, today)
