"""Run the real dashboard script headless with fake data, so UI paths get tested too."""
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import flyby
import jpl
import neo
import visibility
from tests.test_jpl import JplSession

REAL = {name: getattr(jpl, name) for name in
        ("fetch_close_approaches", "fetch_sentry", "fetch_sentry_removed", "fetch_hazardous",
         "fetch_albedo", "fetch_orbit_info", "lookup_object", "fetch_sentry_object", "current_designations")}
REAL_EPHEMERIS = visibility.ephemeris
REAL_VECTORS = flyby.fetch_vectors
NEOWS_CALLS = []


def fake_neows(start, end):
    df = pd.DataFrame([dict(spkid="1", name="33342 (1998 WT24)", date="2026-12-24",
                            approach_time="2026-12-24T07:40:00+00:00", h_mag=18.02,
                            diameter_min_m=662, diameter_max_m=1479, miss_km=15.14e6, miss_ld=39.4,
                            speed_kmh=39600, hazardous=True, sentry=False, jpl_url="")])
    return neo.add_derived(df)


def run(monkeypatch, tmp_path, down=(), clear=True, params=None, **toggles):
    """down: names of sources that should fail, from 'cad', 'sentry', 'removed', 'pha',
    'albedo', 'orbit', 'object', 'neows', 'horizons'. params: the page address's query."""
    if clear:
        st.cache_data.clear()
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path / "_".join(sorted(down)))
    sources = {"fetch_close_approaches": "cad", "fetch_sentry": "sentry",
               "fetch_sentry_removed": "removed", "fetch_albedo": "albedo",
               "fetch_orbit_info": "orbit", "lookup_object": "object", "fetch_sentry_object": "sentry"}
    for fn, key in sources.items():
        session = JplSession(fail=key in down)
        real = REAL[fn]
        if fn == "fetch_close_approaches":
            monkeypatch.setattr(jpl, fn, lambda s, e, session=None, real=real, sess=session, **kw: real(s, e, sess, **kw))
        elif fn in ("lookup_object", "fetch_sentry_object"):
            monkeypatch.setattr(jpl, fn, lambda name, session=None, real=real, sess=session: real(name, sess))
        else:
            monkeypatch.setattr(jpl, fn, lambda session=None, real=real, sess=session: real(sess))
    hz = JplSession(fail="horizons" in down)
    monkeypatch.setattr(visibility, "ephemeris",
                        lambda *a, session=None, **kw: REAL_EPHEMERIS(*a, session=hz, **kw))
    monkeypatch.setattr(flyby, "fetch_vectors",
                        lambda *a, session=None, **kw: REAL_VECTORS(*a, session=hz, **kw))
    monkeypatch.setattr(jpl, "current_designations", lambda names, session=None: {})
    if "neows" in down:
        def broken(s, e):
            raise RuntimeError("NASA_API_KEY not found.")
        monkeypatch.setattr(neo, "fetch_range", broken)
    else:
        monkeypatch.setattr(neo, "fetch_range",
                            lambda s, e: (NEOWS_CALLS.append((s, e)), fake_neows(s, e))[1])
    at = AppTest.from_file("../app.py", default_timeout=30)
    for k, v in (params or {}).items():
        at.query_params[k] = v
    at.run()
    for label, value in toggles.items():
        next(t for t in at.toggle if t.label == label).set_value(value)
    if toggles:
        at.run()
    return at


def metrics(at):
    return {m.label: m.value for m in at.metric}


def captions(at):
    return " ".join(c.value for c in at.caption)


def text(at):
    return " ".join(m.value for m in at.markdown)


def test_app_renders(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path)
    assert not at.exception and not at.error and not at.warning
    m = metrics(at)
    assert m["Passes"] == "3"
    assert m["Closer than the Moon"] == "1"
    assert m["Largest"] == "432 m"
    assert "1 is on JPL's potentially hazardous list" in captions(at)
    assert "1 is on JPL's impact risk list" in captions(at)
    at = run(monkeypatch, tmp_path, params={"v": "about"})
    assert "NeoWs lists 1 of the 3 passes" in text(at)


def test_no_fallback_when_jpl_close_approaches_are_down(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, down=("cad",))
    assert not at.exception
    assert len(at.error) == 1 and "nothing reliable" in at.error[0].value
    assert not at.metric


