"""Can I see it? Brightness and sky position from JPL Horizons (ssd.jpl.nasa.gov).

Horizons computes an ephemeris from JPL's current orbit: where the object is in the sky,
how bright it should look, and how far it sits from the Sun in the sky. With the
observer's location it also gives the object's height above the horizon and whether the
Sun is up. The brightness is a prediction from the object's absolute magnitude, so treat
it as a guide. Real asteroids often differ by half a magnitude or more.
"""
import math

import numpy as np
import pandas as pd

import jpl

HORIZONS_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
MIN_ELONGATION = 40     # degrees from the Sun; closer than this the sky is too bright
MIN_ALTITUDE = 15       # degrees above the horizon
DARK_SUN = {"", "A", "N"}   # Horizons' Sun markers for night, astronomical and nautical twilight


def _q(v):
    return f"'{v}'"


def ephemeris(spkid, start, stop, step="30 m", site=None, session=None):
    """Hourly or finer positions for one object, as seen from Earth's center or, with
    site=(lat, lon, alt_km), from a place on Earth. Times are UTC."""
    params = {
        "format": "json", "COMMAND": _q(f"DES={spkid};"), "OBJ_DATA": "NO", "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "OBSERVER", "START_TIME": _q(start.strftime("%Y-%m-%d %H:%M")),
        "STOP_TIME": _q(stop.strftime("%Y-%m-%d %H:%M")), "STEP_SIZE": _q(step),
        "QUANTITIES": _q("1,3,9,20,23,24"), "CSV_FORMAT": "YES", "ANG_FORMAT": "DEG",
        "TIME_DIGITS": "MINUTES",
    }
    if site:
        lat, lon, alt = site
        params.update({"CENTER": _q("coord@399"), "COORD_TYPE": "GEODETIC",
                       "SITE_COORD": _q(f"{lon:.4f},{lat:.4f},{alt:.3f}"),
                       "QUANTITIES": _q("1,3,4,9,20,23,24")})
    else:
        params["CENTER"] = _q("500@399")
    label = "horizons_" + "_".join(str(v) for v in (spkid, start.strftime("%Y%m%d%H%M"),
                                                    stop.strftime("%Y%m%d%H%M"), step, site))
    label = "".join(c if c.isalnum() else "_" for c in label)
    payload = jpl._get_json(HORIZONS_URL, params, session, label, expect_data=False)
    return parse(payload.get("result", ""))


def _col(header, *names):
    for n in names:
        for i, h in enumerate(header):
            if h.startswith(n):
                return i
    return None


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else np.nan
    except (TypeError, ValueError):
        return np.nan


def parse(text):
    """Read Horizons' CSV ephemeris out of its text answer."""
    if "$$SOE" not in text:
        # Horizons explains the problem in plain text; pass a short version on
        msg = " ".join(text.strip().splitlines()[-3:])[:300]
        raise RuntimeError(f"Horizons did not return an ephemeris. {msg}")
    head, body = text.split("$$SOE", 1)
    body = body.split("$$EOE", 1)[0]
    header_line = [ln for ln in head.splitlines() if "Date__(UT)" in ln][-1]
    header = [h.strip() for h in header_line.split(",")]
    i_ra, i_dec = _col(header, "R.A."), _col(header, "DEC")
    i_dra, i_ddec = _col(header, "dRA*cosD"), _col(header, "d(DEC)/dt")
    i_az, i_el = _col(header, "Azi"), _col(header, "Elev")
    i_mag = _col(header, "APmag", "T-mag")
    i_delta = _col(header, "delta")
    i_elong, i_phase = _col(header, "S-O-T"), _col(header, "S-T-O")
    rows = []
    for ln in body.strip().splitlines():
        c = [x.strip() for x in ln.split(",")]
        get = lambda i: _f(c[i]) if i is not None and i < len(c) else np.nan
        dra, ddec = get(i_dra), get(i_ddec)
        rows.append({
            "time_utc": pd.to_datetime(c[0], format="%Y-%b-%d %H:%M", utc=True),
            "sun": c[1] if len(c) > 1 else "",
            "ra_deg": get(i_ra), "dec_deg": get(i_dec),
            # dRA*cosD and d(DEC)/dt are arcsec per hour; total motion in arcsec per minute
            "rate_arcsec_min": math.hypot(dra, ddec) / 60 if np.isfinite(dra) and np.isfinite(ddec) else np.nan,
            "az_deg": get(i_az), "alt_deg": get(i_el),
            "mag": get(i_mag), "delta_au": get(i_delta),
            "elongation_deg": get(i_elong), "phase_deg": get(i_phase),
        })
    return pd.DataFrame(rows)


def equipment(mag):
    """Rough guide to what it takes to see an object this bright, as a sentence."""
    if not np.isfinite(mag):
        return "There is no brightness prediction."
    if mag <= 6:
        return "Under dark skies it should be visible to the naked eye."
    if mag <= 9:
        return "Binoculars should show it."
    if mag <= 12:
        return "A backyard telescope, about 8 inches (20 cm) or larger, should show it with a good star chart."
    if mag <= 15:
        return "A larger amateur telescope should show it."
    if mag <= 18:
        return "It needs a large amateur telescope with a camera."
    return "Only professional telescopes can see it."


def observable(eph, with_site):
    """Rows where it could be observed: far enough from the Sun in the sky, and with a
    location given, above the horizon while the Sun is down."""
    ok = eph["elongation_deg"] >= MIN_ELONGATION
    if with_site:
        ok &= (eph["alt_deg"] >= MIN_ALTITUDE) & eph["sun"].isin(DARK_SUN)
    return eph[ok & eph["mag"].notna()]


def summary(eph, with_site, step_min=30):
    """The brightest moment it can be observed, or None if never."""
    obs = observable(eph, with_site)
    if obs.empty:
        return None
    best = obs.loc[obs["mag"].idxmin()]
    return {"best": best, "hours": len(obs) * step_min / 60, "equipment": equipment(best["mag"])}
