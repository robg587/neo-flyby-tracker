import numpy as np
import pandas as pd
import pytest

import flyby
import jpl
from tests.test_jpl import VECTORS, JplSession


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)


def test_parse_vectors():
    vec = flyby.parse_vectors(VECTORS)
    assert len(vec) == 25
    assert vec["time_tdb"].iloc[12] == pd.Timestamp("2026-12-24 12:00")


def test_parse_without_positions_raises():
    with pytest.raises(RuntimeError, match="did not return positions"):
        flyby.parse_vectors("No ephemeris for target.")


def test_plane_keeps_true_distances_for_a_tilted_path():
    path = flyby.to_flyby_plane(flyby.parse_vectors(VECTORS))
    i = path.attrs["ca_index"]
    assert i == 12
    assert path["u"].iloc[i] == pytest.approx(40_000) and path["v"].iloc[i] == pytest.approx(0, abs=1e-6)
    # every point keeps its true distance from Earth's center when drawn flat
    assert ((path["u"] ** 2 + path["v"] ** 2) ** 0.5 - path["dist_km"]).abs().max() < 1e-6
    assert path["off_plane_km"].max() < 0.1     # the fake data is rounded to 7 digits
    assert flyby.bend_degrees(path) == pytest.approx(0, abs=1e-6)


def test_half_span():
    # reaches four times the miss distance, at least two lunar distances
    assert flyby.half_span_seconds(11_740, 15.2) == pytest.approx(2 * 384_400 / 15.2)
    assert flyby.half_span_seconds(1_000_000, 10) == pytest.approx(400_000)
    assert flyby.half_span_seconds(30_000_000, 1) == 20 * 86400


def test_fetch_vectors_asks_for_geocentric_tdb_vectors():
    s = JplSession()
    flyby.fetch_vectors("20033342", pd.Timestamp("2026-12-24 12:00"), 7200, session=s)
    p = s.calls[0][1]
    assert p["EPHEM_TYPE"] == "VECTORS" and p["CENTER"] == "'500@399'" and p["TIME_TYPE"] == "TDB"
    assert p["COMMAND"] == "'DES=20033342;'"
    assert p["START_TIME"] == "'2026-12-24 10:00:00'" and p["STOP_TIME"] == "'2026-12-24 14:00:00'"


def test_moon_vectors_use_its_horizons_id():
    s = JplSession()
    flyby.fetch_vectors(None, pd.Timestamp("2026-12-24 12:00"), 7200, session=s, command="301")
    assert s.calls[0][1]["COMMAND"] == "'301'"


def test_project_onto_flyby_plane():
    vec = flyby.parse_vectors(VECTORS)
    path = flyby.to_flyby_plane(vec)
    # the object's own positions, projected, land exactly on its path
    same = flyby.project(vec, path)
    assert same["u"].to_numpy() == pytest.approx(path["u"].to_numpy())
    assert same["v"].to_numpy() == pytest.approx(path["v"].to_numpy())
    # a point straight above the plane projects to the center, and keeps its true distance
    up = pd.DataFrame([dict(zip("xyz", np.cross(path.attrs["u_hat"], path.attrs["v_hat"]) * 1000))])
    out = flyby.project(up, path)
    assert out["u"].iloc[0] == pytest.approx(0, abs=1e-6) and out["v"].iloc[0] == pytest.approx(0, abs=1e-6)
    assert out["off_plane_km"].iloc[0] == pytest.approx(1000) and out["dist_km"].iloc[0] == pytest.approx(1000)


def test_frame_indices():
    assert flyby.frame_indices(10) == list(range(10))
    idx = flyby.frame_indices(241, 90)
    assert idx[0] == 0 and idx[-1] == 240 and 85 <= len(idx) <= 90


@pytest.fixture
def shown(monkeypatch):
    """The settings the chart reads from the visitor's session."""
    import streamlit as st
    for k, v in {"tz": "utc", "units": "km"}.items():
        st.session_state[k] = v


def _moon_like(path, u, v):
    """A fake Moon at fixed plane coordinates for every row of path."""
    m = path[["time_tdb"]].copy()
    m["u"], m["v"] = u, v
    m["x"], m["y"], m["z"] = u, v, 0.0
    return m


def test_moon_moves_with_the_frames_on_the_home_chart(shown):
    from ui import flyby_ui
    path = flyby.to_flyby_plane(flyby.parse_vectors(VECTORS))
    moon = _moon_like(path, np.linspace(-300_000, -200_000, len(path)), 100_000.0)
    fig = flyby_ui.home_animation(path, 40_000, "Test", extent=480_000, moon=moon)
    xs = [f.data[2].x[0] for f in fig.frames]           # trail, dot, Moon dot, edge arrow, clock
    assert len(set(xs)) > 5 and xs == sorted(xs)       # the Moon moves, one way
    assert all(f.data[3].x[0] is None for f in fig.frames)
    assert "gray dot is the Moon" in fig.layout.meta["moon"]


def test_moon_off_the_chart_gets_an_arrow_at_the_edge(shown):
    from ui import flyby_ui
    path = flyby.to_flyby_plane(flyby.parse_vectors(VECTORS))
    moon = _moon_like(path, -380_000.0, 50_000.0)
    dot, edge = flyby_ui.moon_traces(moon, 0, 100_000)
    assert dot.x[0] is None
    assert edge.x[0] == pytest.approx(-90_000) and edge.marker.symbol == "arrow"
    assert edge.marker.angle == pytest.approx(np.degrees(np.arctan2(-380_000, 50_000)))
    assert "Moon this way" in edge.text[0]
    assert "off this chart" in flyby_ui.moon_words(path, moon, 100_000, path.attrs["ca_index"])


def test_home_chart_plays_without_a_moon_of_the_wrong_length(shown):
    from ui import flyby_ui
    path = flyby.to_flyby_plane(flyby.parse_vectors(VECTORS))
    moon = _moon_like(path, 0.0, 380_000.0).iloc[:5]
    fig = flyby_ui.home_animation(path, 40_000, "Test", extent=480_000, moon=moon)
    assert fig.layout.meta["moon"] == "" and len(fig.frames[0].data) == 3


def test_moon_on_circle_keeps_its_true_distance_and_direction():
    from ui import flyby_ui
    m = pd.DataFrame({"u": [3.0, 0.0], "v": [4.0, -1.0], "x": [0.0, 0.0], "y": [0.0, 0.0], "z": [10.0, 2.0]})
    out = flyby_ui.moon_on_circle(m)
    assert out["u"].tolist() == pytest.approx([6.0, 0.0]) and out["v"].tolist() == pytest.approx([8.0, -2.0])
