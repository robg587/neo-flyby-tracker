"""The flyby view: one pass drawn to scale around Earth, from JPL Horizons position data.

Horizons gives the object's position relative to Earth's center every few minutes. A pass
near Earth stays close to one flat plane, the plane through Earth's center that holds the
object's position and motion at closest approach. Drawing the path in that plane, seen
from straight above, keeps every distance true. Seen from any other angle, a pass can look
closer or farther than it was.
"""
import math

import numpy as np
import pandas as pd

import jpl
from neo import LUNAR_DISTANCE_KM

EARTH_RADIUS_KM = 6_371
GEO_RADIUS_KM = 42_164          # geostationary satellites, 35,786 km above the equator
MAX_HALF_SPAN_DAYS = 20


def half_span_seconds(miss_km, speed_kms):
    """How long either side of closest approach to draw: long enough for the path to reach
    four times the miss distance, and at least two lunar distances."""
    reach = max(4 * miss_km, 2 * LUNAR_DISTANCE_KM)
    return min(reach / max(speed_kms, 0.5), MAX_HALF_SPAN_DAYS * 86400)


def fetch_vectors(spkid, center_tdb, half_span_s, intervals=240, session=None, command=None):
    """Positions (km) and velocities (km/s) relative to Earth's center, from Horizons.
    center_tdb is a naive or UTC-labeled datetime on the TDB scale, as JPL lists it.
    command replaces the small body lookup, e.g. "301" for the Moon."""
    start = pd.Timestamp(center_tdb).tz_localize(None) - pd.Timedelta(seconds=half_span_s)
    stop = pd.Timestamp(center_tdb).tz_localize(None) + pd.Timedelta(seconds=half_span_s)
    q = lambda v: f"'{v}'"
    params = {
        "format": "json", "COMMAND": q(command or f"DES={spkid};"), "OBJ_DATA": "NO", "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "VECTORS", "CENTER": q("500@399"), "TIME_TYPE": "TDB",
        "START_TIME": q(start.strftime("%Y-%m-%d %H:%M:%S")),
        "STOP_TIME": q(stop.strftime("%Y-%m-%d %H:%M:%S")),
        "STEP_SIZE": q(str(intervals)),          # a bare number means that many equal steps
        "VEC_TABLE": q("2"), "OUT_UNITS": q("KM-S"), "VEC_CORR": "NONE", "CSV_FORMAT": "YES",
    }
    label = "vectors_" + "_".join(str(v) for v in (command or spkid, start.strftime("%Y%m%d%H%M%S"),
                                                   int(half_span_s), intervals))
    label = "".join(c if c.isalnum() else "_" for c in label)
    payload = jpl._get_json("https://ssd.jpl.nasa.gov/api/horizons.api", params, session, label,
                            expect_data=False)
    return parse_vectors(payload.get("result", ""))


def parse_vectors(text):
    if "$$SOE" not in text:
        msg = " ".join(text.strip().splitlines()[-3:])[:300]
        raise RuntimeError(f"Horizons did not return positions. {msg}")
    body = text.split("$$SOE", 1)[1].split("$$EOE", 1)[0]
    rows = []
    for ln in body.strip().splitlines():
        c = [x.strip() for x in ln.split(",")]
        if len(c) < 8:
            continue
        when = pd.to_datetime(c[1].replace("A.D. ", ""), format="%Y-%b-%d %H:%M:%S.%f")
        rows.append([when] + [float(x) for x in c[2:8]])
    return pd.DataFrame(rows, columns=["time_tdb", "x", "y", "z", "vx", "vy", "vz"])


def to_flyby_plane(vec):
    """Add u and v (km): the path in its own plane, Earth at the center. u points from
    Earth toward the closest approach point and v along the motion there."""
    r = vec[["x", "y", "z"]].to_numpy()
    v = vec[["vx", "vy", "vz"]].to_numpy()
    dist = np.linalg.norm(r, axis=1)
    i = int(np.argmin(dist))
    u_hat = r[i] / dist[i]
    w = v[i] - np.dot(v[i], u_hat) * u_hat       # motion at closest approach, across u
    v_hat = w / np.linalg.norm(w)
    out = vec.copy()
    out["u"], out["v"] = r @ u_hat, r @ v_hat
    out["dist_km"] = dist
    out["off_plane_km"] = np.abs(r @ np.cross(u_hat, v_hat))
    out["speed_kms"] = np.linalg.norm(v, axis=1)
    out.attrs["ca_index"] = i
    out.attrs["u_hat"], out.attrs["v_hat"] = u_hat, v_hat
    return out


def project(vec, plane):
    """Another body's positions (from fetch_vectors) laid onto plane's u, v axes, the flyby
    plane from to_flyby_plane. Adds dist_km, its true distance from Earth's center, and
    off_plane_km, how far above or below the flyby plane it really is."""
    r = vec[["x", "y", "z"]].to_numpy()
    u_hat, v_hat = plane.attrs["u_hat"], plane.attrs["v_hat"]
    out = vec.copy()
    out["u"], out["v"] = r @ u_hat, r @ v_hat
    out["dist_km"] = np.linalg.norm(r, axis=1)
    out["off_plane_km"] = np.abs(r @ np.cross(u_hat, v_hat))
    return out


def frame_indices(n, frames=90):
    """About `frames` evenly spaced row numbers from 0 to n - 1, both ends included."""
    if n <= frames:
        return list(range(n))
    return sorted(set(np.linspace(0, n - 1, frames).round().astype(int).tolist()))


def bend_degrees(path):
    """How far Earth's gravity turned the path, from the first to the last point drawn."""
    a = path[["vx", "vy", "vz"]].iloc[0].to_numpy()
    b = path[["vx", "vy", "vz"]].iloc[-1].to_numpy()
    cos = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def circle(radius, n=181):
    t = np.linspace(0, 2 * np.pi, n)
    return radius * np.cos(t), radius * np.sin(t)