# the hazardous list comes from the orbit info query, so that one source going down warns about both
@pytest.mark.parametrize("source,label,warnings", [("sentry", "impact risk count is unknown", 1),
                                                   ("orbit", "potentially hazardous count is unknown", 2)])
def test_optional_jpl_source_down_shows_unknown(monkeypatch, tmp_path, source, label, warnings):
    at = run(monkeypatch, tmp_path, down=(source,))
    assert not at.exception
    assert len(at.warning) == warnings
    assert label in captions(at)
    assert metrics(at)["Passes"] == "3"


def test_works_without_neows(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, down=("neows",), params={"v": "about"})
    assert not at.exception and not at.error
    assert "check could not run" in text(at)
    at = run(monkeypatch, tmp_path, down=("neows",), params={"v": "table"})
    assert not at.exception and not at.error and metrics(at)["Passes"] == "3"


def test_outage_is_not_cached(monkeypatch, tmp_path):
    run(monkeypatch, tmp_path, down=("sentry",))
    at = run(monkeypatch, tmp_path, clear=False)
    assert not at.warning
    assert "1 is on JPL's impact risk list" in captions(at)


def test_filters(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True})
    assert metrics(at)["Passes"] == "1"
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True,
                                       "Only potentially hazardous": True})
    assert any("No asteroids match" in i.value for i in at.info)


@pytest.mark.parametrize("view", ["next", "charts", "table", "moon", "check"])
def test_every_view_renders(monkeypatch, tmp_path, view):
    at = run(monkeypatch, tmp_path, params={"v": view})
    assert not at.exception and not at.error


def test_coming_up_shows_only_future_passes(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "next"})
    df = at.dataframe[0].value
    assert len(df) >= 1 and (df["countdown"] != "passed").all()
    assert df["countdown"].str.startswith("in ").all()
    # the phone friendly list says each pass in words, with the Moon capitalized
    words = text(at)
    assert "times the Moon's distance (" in words and "million km)" in words
    assert "the size of" in words


def test_filters_come_from_the_page_address(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"haz": "1"})
    assert metrics(at)["Passes"] == "1"
    at = run(monkeypatch, tmp_path, params={"maxld": "1"})
    assert metrics(at)["Passes"] == "1"
    at = run(monkeypatch, tmp_path, params={"q": "wt24"})       # old name filter links open the search
    assert at.session_state["view"] == "object" and at.session_state["obj"] == "wt24"
    at = run(monkeypatch, tmp_path, params={"minm": "400"})
    assert metrics(at)["Passes"] == "1"


def test_settings_are_written_to_the_page_address(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "table"}, **{"Only potentially hazardous": True})
    at.selectbox(key="tz").set_value("tdb").run()
    qp = {k: (v[0] if isinstance(v, list) else v) for k, v in at.query_params.items()}
    assert qp["v"] == "table" and qp["haz"] == "1" and qp["tz"] == "tdb"
    # the default week stays out of the address, so a shared link opens on the current week
    assert "from" not in qp and "to" not in qp
    at = run(monkeypatch, tmp_path, params={"v": "table", "from": "2026-12-01", "to": "2026-12-31"})
    qp = {k: (v[0] if isinstance(v, list) else v) for k, v in at.query_params.items()}
    assert qp["from"] == "2026-12-01" and qp["to"] == "2026-12-31"


def test_time_zone_choice_changes_the_column(monkeypatch, tmp_path):
    for tz, label in (("utc", "(UTC)"), ("tdb", "(TDB)")):
        at = run(monkeypatch, tmp_path, params={"v": "table", "tz": tz})
        assert label in str(at.dataframe[0].proto.columns)


def test_download_has_source(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "table"})
    assert any("Download" in b.label for b in at.get("download_button"))


