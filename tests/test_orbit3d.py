import numpy as np
import pandas as pd
import pytest

import orbit3d

# Apophis, from JPL's Small-Body Database (epoch JD 2461200.5)
APOPHIS = dict(a=0.9223592206975018, e=0.1911492279663492, i=3.340996879880978,
               om=203.8936514240762, w=126.6795706895841, ma=175.3304026592739,
               n=1.112638115271892, epoch=2461200.5)


def test_kepler_solves():
    M = np.radians(np.array([0.0, 30, 175, 359]))
    for e in (0.0, 0.2, 0.9):
        E = orbit3d.solve_kepler(M, e)
        assert np.allclose(E - e * np.sin(E), M, atol=1e-10)


def test_orbit_size_and_shape():
    path = orbit3d.orbit_path(APOPHIS["a"], APOPHIS["e"], APOPHIS["i"], APOPHIS["om"], APOPHIS["w"])
    r = np.linalg.norm(path, axis=1)
    assert r.min() == pytest.approx(APOPHIS["a"] * (1 - APOPHIS["e"]), rel=1e-4)    # perihelion
    assert r.max() == pytest.approx(APOPHIS["a"] * (1 + APOPHIS["e"]), rel=1e-4)    # aphelion


def test_earth_is_about_1_au_away():
    r = np.linalg.norm(orbit3d.earth_position(2461200.5))
    assert 0.98 < r < 1.02


def test_apophis_2029_is_near_earth_in_the_simple_model():
    jd = orbit3d.jd_from_timestamp(pd.Timestamp("2029-04-13 21:46"))
    gap = np.linalg.norm(orbit3d.position_at(APOPHIS, jd) - orbit3d.earth_position(jd))
    # JPL puts it at 38,000 km (0.00025 AU); a two-body model a few years out is rougher
    assert gap < 0.01


def test_closest_points():
    a = np.array([[0, 0, 0], [1, 0, 0]], float)
    b = np.array([[1, 0.5, 0], [5, 5, 5]], float)
    p, q, d = orbit3d.closest_points(a, b)
    assert d == pytest.approx(0.5) and list(p) == [1, 0, 0]
