"""Orbits around the Sun from JPL's orbital elements, for a 3D picture.

A plain two-body orbit: good for seeing the shape and tilt of an orbit and where it comes
near Earth's, not for exact positions. JPL's own numbers (close approach distance, MOID)
come from full calculations and are the ones to quote.
"""
import numpy as np

J2000 = 2451545.0          # Julian date of 2000-01-01 12:00 TT

# Earth (really the Earth-Moon barycenter), mean elements at J2000 and their rates per
# century, from JPL's "Approximate Positions of the Planets" (Standish), table 1.
EARTH = dict(a=1.00000261, e=0.01671123, i=-0.00001531, L=100.46457166,
             varpi=102.93768193, om=0.0, L_rate=35999.37244981, varpi_rate=0.32327364)


def solve_kepler(M, e, tol=1e-12):
    """Eccentric anomaly E (radians) from mean anomaly M (radians), for e < 1."""
    E = np.where(e < 0.8, M, np.pi)
    for _ in range(50):
        d = (E - e * np.sin(E) - M) / (1 - e * np.cos(E))
        E = E - d
        if np.all(np.abs(d) < tol):
            break
    return E


def _rotate(x, y, i, om, w):
    """Orbit plane to ecliptic (J2000), angles in degrees."""
    i, om, w = np.radians([i, om, w])
    cw, sw, co, so, ci, si = np.cos(w), np.sin(w), np.cos(om), np.sin(om), np.cos(i), np.sin(i)
    X = (cw * co - sw * so * ci) * x + (-sw * co - cw * so * ci) * y
    Y = (cw * so + sw * co * ci) * x + (-sw * so + cw * co * ci) * y
    Z = (sw * si) * x + (cw * si) * y
    return np.stack([X, Y, Z], axis=-1)


def position_from_E(a, e, i, om, w, E):
    x = a * (np.cos(E) - e)
    y = a * np.sqrt(1 - e * e) * np.sin(E)
    return _rotate(x, y, i, om, w)


def orbit_path(a, e, i, om, w, n=361):
    """Points around the whole orbit, in AU."""
    return position_from_E(a, e, i, om, w, np.linspace(0, 2 * np.pi, n))


def position_at(el, jd):
    """Where an object is at Julian date jd (TDB), from SBDB-style elements: a, e, i, om, w
    in AU and degrees, ma (degrees) at epoch, and n (degrees per day)."""
    M = np.radians((el["ma"] + el["n"] * (jd - el["epoch"])) % 360)
    return position_from_E(el["a"], el["e"], el["i"], el["om"], el["w"], solve_kepler(M, el["e"]))


def earth_elements(jd):
    T = (jd - J2000) / 36525
    varpi = EARTH["varpi"] + EARTH["varpi_rate"] * T
    return dict(a=EARTH["a"], e=EARTH["e"], i=EARTH["i"], om=EARTH["om"], w=varpi - EARTH["om"],
                M=(EARTH["L"] + EARTH["L_rate"] * T - varpi) % 360)


def earth_position(jd):
    el = earth_elements(jd)
    E = solve_kepler(np.radians(el["M"]), el["e"])
    return position_from_E(el["a"], el["e"], el["i"], el["om"], el["w"], E)


def earth_path(jd, n=361):
    el = earth_elements(jd)
    return orbit_path(el["a"], el["e"], el["i"], el["om"], el["w"], n)


def closest_points(path_a, path_b):
    """The nearest pair of points between two sampled orbits, and their distance (AU). A rough
    stand-in for JPL's MOID, used only to draw where the orbits come closest."""
    d = np.linalg.norm(path_a[:, None, :] - path_b[None, :, :], axis=2)
    i, j = np.unravel_index(np.argmin(d), d.shape)
    return path_a[i], path_b[j], float(d[i, j])


def jd_from_timestamp(ts):
    """Julian date from a pandas Timestamp (UTC or TDB; the difference is about a minute)."""
    return ts.to_julian_date() if ts.tzinfo is None else ts.tz_convert(None).to_julian_date()
