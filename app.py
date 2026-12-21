"""NEO Flyby Tracker: asteroids and comets passing Earth. Run with: streamlit run app.py"""
import logging
from datetime import date, timedelta

import streamlit as st

import neo
from ui.about_view import about_view
from ui.core import APP_NAME, DATED_VIEWS, MAX_DAYS, TZ, VIEWS, footer, local_zone
from ui.famous_view import famous_view
from ui.late_view import late_view
from ui.moon_view import moon_view
from ui.object_view import object_view
from ui.passes_view import passes_view
from ui.sky_view import sky_view

logging.basicConfig(level=logging.INFO)

st.set_page_config(page_title=APP_NAME, page_icon="☄️", layout="wide")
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
# times show in the reader's own zone when the browser shares it, else UTC
default_tz = "local" if local_zone() else "utc"
_start = _qp("from", today, date.fromisoformat)
_end = _qp("to", _start + timedelta(days=6), date.fromisoformat)
_v = {"check": "about"}.get(_qp("v", "next"), _qp("v", "next"))   # old links to the data check
_init("view", _v if _v in VIEWS else "next")
_init("dates", (_start, max(_end, _start)))
_init("tz", _qp("tz", default_tz) if _qp("tz", default_tz) in TZ else default_tz)
_init("haz", _qp("haz", "0") == "1")
_init("sentry", _qp("sentry", "0") == "1")
_init("q", _qp("q", ""))
_init("maxld", max(_qp("maxld", 0.0, float), 0.0))
_init("minm", max(_qp("minm", 0.0, float), 0.0))
_init("obj", _qp("obj", ""))
_init("pass", _qp("pass", ""))


# ---- sidebar: filters and the glossary ----------------------------------------
with st.sidebar:
    st.header("Filters")
    st.text_input("Search names", key="q", placeholder="e.g. 2026 WG2 or Apophis")
    st.toggle("Only potentially hazardous", key="haz")
    st.toggle("Only on JPL's impact risk list", key="sentry")
    st.number_input("Closer than (× the Moon's distance)", min_value=0.0, step=1.0, key="maxld",
                    help="0 shows every pass JPL lists, out to 0.2 AU (about 78 times the Moon's "
                         "distance, or 78 lunar distances).")
    st.number_input("At least this wide (m)", min_value=0.0, step=10.0, key="minm",
                    help="Uses the measured size, or the middle of the estimate.")
    st.caption("Filters apply to Coming up, Charts, All passes and Moon.")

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
            "converts to your local time or UTC unless you pick TDB.\n\n"
            "Every term and unit is listed under **Terms and units** on the About page."
        )
    st.caption("The page address keeps your view and filters, so you can copy it to share.")

st.title(f"☄️ {APP_NAME}")
st.caption("Every known asteroid and comet passing within 30 million km of Earth, about 78 times "
           "the Moon's distance. Data from NASA's Jet Propulsion Laboratory (JPL), updated as JPL "
           "finds new objects and refines orbits.")
view = st.radio("View", list(VIEWS), format_func=VIEWS.get, key="view", horizontal=True,
                label_visibility="collapsed")

# dates and time zone sit on the page itself, so phone readers see them without the sidebar
picked = st.session_state["dates"]
if view in DATED_VIEWS:
    d1, d2 = st.columns([2, 1])
    picked = d1.date_input("Dates", key="dates", help=f"Up to {MAX_DAYS} days.")
    d2.selectbox("Times in", list(TZ), format_func=TZ.get, key="tz")
    if st.session_state["tz"] == "local" and not local_zone():
        d2.caption("Your browser didn't share a time zone, so times are in UTC.")
ok_dates = isinstance(picked, (tuple, list)) and len(picked) == 2
days = (picked[1] - picked[0]).days + 1 if ok_dates else 0
# the default week isn't written into the address, so a saved or shared link always opens on
# the current week rather than the week it was copied
custom_dates = ok_dates and view in DATED_VIEWS and tuple(picked) != (today, today + timedelta(days=6))

# keep the address in step with the settings
st.query_params.from_dict({k: v for k, v in {
    "v": st.session_state["view"],
    "from": picked[0].isoformat() if custom_dates else None,
    "to": picked[1].isoformat() if custom_dates else None,
    "tz": st.session_state["tz"] if st.session_state["tz"] != default_tz else None,
    "haz": "1" if st.session_state["haz"] else None,
    "sentry": "1" if st.session_state["sentry"] else None,
    "q": st.session_state["q"] or None,
    "maxld": f"{st.session_state['maxld']:g}" if st.session_state["maxld"] else None,
    "minm": f"{st.session_state['minm']:g}" if st.session_state["minm"] else None,
    "obj": st.session_state["obj"] if view == "object" and st.session_state["obj"] else None,
    "pass": st.session_state["pass"] if view == "object" and st.session_state["pass"] else None,
}.items() if v is not None})


# ---- the views ---------------------------------------------------------------------
if view == "object":
    object_view()
elif view == "about":
    about_view(today)
elif view == "famous":
    famous_view()
elif view == "late":
    late_view(today)
elif view == "sky":
    sky_view(today)
elif not ok_dates:
    st.info("Pick an end date to load data.")
elif days > MAX_DAYS:
    st.warning(f"Please pick a range of {MAX_DAYS} days or less.")
elif view == "moon":
    moon_view(*picked)          # draws its own footer, with the retrieval time
    st.stop()
else:
    passes_view(view, *picked, today)
    st.stop()
footer()