def test_crosscheck_runs_on_a_fixed_daily_window(monkeypatch, tmp_path):
    NEOWS_CALLS.clear()
    run(monkeypatch, tmp_path, params={"v": "table", "from": "2026-01-01", "to": "2026-12-31"})
    assert len(NEOWS_CALLS) == 1
    s, e = NEOWS_CALLS[0]
    assert (e - s).days == 55 and s < neo.today_utc() < e     # eight weeks around today, not the range
    # other visitors, other ranges, other views on the same day: no new NeoWs calls
    run(monkeypatch, tmp_path, clear=False, params={"v": "table", "from": "2026-03-01", "to": "2026-03-07"})
    at = run(monkeypatch, tmp_path, clear=False, params={"v": "check"})   # old links land on About
    assert len(NEOWS_CALLS) == 1
    assert "Runs once a day for every visitor" in " ".join(c.value for c in at.caption)


def test_home_page_skips_the_neows_check(monkeypatch, tmp_path):
    NEOWS_CALLS.clear()
    run(monkeypatch, tmp_path)
    assert NEOWS_CALLS == []


def test_range_limit(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"from": "2026-01-01", "to": "2027-06-01"})
    assert any("366 days" in w.value for w in at.warning)


def test_disclaimer_on_every_page(monkeypatch, tmp_path):
    for view in ("next", "object"):
        at = run(monkeypatch, tmp_path, params={"v": view})
        assert any("not an official NASA or JPL product" in c.value for c in at.caption)


def test_privacy_note_and_credit(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "about"})
    assert "stores nothing about you" in text(at)
    at = run(monkeypatch, tmp_path)
    assert "Built by [robg587]" in text(at) and "?v=about" in text(at)


def test_object_page(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342"})
    assert not at.exception and not at.error
    m = metrics(at)
    assert m["Orbit quality"] == "0" and m["Size"] == "432 m"
    assert any(c.value.startswith("excellent") for c in at.caption)
    assert "Not on JPL's Sentry" in text(at)
    assert "magnitude" in text(at) and "**12.5**" in text(at)
    assert not at.warning
    assert "Closest approach was 15,143,792 km from Earth's center, 39.40 times the Moon's distance." in text(at)
    assert "turned its path" not in text(at)       # the fake path is straight

    # the played out version has frames, a play button and a Moon dot
    import json
    specs = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
    anim = [f for f in specs if f.get("frames")]
    assert len(anim) == 1
    assert len(anim[0]["frames"]) >= 20
    assert anim[0]["layout"]["updatemenus"][0]["buttons"][0]["label"] == "▶ Play"
    assert any(t.get("name") == "Moon" for t in anim[0]["data"])
    assert any("Predicted" in c.value or "Computed" in c.value for c in at.caption)


def test_object_page_ambiguous_and_missing(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "2026"})
    assert "more than one object" in text(at) and len(at.button) >= 2
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "nothing"})
    assert any("has nothing called" in w.value for w in at.warning)


def test_object_page_when_horizons_is_down(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, down=("horizons",), params={"v": "object", "obj": "33342"})
    assert not at.exception
    assert any("Horizons" in w.value for w in at.warning)
    assert any("Could not get the path" in w.value for w in at.warning)
    assert metrics(at)["Orbit quality"] == "0"


def test_first_screen_gives_one_line_answer(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path)
    heads = " ".join(m.value for m in at.markdown if m.value.startswith("### "))
    # only 33342 is still to come in the fake data
    assert "Next up: **33342 (1998 WT24)** in " in heads
    assert "39 times the Moon's distance" in heads
    assert "432 m across, about the size of the Empire State Building" in heads   # measured, so one number


def test_impact_odds_come_with_context(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path)
    assert any("Torino scale, meaning no hazard" in c.value for c in at.caption)
    at = run(monkeypatch, tmp_path, params={"v": "table"})
    at.toggle(key="all_table_all").set_value(True).run()       # the extra columns are one switch away
    df = at.dataframe[0].value
    row = df[df["name"] == "2026 AB"].iloc[0]
    assert row["impact_odds"] == "1 in 1,000" and row["if_it_hit"] != ""
    assert df[df["name"] == "2026 WG2"].iloc[0]["if_it_hit"] == ""


def test_home_page_has_safety_line_and_flyby(monkeypatch, tmp_path):
    import json
    at = run(monkeypatch, tmp_path)
    assert not at.exception
    assert "No known asteroid has a meaningful chance of hitting Earth" in text(at)
    specs = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
    assert any(f.get("frames") for f in specs)          # the flyby plays on the home page
    assert any(b.label.startswith("More about ") for b in at.button)


