"""Run the real dashboard script headless with fake data, so UI paths get tested too."""
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import jpl
import neo
from tests.test_jpl import JplSession

REAL = {name: getattr(jpl, name) for name in
        ("fetch_close_approaches", "fetch_sentry", "fetch_sentry_removed", "fetch_hazardous",
         "fetch_albedo", "current_designations")}


def fake_neows(start, end):
    df = pd.DataFrame([dict(spkid="1", name="33342 (1998 WT24)", date="2026-12-24",
                            approach_time="2026-12-24T07:40:00+00:00", h_mag=18.02,
                            diameter_min_m=662, diameter_max_m=1479, miss_km=15.14e6, miss_ld=39.4,
                            speed_kmh=39600, hazardous=True, sentry=False, jpl_url="")])
    return neo.add_derived(df)


def run(monkeypatch, tmp_path, down=(), clear=True, **toggles):
    """down: names of sources that should fail, from 'cad', 'sentry', 'removed', 'pha',
    'albedo', 'neows'."""
    if clear:
        st.cache_data.clear()
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path / "_".join(sorted(down)))
    sources = {"fetch_close_approaches": "cad", "fetch_sentry": "sentry",
               "fetch_sentry_removed": "removed", "fetch_hazardous": "pha", "fetch_albedo": "albedo"}
    for fn, key in sources.items():
        session = JplSession(fail=key in down)
        real = REAL[fn]
        if fn == "fetch_close_approaches":
            monkeypatch.setattr(jpl, fn, lambda s, e, session=None, real=real, sess=session: real(s, e, sess))
        else:
            monkeypatch.setattr(jpl, fn, lambda session=None, real=real, sess=session: real(sess))
    monkeypatch.setattr(jpl, "current_designations", lambda names, session=None: {})
    if "neows" in down:
        def broken(s, e):
            raise RuntimeError("NASA_API_KEY not found.")
        monkeypatch.setattr(neo, "fetch_range", broken)
    else:
        monkeypatch.setattr(neo, "fetch_range", fake_neows)
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    for label, value in toggles.items():
        next(t for t in at.toggle if t.label == label).set_value(value)
    if toggles:
        at.run()
    return at


def metrics(at):
    return {m.label: m.value for m in at.metric}


def text(at):
    return " ".join(m.value for m in at.markdown)


def test_app_renders(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path)
    assert not at.exception and not at.error and not at.warning
    m = metrics(at)
    assert m["Passes"] == "3"
    assert m["Closer than the Moon"] == "1"
    assert m["Potentially hazardous"] == "1"
    assert m["On impact risk list"] == "1"
    assert m["Largest"] == "432 m"
    assert "NeoWs lists 1 of the 3 passes" in text(at)


def test_no_fallback_when_jpl_close_approaches_are_down(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, down=("cad",))
    assert not at.exception
    assert len(at.error) == 1 and "nothing reliable" in at.error[0].value
    assert not at.metric


@pytest.mark.parametrize("source,label", [("sentry", "On impact risk list"), ("pha", "Potentially hazardous")])
def test_optional_jpl_source_down_shows_unknown(monkeypatch, tmp_path, source, label):
    at = run(monkeypatch, tmp_path, down=(source,))
    assert not at.exception
    assert len(at.warning) == 1
    assert metrics(at)[label] == "unknown"
    assert metrics(at)["Passes"] == "3"


def test_works_without_neows(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, down=("neows",))
    assert not at.exception and not at.error
    assert metrics(at)["Passes"] == "3"
    assert "cross-check was skipped" in text(at)


def test_outage_is_not_cached(monkeypatch, tmp_path):
    run(monkeypatch, tmp_path, down=("sentry",))
    at = run(monkeypatch, tmp_path, clear=False)
    assert not at.warning
    assert metrics(at)["On impact risk list"] == "1"


def test_filters(monkeypatch, tmp_path):
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True})
    assert metrics(at)["Passes"] == "1"
    at = run(monkeypatch, tmp_path, **{"Only on JPL's impact risk list": True,
                                       "Only potentially hazardous": True})
    assert any("No asteroids match" in i.value for i in at.info)
