"""Run the real dashboard script headless with fake data, so UI paths get tested too."""
import streamlit as st
from streamlit.testing.v1 import AppTest

import jpl
import neo
from tests.test_jpl import JplSession, base

REAL_SENTRY, REAL_MEASURED, REAL_REMOVED = jpl.fetch_sentry, jpl.fetch_measured, jpl.fetch_sentry_removed


def run(monkeypatch, tmp_path, jpl_fail=False, clear_cache=True, **toggles):
    if clear_cache:
        st.cache_data.clear()
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path / ("down" if jpl_fail else "up"))
    monkeypatch.setattr(neo, "fetch_range", lambda s, e: base())
    # the dashboard calls fetch_sentry() and fetch_measured() with no session
    monkeypatch.setattr(jpl, "fetch_sentry", lambda session=None: REAL_SENTRY(JplSession(fail=jpl_fail)))
    monkeypatch.setattr(jpl, "fetch_measured", lambda session=None: REAL_MEASURED(JplSession(fail=jpl_fail)))
    monkeypatch.setattr(jpl, "fetch_sentry_removed", lambda session=None: REAL_REMOVED(JplSession(fail=jpl_fail)))
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    for label, value in toggles.items():
        next(t for t in at.toggle if t.label == label).set_value(value)
    if toggles:
        at.run()
    return at


def metrics(at):
    return {m.label: m.value for m in at.metric}


def test_app_renders(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path)
    assert not at.exception
    assert not at.error
    assert not at.warning
    m = metrics(at)
    assert m["Close approaches"] == "3"
    assert m["On impact risk list"] == "1"
    assert m["Largest"] == "432 m"


def test_app_survives_jpl_outage(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, jpl_fail=True)
    assert not at.exception
    assert len(at.warning) == 2
    assert metrics(at)["Close approaches"] == "3"


def test_jpl_outage_is_not_cached(monkeypatch, tmp_path):
    """After JPL comes back, the next page load shows JPL data again, no hour long wait."""
    run(monkeypatch, tmp_path, jpl_fail=True)
    at = run(monkeypatch, tmp_path, jpl_fail=False, clear_cache=False)
    assert not at.warning
    assert metrics(at)["On impact risk list"] == "1"


def test_sentry_filter(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True})
    assert not at.exception
    assert metrics(at)["Close approaches"] == "1"


def test_filters_that_match_nothing(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True,
                                       "Only potentially hazardous": True})
    assert not at.exception
    assert any("No asteroids match" in i.value for i in at.info)
