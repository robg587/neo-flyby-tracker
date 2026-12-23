"""NEO Flyby Tracker: asteroids and comets passing Earth. Run with: streamlit run app.py"""
import logging
from datetime import date, timedelta

import streamlit as st

import fresh_code
fresh_code.check()        # before the project's own imports: picks up code changed by a deploy

import neo  # noqa: E402
from ai import client as ai_client  # noqa: E402
from ui.safe_view import safe_view  # noqa: E402
from ui.about_view import about_view  # noqa: E402
from ui.ai_ui import ask_view  # noqa: E402
from ui.core import (APP_NAME, DATED_VIEWS,  # noqa: E402
                     MAX_DAYS, OLD_VIEWS, TZ, VIEW_HELP, VIEWS, footer, go_to, local_zone,
                     open_object)
from ui.site_store import device_value  # noqa: E402
from ui.famous_view import famous_view  # noqa: E402
from ui.moon_view import moon_view  # noqa: E402
from ui.object_view import object_view  # noqa: E402
from ui.passes_view import passes_view  # noqa: E402

logging.basicConfig(level=logging.INFO)

st.set_page_config(page_title=APP_NAME, page_icon="☄️", layout="wide", initial_sidebar_state="collapsed")
# On phones Streamlit stacks every column. Keep the four summary numbers in a 2 by 2 grid instead.
st.html("""<style>
.answer { font-size: 1.3rem; font-weight: 600; line-height: 1.45; margin: 0.25rem 0 0.75rem; }
.st-key-nav_phone_box { display: none; }
@media (max-width: 640px) {
  .st-key-nav_wide { display: none; }
  .st-key-nav_phone_box { display: block; }
  .st-key-summary [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; gap: 0.5rem 1rem; }
  .st-key-summary [data-testid="stColumn"] { flex: 1 1 calc(50% - 1rem) !important;
                                             min-width: calc(50% - 1rem) !important; }
  [data-testid="stMetricValue"] { font-size: 1.6rem; }
  /* the search box and units switch share one row, and the title takes less room */
  [data-testid="stMainBlockContainer"] { padding-top: 2.5rem; }
  h1 { font-size: 2rem !important; }
  .st-key-topbar [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: 0.5rem; }
  .st-key-topbar [data-testid="stColumn"]:first-child { flex: 1 1 auto !important; min-width: 0 !important; }
  .st-key-topbar [data-testid="stColumn"]:last-child { flex: 0 0 7.5rem !important; min-width: 7.5rem !important; }
  .st-key-topbar [data-testid="stWidgetLabel"] { display: none; }
  h3 { font-size: 1.3rem; }
  h2 { font-size: 1.6rem !important; }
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
# old links: the data check moved to About, Charts became part of All passes
_v = OLD_VIEWS.get(_qp("v", "next"), _qp("v", "next"))
if _qp("q", "") and not _qp("obj", ""):      # old name-filter links now open the search
    _v = "object"
_init("view", _v if (_v in VIEWS or _v == "object") else "next")
_init("nav", st.session_state["view"] if st.session_state["view"] in VIEWS else None)
_init("layout", "charts" if _qp("v", "") == "charts" else _qp("layout", "table"))
_init("body", "moon" if _qp("v", "") == "moon" or _qp("body", "") == "moon" else "earth")
_init("dates", (_start, max(_end, _start)))
_init("tz", _qp("tz", default_tz) if _qp("tz", default_tz) in TZ else default_tz)
_init("haz", _qp("haz", "0") == "1")
_init("sentry", _qp("sentry", "0") == "1")
_init("maxld", max(_qp("maxld", 0.0, float), 0.0))
_init("minm", max(_qp("minm", 0.0, float), 0.0))
_init("obj", _qp("obj", "") or _qp("q", ""))
_init("pass", _qp("pass", ""))
_init("jump", _qp("jump", "") if _qp("obj", "") else "")
_init("find", "")
_init("units", "km")


# ---- settings kept on this device: miles or km, and whether the welcome note was closed
ss = st.session_state
if ss.get("units_saved") in ("km", "mi") and not ss.get("units_loaded"):
    ss["units"] = ss["units_saved"]          # read from this device on the run before
    ss["units_loaded"] = True


def _search():
    """The search box opens an asteroid's page by name, number or designation."""
    q = ss["find"].strip()
    if q:
        open_object(q)
    ss["find"] = ""


def _nav():
    if ss["nav"]:
        go_to(ss["nav"])


st.title(f"☄️ {APP_NAME}")
st.caption("Every known asteroid and comet passing within 30 million km (19 million miles) of Earth, "
           "about 78 times the Moon's distance. Data from NASA's Jet Propulsion Laboratory (JPL), "
           "updated as JPL finds new objects and refines orbits.")
s1, s2 = st.container(key="topbar").columns([5, 1], vertical_alignment="bottom")
s1.text_input("Find an asteroid or comet", key="find", on_change=_search, icon=":material/search:",
              placeholder="Search any asteroid, e.g. Apophis or 2024 YR4",
              help="Searches every asteroid and comet in JPL's database, not just this week's.")
s2.segmented_control("Units", ["km", "mi"], key="units", required=True, width="stretch",
                     format_func={"km": "km", "mi": "miles"}.get,
                     on_change=lambda: ss.update(units_changed=True),
                     help="Distances and sizes in kilometers and meters, or miles and feet. "
                          "Remembered on this device.")

# These read and write the browser's storage. They sit below the units switch because drawing
# them first left the switch showing no choice on the first load.
saved_units = device_value("units", "save" if ss.get("units_changed") else None, ss["units"])
ss["units_changed"] = False
if saved_units in ("km", "mi") and not ss.get("units_loaded"):
    ss["units_loaded"] = True
    if saved_units != ss["units"]:
        ss["units_saved"], ss["units_loaded"] = saved_units, False
        st.rerun()
seen_intro = device_value("intro", "save" if ss.get("intro_closed") else None, "1") == "1" or ss.get("intro_closed")

if not seen_intro and ss["view"] == "next":
    with st.container(border=True, key="intro"):
        st.markdown(
            "**New here?** This app shows every asteroid passing Earth, using NASA JPL's data. "
            "The page below shows what's passing this week. Search any name above, read about "
            "**Famous flybys**, or read **Are we safe?** to see how we know nothing is coming. "
            "Every term is explained on the About page.")
        b1, b2, b3, _ = st.columns([1, 1, 1, 2])
        b1.button("Famous flybys", on_click=go_to, args=("famous",), key="intro_famous")
        b2.button("Are we safe?", on_click=go_to, args=("safe",), key="intro_safe")
        b3.button("Got it", type="primary", on_click=lambda: ss.update(intro_closed=True), key="intro_close")

# Wide screens get every page in one row. Phones get four choices and a More list, since a
# full row wraps into a block that's hard to scan. CSS shows one menu or the other.
# Ask is only in the menu when the AI is on. An old link to it still opens and says it's off.
menu = [v for v in VIEWS if v != "ask" or ai_client.available()]
with st.container(key="nav_wide"):
    st.radio("View", menu, format_func=VIEWS.get, key="nav", horizontal=True,
             label_visibility="collapsed", on_change=_nav)
phone_main = ["next", "safe", "ask" if "ask" in menu else "famous", "more"]
phone_more = [v for v in menu if v not in phone_main]
ss["nav_phone"] = ("more" if ss.get("more_open") or ss["view"] in phone_more else
                   ss["view"] if ss["view"] in phone_main else None)
ss["nav_more"] = ss["view"] if ss["view"] in phone_more else None


def _nav_phone():
    if ss["nav_phone"] == "more":
        ss["more_open"] = True
    elif ss["nav_phone"]:
        go_to(ss["nav_phone"])


with st.container(key="nav_phone_box"):
    st.segmented_control("Pages", phone_main, key="nav_phone", width="stretch", label_visibility="collapsed",
                         format_func=lambda v: "More" if v == "more" else VIEWS[v], on_change=_nav_phone)
    if ss["nav_phone"] == "more":
        st.selectbox("More pages", phone_more, key="nav_more", format_func=VIEWS.get, index=None,
                     placeholder="Pick a page", label_visibility="collapsed",
                     on_change=lambda: ss["nav_more"] and go_to(ss["nav_more"]))
view = ss["view"]
if view in VIEW_HELP:
    st.caption(VIEW_HELP[view])

# dates and time zone sit on the page itself
picked = ss["dates"]
if view in DATED_VIEWS:
    if view == "table":
        d1, d2, d3 = st.columns([2, 1, 1])
        d3.segmented_control("Passing", ["earth", "moon"], key="body", required=True, width="stretch",
                             format_func={"earth": "Earth", "moon": "The Moon"}.get,
                             help="Passes near Earth, or near the Moon measured from the Moon's center.")
    else:
        d1, d2 = st.columns([2, 1])
    picked = d1.date_input("Dates", key="dates", help=f"Up to {MAX_DAYS} days.")
    d2.selectbox("Times in", list(TZ), format_func=TZ.get, key="tz")
    if ss["tz"] == "local" and not local_zone():
        d2.caption("Your browser didn't share a time zone, so times are in UTC.")
ok_dates = isinstance(picked, (tuple, list)) and len(picked) == 2
days = (picked[1] - picked[0]).days + 1 if ok_dates else 0
# the default week isn't written into the address, so a saved or shared link always opens on
# the current week rather than the week it was copied
custom_dates = ok_dates and view in DATED_VIEWS and tuple(picked) != (today, today + timedelta(days=6))

# keep the address in step with the settings
st.query_params.from_dict({k: v for k, v in {
    "v": view,
    "layout": ss["layout"] if view == "table" and ss["layout"] != "table" else None,
    "body": "moon" if view == "table" and ss["body"] == "moon" else None,
    "from": picked[0].isoformat() if custom_dates else None,
    "to": picked[1].isoformat() if custom_dates else None,
    "tz": ss["tz"] if ss["tz"] != default_tz else None,
    "haz": "1" if ss["haz"] else None,
    "sentry": "1" if ss["sentry"] else None,
    "maxld": f"{ss['maxld']:g}" if ss["maxld"] else None,
    "minm": f"{ss['minm']:g}" if ss["minm"] else None,
    "obj": ss["obj"] if view == "object" and ss["obj"] else None,
    "pass": ss["pass"] if view == "object" and ss["pass"] else None,
}.items() if v is not None})


# ---- the views ---------------------------------------------------------------------
if view == "object":
    object_view()
elif view == "about":
    about_view(today)
elif view == "safe":
    safe_view()
elif view == "ask":
    ask_view()
elif view == "famous":
    famous_view()
elif not ok_dates:
    st.info("Pick an end date to load data.")
elif days > MAX_DAYS:
    st.warning(f"Please pick a range of {MAX_DAYS} days or less.")
elif view == "table" and ss["body"] == "moon":
    moon_view(*picked)          # draws its own footer, with the retrieval time
    st.stop()
else:
    passes_view(view, *picked, today)
    st.stop()
footer()
