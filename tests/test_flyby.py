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