def test_safety_line_when_something_is_rated():
    import pandas as pd
    from ui.core import safety_line
    s = pd.DataFrame({"torino_max": [0, 1, 0]})
    assert "1 of the 3 objects" in safety_line(s) and "highest 1 of 10" in safety_line(s)
    assert safety_line(None) is None


def test_new_views_render(monkeypatch, tmp_path):
    for view, expect in (("famous", "Apophis"), ("safe", "passed closer than the Moon"),
                         ("about", "Where the data comes from")):
        at = run(monkeypatch, tmp_path, params={"v": view})
        assert not at.exception, (view, at.exception)
        assert not at.error, view
        assert expect in text(at) + " ".join(c.value for c in at.caption) + \
            " ".join(h.value for h in at.subheader), view


def test_famous_pass_opens_that_pass(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342", "pass": "2026-12-24"})
    assert not at.exception
    assert at.query_params["pass"] == ["2026-12-24"] or at.query_params["pass"] == "2026-12-24"
    # a pass param for another object is ignored safely, and leaving the object page drops it
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342", "pass": "1999-01-01"})
    assert not at.exception and "Closest approach was" in text(at)


def test_sky_positions_download(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342"})
    assert any("sky positions" in b.label for b in at.get("download_button"))


def test_object_page_draws_the_orbit(monkeypatch, tmp_path):
    import json
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342"})
    specs = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
    assert any(t.get("type") == "scatter3d" for f in specs for t in f["data"])
    assert any("goes around the Sun every" in c.value for c in at.caption)


def test_home_flyby_in_every_time_zone(monkeypatch, tmp_path):
    # the home animation is cached per time zone, so each choice has to build without error
    import json
    for tz in ("local", "tdb", "utc"):
        at = run(monkeypatch, tmp_path, params={"tz": tz})
        assert not at.exception, tz
        specs = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
        assert any(f.get("frames") for f in specs), tz


def test_estimated_sizes_are_shown_as_a_range():
    from ui.core import size_words
    est = {"size_best_m": 33.0, "size_measured": False, "diameter_min_m": 22.0, "diameter_max_m": 50.0}
    assert size_words(est) == "roughly 22 to 50 m across, about the size of a blue whale"
    assert size_words({"size_best_m": 432.0, "size_measured": True}).startswith("432 m across")
    assert size_words({"size_best_m": float("nan")}) == ""


def test_axis_labels_are_written_out():
    from ui.core import km_ticks
    vals, text = km_ticks(2.3e6)
    assert text == ["0", "1 million", "2 million"]
    assert km_ticks(1.2e9)[1][-1] == "1 billion"
    assert all(t[-1] not in "kMG" for t in km_ticks(6.5e7)[1])
    for top in (5e3, 9.5e4, 6.5e5, 1.6e6, 6.5e7):    # always 2 to 5 round steps, never dozens
        assert 3 <= len(km_ticks(top)[0]) <= 6, top


def test_earth_marker_only_when_true_disc_is_too_small():
    from ui.flyby_ui import EARTH_PX, MOON_PX, OBJECT_PX, earth_enlarged
    assert EARTH_PX > MOON_PX > OBJECT_PX
    assert earth_enlarged(2e6) and not earth_enlarged(9.5e4)


def test_flyby_times_are_in_words():
    from ui.flyby_ui import _offset_label
    assert _offset_label(-6 * 3600) == "6 hours before"
    assert _offset_label(86400) == "1 day after"
    assert _offset_label(-40 * 60) == "40 minutes before"


def test_every_orbit_class_near_earth_is_explained():
    import jpl
    for code in ("IEO", "ATE", "APO", "AMO"):
        assert jpl.ORBIT_CLASSES[code]


def test_home_extent_frames_the_pass():
    from ui.flyby_ui import home_extent, LD_KM
    assert home_extent(543_000) >= 1.25 * LD_KM          # the Moon's circle always fits
    assert home_extent(38_000) < 100_000                 # a very close pass is a close up
    assert 1.25 * 3e7 <= home_extent(3e7) <= 1.6 * 3e7   # a far one still shows its closest point


def test_menu_names_and_old_links(monkeypatch, tmp_path):
    from ui.core import VIEW_HELP, VIEWS
    assert list(VIEWS.values()) == ["This week", "All passes", "Famous flybys", "Are we safe?", "Ask", "About"]
    assert set(VIEW_HELP) == set(VIEWS)
    # pages that were folded into others
    at = run(monkeypatch, tmp_path, params={"v": "moon"})
    assert at.session_state["view"] == "table" and at.session_state["body"] == "moon" and not at.exception
    assert any("Moon's center" in c.value for c in at.caption)
    at = run(monkeypatch, tmp_path, params={"v": "late"})
    assert at.session_state["view"] == "safe" and not at.exception
    at = run(monkeypatch, tmp_path, params={"v": "sky"})
    assert at.session_state["view"] == "next" and not at.exception
    # Ask is out of the menu while the AI is off
    assert "ask" not in at.radio[0].options and "Ask" not in at.radio[0].options
    at = run(monkeypatch, tmp_path, params={"v": "charts"})         # Charts is now part of All passes
    assert at.session_state["view"] == "table" and at.session_state["layout"] == "charts"
    assert not at.exception


def test_tables_start_simple(monkeypatch, tmp_path):
    from ui.core import BASIC_COLUMNS
    at = run(monkeypatch, tmp_path, params={"v": "table"})
    cols = set(at.dataframe[0].value.columns)
    assert cols == {"when", *BASIC_COLUMNS, "speed_kms"}


def test_filter_note_and_clear(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "table", "haz": "1"})
    assert any(m.value.startswith("Showing only potentially hazardous") for m in at.markdown)
    at.button(key="clear_filters").click().run()
    assert not at.session_state["haz"]
    assert not any(m.value.startswith("Showing only") for m in at.markdown)


def test_search_opens_the_object_and_back_returns(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, params={"v": "famous"})
    at.text_input(key="find").set_value("33342").run()
    assert at.session_state["view"] == "object" and at.session_state["obj"] == "33342"
    assert not at.exception
    assert any("next passes Earth" in m.value or "last passed" in m.value for m in at.markdown)
    at.button(key="back").click().run()
    assert at.session_state["view"] == "famous"


def test_misspelling_suggests_names():
    names = {"Apophis": ("99942", True), "Alois": ("3045", False), "Bennu": ("101955", True)}
    assert jpl.suggest_names("apofis", names)[0] == ("Apophis", "99942")
    assert jpl.suggest_names("bennue", names)[0] == ("Bennu", "101955")
    assert jpl.suggest_names("zzzz", names) == []


def test_miles(monkeypatch, tmp_path):
    from ui import core
    monkeypatch.setattr(core, "imperial", lambda: True)
    assert core.km_text(38_000) == "23,612 miles"
    assert core.km_text(16_093_440) == "10.00 million miles"
    assert core.m_text(340) == "1,115 ft"
    assert core.approx_dist(38_000) == "23,600 miles"
    vals, text = core.dist_ticks(100 * core.KM_PER_MILE)
    assert text[1] == "50" and abs(vals[1] - 50 * core.KM_PER_MILE) < 1e-6


def test_plain_directions():
    from ui.object_view import plain_direction
    assert plain_direction(135, 30).startswith("Look southeast, about a third of the way up")
    assert plain_direction(0, 5).startswith("Look north, just above the horizon")
    assert "almost straight overhead" in plain_direction(200, 85)


def test_short_names():
    from ui.object_view import short_name
    assert short_name("99942 Apophis") == "Apophis"
    assert short_name("(2024 YR4)") == "2024 YR4"
    assert short_name("1P/Halley") == "1P/Halley"


def test_calendar_file():
    import pandas as pd
    from ui.calendar import google_link, ics
    row = pd.Series({"des": "99942", "name": "Apophis", "miss_km": 38_011.0, "miss_ld": 0.0989,
                     "approach_utc": pd.Timestamp("2029-04-13 21:46", tz="UTC"),
                     "approach_time": pd.Timestamp("2029-04-13 21:47"), "size_best_m": 340.0,
                     "size_measured": True})
    text = ics(row).decode()
    assert "DTSTART:20290413T214600Z" in text and "SUMMARY:Apophis passes Earth" in text
    assert "obj=99942&pass=2029-04-13" in text.replace("\r\n ", "")
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert "dates=20290413T214600Z%2F20290413T220100Z" in google_link(row)
