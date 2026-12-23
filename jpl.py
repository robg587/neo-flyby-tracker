"""JPL data: the close approach list, impact risk, hazard status and measured sizes.

All from JPL's Solar System Dynamics APIs (ssd-api.jpl.nasa.gov). No key needed.

Why JPL is the main source. Within 0.2 AU, JPL's close approach database (CAD) is the
complete list, computed from JPL's current orbits. NASA's NeoWs feed comes from the same
orbit work but lags behind it. In Nov and Dec 2026, CAD listed 37 passes closer than the
Moon and NeoWs had none of them. NeoWs also kept outdated names for asteroids JPL had
merged, and older orbits for some (one pass time was 11 hours off). NeoWs stays in the app
as a cross-check (crosscheck.py).

JPL's APIs share the same names, so JPL to JPL joins are exact: Sentry and the removed list
on the primary designation ('des'), the hazard and albedo lists on the full name.
"""
import json
import logging
import math
import re
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

from neo import CACHE_DIR, LUNAR_DISTANCE_KM, atomic_write, clean_name, make_session, today_utc

log = logging.getLogger(__name__)

CAD_URL = "https://ssd-api.jpl.nasa.gov/cad.api"
SENTRY_URL = "https://ssd-api.jpl.nasa.gov/sentry.api"
SBDB_QUERY_URL = "https://ssd-api.jpl.nasa.gov/sbdb_query.api"
AU_KM = 149_597_870.7
# JPL stores close approaches out to about 0.2 AU for every asteroid. Beyond that its
# list is partial, so the app covers passes inside 0.2 AU (about 78 lunar distances).
MAX_DIST_AU = 0.2
ALBEDO_DARK, ALBEDO_BRIGHT = 0.05, 0.25
# JPL stores passes near the Moon only out to 0.01 AU (about 1.5 million km).
MOON_MAX_DIST_AU = 0.01

# TAI minus UTC in seconds, from the date each leap second took effect (IERS Bulletin C).
# None has been added since 2017. If one is announced, add it here.
LEAP_SECONDS = [
    ("1972-01-01", 10), ("1972-07-01", 11), ("1973-01-01", 12), ("1974-01-01", 13),
    ("1975-01-01", 14), ("1976-01-01", 15), ("1977-01-01", 16), ("1978-01-01", 17),
    ("1979-01-01", 18), ("1980-01-01", 19), ("1981-07-01", 20), ("1982-07-01", 21),
    ("1983-07-01", 22), ("1985-07-01", 23), ("1988-01-01", 24), ("1990-01-01", 25),
    ("1991-01-01", 26), ("1992-07-01", 27), ("1993-07-01", 28), ("1994-07-01", 29),
    ("1996-01-01", 30), ("1997-07-01", 31), ("1999-01-01", 32), ("2006-01-01", 33),
    ("2009-01-01", 34), ("2012-07-01", 35), ("2015-07-01", 36), ("2017-01-01", 37),
]
_LEAP_T = pd.to_datetime([d for d, _ in LEAP_SECONDS], utc=True).as_unit("ns").asi8
_LEAP_S = np.array([s for _, s in LEAP_SECONDS], dtype=float)
TT_MINUS_TAI = 32.184


def tdb_to_utc(times):
    """Convert TDB times (a tz-aware Series labeled UTC) to real UTC.

    TDB minus UTC is 32.184 s plus the leap seconds so far: 69.184 s since 2017. TDB and
    TT differ by under 2 ms, which is ignored. Before 1972 UTC had no leap seconds, so
    10 s is used there, close enough at the one minute precision JPL gives.
    """
    t = pd.Series(pd.to_datetime(times, utc=True)).dt.as_unit("ns")
    ns = t.astype("int64").to_numpy()
    idx = np.searchsorted(_LEAP_T, ns, side="right") - 1
    leap = np.where(idx >= 0, _LEAP_S[np.clip(idx, 0, None)], 10.0)
    out = pd.to_datetime(ns - np.round((TT_MINUS_TAI + leap) * 1e9).astype("int64"), utc=True, unit="ns")
    return pd.Series(out, index=getattr(times, "index", None))


# Comet designations have a letter and a slash: 'P/2021 N1', '169P/NEAT', 'C/2023 A3'.
# 'A/' is an asteroid on a comet-like orbit, and 'I/' an interstellar object.
_KIND = re.compile(r"(?:^|\d|\s)([PCDXIA])/")


def horizons_id(des):
    """The ID Horizons needs. It finds provisional designations like '2026 XC10' as they are,
    but not a bare asteroid number, so numbered asteroids get JPL's SPK-ID: 20000000 plus the
    number (Apophis, 99942, is 20099942)."""
    des = str(des).strip()
    return str(20_000_000 + int(des)) if des.isdigit() else des


def object_kind(full_name):
    m = _KIND.search(str(full_name).strip())
    if not m:
        return "Asteroid"
    return {"A": "Asteroid", "I": "Interstellar object"}.get(m.group(1), "Comet")


# JPL's orbit classes, in plain words. Keyed by JPL's class code.
ORBIT_CLASSES = {
    "IEO": "Atira orbit. It stays entirely inside Earth's orbit.",
    "ATE": "Aten orbit. It crosses Earth's orbit but spends most of its time inside it, closer to the Sun.",
    "APO": "Apollo orbit. It crosses Earth's orbit but spends most of its time outside it.",
    "AMO": "Amor orbit. It comes near Earth's orbit from outside without crossing it.",
    "MCA": "Mars-crossing orbit. It crosses the orbit of Mars.",
    "IMB": "Inner main belt. It orbits in the inner part of the asteroid belt, between Mars and Jupiter.",
    "MBA": "Main belt. It orbits in the asteroid belt, between Mars and Jupiter.",
    "OMB": "Outer main belt. It orbits in the outer part of the asteroid belt, between Mars and Jupiter.",
    "TJN": "Jupiter Trojan. It shares Jupiter's orbit around the Sun.",
    "CEN": "Centaur. It orbits among the giant planets.",
    "TNO": "Trans-Neptunian object. It orbits beyond Neptune.",
    "JFc": "Jupiter-family comet. A comet that goes around the Sun in less than 20 years.",
    "JFC": "Jupiter-family comet. A comet that goes around the Sun in less than 20 years.",
    "HTC": "Halley-type comet. A comet that goes around the Sun in 20 to 200 years.",
    "ETc": "Encke-type comet. A short-period comet whose orbit stays inside Jupiter's.",
    "CTc": "Chiron-type comet. A comet whose orbit lies mostly beyond Jupiter.",
    "COM": "Comet on a long orbit, more than 200 years around the Sun.",
    "PAR": "Parabolic orbit. It is on its way out of the solar system, or very nearly.",
    "HYP": "Hyperbolic orbit. It is not bound to the Sun and will leave the solar system.",
}


# JPL's orbit condition code, 0 to 9. It measures how uncertain the orbit is along its path.
ORBIT_QUALITY = {0: "excellent", 1: "excellent", 2: "very good", 3: "good", 4: "fair",
                 5: "fair", 6: "poor", 7: "poor", 8: "very poor", 9: "very poor"}


def orbit_quality_label(code):
    try:
        c = int(str(code).strip()[:1])
    except (TypeError, ValueError):
        return ""
    return f"{c} ({ORBIT_QUALITY[c]})" if c in ORBIT_QUALITY else ""


def likely_effect(size_m):
    """What an impact of this size would likely do, in a few words. The bands follow the ones
    NASA's planetary defense office uses: under about 25 m most of the object breaks up high
    in the air, 140 m and up is the size the hazardous rule is set at, 1 km and up global."""
    if size_m is None or not np.isfinite(size_m):
        return ""
    if size_m < 25:
        return "would mostly break up high in the atmosphere"
    if size_m < 140:
        return "could cause local damage"
    if size_m < 1000:
        return "could cause regional damage"
    return "could have global effects"


# Familiar things, by their longest dimension in metres. Asteroids are rough lumps, so "the
# size of" compares the asteroid's width with each thing's length or height.
SIZE_REFERENCES = (
    (4.5, "a car"),
    (12, "a bus"),
    (24, "a tennis court"),
    (30, "a blue whale"),
    (46, "the Statue of Liberty"),
    (70, "a jumbo jet"),
    (110, "a football field"),
    (169, "the Washington Monument"),
    (330, "the Eiffel Tower"),
    (443, "the Empire State Building"),
)


def size_comparison(size_m):
    """A familiar thing of about the same size: the nearest one on a log scale, so the match
    is within about 30% in the range covered. Bigger than about 600 m is given in km."""
    if size_m is None or not np.isfinite(size_m) or size_m <= 0:
        return ""
    if size_m >= 600:
        return f"about {size_m / 1000:.1f} km across"
    ref, thing = min(SIZE_REFERENCES, key=lambda r: abs(np.log(size_m / r[0])))
    return f"about the size of {thing}"


def found_label(days):
    """Days from first sighting to closest approach, as words."""
    if days is None or not np.isfinite(days):
        return ""
    d = int(days)
    if d == 0:
        return "same day"
    when = "before" if d > 0 else "after"
    d = abs(d)
    if d >= 730:
        return f"{d / 365.25:.0f} years {when}"
    if d >= 60:
        return f"{d / 30.44:.0f} months {when}"
    return f"{d} day{'s' if d != 1 else ''} {when}"


def size_from_h(h, albedo):
    """Diameter estimate in meters from absolute magnitude H and an assumed albedo.
    D(km) = 1329 / sqrt(albedo) * 10^(-H/5). The same formula NeoWs uses."""
    if h is None or not math.isfinite(h):
        return float("nan")
    return 1329 / math.sqrt(albedo) * 10 ** (-h / 5) * 1000


def parse_time_sigma(text):
    """CAD's 3-sigma time uncertainty, '< 00:01', '00:12' (hh:mm) or '2_03:15' (d_hh:mm),
    as minutes. '< 00:01' means under a minute and gives 0.5. None if it can't be read."""
    if not text:
        return None
    below = "<" in str(text)
    t = str(text).replace("<", "").strip()
    days = 0
    try:
        if "_" in t:
            d, t = t.split("_", 1)
            days = int(d)
        hh, mm = t.split(":")
        minutes = days * 1440 + int(hh) * 60 + int(mm)
        return minutes - 0.5 if below else minutes
    except ValueError:
        return None


def format_minutes(m):
    if m is None or not math.isfinite(m):
        return ""
    if m < 1:
        return "under 1 min"
    if m < 60:
        return f"{m:.0f} min"
    if m < 1440:
        return f"{m / 60:.1f} hours"
    return f"{m / 1440:.1f} days"


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _get_json(url, params, session, label, cache=True, expect_data=True):
    """GET JSON from JPL, cached to disk once per UTC day when cache is True."""
    cache_file = CACHE_DIR / f"jpl_{label}_{today_utc()}.json"
    if cache and cache_file.exists():
        return json.loads(cache_file.read_text())
    try:
        r = (session or make_session()).get(url, params=params, timeout=60)
    except requests.RequestException as e:
        log.warning("JPL %s request failed: %s", label, type(e).__name__)
        raise RuntimeError(f"Could not reach JPL for {label} data ({type(e).__name__}).") from None
    if not r.ok:
        log.warning("JPL %s returned HTTP %s", label, r.status_code)
        raise RuntimeError(f"JPL returned an error ({r.status_code}) for {label} data.")
    payload = r.json()
    if expect_data and "data" not in payload and str(payload.get("count", "")) != "0":
        # e.g. {"message": "...", "code": "400"}; never treat that as an empty list
        raise RuntimeError(f"JPL's {label} answer was not in the expected format. {payload.get('message', '')}")
    if cache:
        CACHE_DIR.mkdir(exist_ok=True)
        atomic_write(cache_file, json.dumps(payload))
    return payload


CAD_COLUMNS = [
    "des", "full_name", "name", "orbit_id", "approach_time", "date", "miss_km", "miss_ld",
    "miss_min_ld", "miss_max_ld", "speed_kms", "speed_inf_kms", "time_sigma_min", "h_mag",
    "diameter_measured_m", "diameter_sigma_m",
]


def fetch_close_approaches(start, end, session=None, body="Earth", des=None):
    """Every pass within 0.2 AU of Earth, start to end with both days included, from JPL's
    close approach database. One call covers the whole range. Comets are included.

    body="Moon" lists passes near the Moon instead (JPL keeps those out to 0.01 AU).
    des limits the list to one object, for its full history and future.

    Times are TDB, JPL's time scale, about a minute ahead of UTC. Distances come with
    JPL's 3-sigma minimum and maximum, sizes with JPL's measured diameter where known.
    """
    params = {
        "date-min": start.isoformat(),
        "date-max": f"{end.isoformat()}T23:59:59",   # JPL needs seconds; include the whole last day
        "dist-max": str(MOON_MAX_DIST_AU if body == "Moon" else MAX_DIST_AU),
        "fullname": "true",
        "diameter": "true",
    }
    if body != "Earth":
        params["body"] = body
    if des:
        params["des"] = des
    label = f"cad_{body}_{start}_{end}" + ("_" + re.sub(r"\W", "_", des) if des else "")
    # Ranges that reach today or later change as JPL refines orbits and finds new
    # asteroids, so only fully past ranges are cached (for the rest of the UTC day).
    payload = _get_json(CAD_URL, params, session, label, cache=end < today_utc())
    fields = payload.get("fields", [])
    rows = []
    for rec in payload.get("data", []):
        r = dict(zip(fields, rec))
        dist = _num(r.get("dist"))
        if dist is None:
            continue
        full = str(r.get("fullname") or r["des"]).strip()
        d_km, sig_km = _num(r.get("diameter")), _num(r.get("diameter_sigma"))
        when = datetime.strptime(r["cd"], "%Y-%b-%d %H:%M").replace(tzinfo=timezone.utc)
        rows.append({
            "des": r["des"],
            "full_name": full,                 # JPL's exact form, used for joins
            "name": clean_name(full),          # for display: '(2026 VE3)' becomes '2026 VE3'
            "orbit_id": r.get("orbit_id"),
            "approach_time": when,
            "date": when.date().isoformat(),
            "miss_km": dist * AU_KM,
            "miss_ld": dist * AU_KM / LUNAR_DISTANCE_KM,
            "miss_min_ld": (_num(r.get("dist_min")) or dist) * AU_KM / LUNAR_DISTANCE_KM,
            "miss_max_ld": (_num(r.get("dist_max")) or dist) * AU_KM / LUNAR_DISTANCE_KM,
            "speed_kms": _num(r.get("v_rel")),
            "speed_inf_kms": _num(r.get("v_inf")),
            "time_sigma_min": parse_time_sigma(r.get("t_sigma_f")),
            "h_mag": _num(r.get("h")),
            "diameter_measured_m": d_km * 1000 if d_km is not None else None,
            "diameter_sigma_m": sig_km * 1000 if sig_km is not None else None,
        })
    expected = int(payload.get("count", len(rows)))
    if expected != len(rows):
        raise RuntimeError(f"JPL listed {expected} passes but only {len(rows)} could be read.")
    df = pd.DataFrame(rows, columns=CAD_COLUMNS)
    df["approach_time"] = pd.to_datetime(df["approach_time"], utc=True)
    return df


def fetch_sentry(session=None):
    """Every object on JPL's Sentry impact monitoring list, with its risk numbers."""
    payload = _get_json(SENTRY_URL, {}, session, "sentry")
    rows = [{
        "des": d.get("des"),
        "impact_prob": _num(d.get("ip")),          # cumulative impact probability
        "palermo_cum": _num(d.get("ps_cum")),       # Palermo scale, log10 of risk vs background
        "torino_max": _num(d.get("ts_max")),        # Torino scale, 0 to 10
        "impact_years": d.get("range"),             # years with possible impacts
        "diameter_m": (_num(d.get("diameter")) or float("nan")) * 1000,   # Sentry's size estimate
    } for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["des", "impact_prob", "palermo_cum", "torino_max", "impact_years", "diameter_m"])


def fetch_sentry_removed(session=None):
    """Objects JPL has taken off the Sentry list, with the date."""
    payload = _get_json(SENTRY_URL, {"removed": "1"}, session, "sentry_removed")
    rows = [{"des": d.get("des"), "removed": str(d.get("removed", ""))[:10]} for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["des", "removed"])


SBDB_URL = "https://ssd-api.jpl.nasa.gov/sbdb.api"
MAX_LOOKUPS = 10


def current_designations(names, session=None):
    """Ask JPL for the current primary designation of a few names, e.g. '2026 GF' gives
    '2001 MS3' because JPL found they are the same asteroid. Used only for the handful of
    NeoWs passes that don't match anything else. Capped at MAX_LOOKUPS calls, made one at
    a time, and cached for the day. Returns {name: designation} for names JPL resolves."""
    out = {}
    for name in list(dict.fromkeys(names))[:MAX_LOOKUPS]:
        label = "lookup_" + "".join(c if c.isalnum() else "_" for c in name)
        try:
            payload = _get_json(SBDB_URL, {"sstr": name}, session, label, expect_data=False)
        except RuntimeError:
            continue
        des = (payload.get("object") or {}).get("des")
        if des:
            out[name] = des
    return out


def _sbdb_query(params, session, label):
    payload = _get_json(SBDB_QUERY_URL, params, session, label)
    fields = payload.get("fields", [])
    df = pd.DataFrame(payload.get("data", []), columns=fields)
    if "full_name" in df:
        df["full_name"] = df["full_name"].astype(str).str.strip()
    return df


def count_neos(session=None):
    """How many near Earth asteroids JPL knows: all of them, those bright enough to be about
    1 km or wider (H under 17.75) and those about 140 m or wider (H under 22). Sizes are judged
    from brightness, as NASA's survey goals are."""
    out = {}
    for key, rule in (("all", None), ("km", "H|LT|17.75"), ("big", "H|LT|22")):
        params = {"fields": "pdes", "sb-group": "neo", "sb-kind": "a", "limit": "1"}
        if rule:
            params["sb-cdata"] = json.dumps({"AND": [rule]})
        out[key] = int(_get_json(SBDB_QUERY_URL, params, session, f"neo_count_{key}").get("count", 0))
    return out


def fetch_hazardous(session=None):
    """JPL's current list of potentially hazardous asteroids, as a set of full names. Read from
    the orbit info query, which carries JPL's hazard flag. A separate query for the hazardous
    group took about 4.6 seconds against 1.8 for this one, and the first visit waited on it."""
    info = fetch_orbit_info(session)
    return set(info.index[info["pha"] == "Y"]) if "pha" in info else set()


def fetch_names(session=None):
    """Every named asteroid or comet in JPL's database, as {name: (designation, is_neo)}, for
    suggesting the right spelling when a search finds nothing."""
    df = _sbdb_query({"fields": "name,pdes,neo", "sb-cdata": json.dumps({"AND": ["name|DF"]})},
                     session, "names")
    return {str(n).strip(): (str(d).strip(), str(neo) == "Y")
            for n, d, neo in zip(df["name"], df["pdes"], df["neo"]) if str(n).strip()}


def suggest_names(query, names, n=4):
    """Close spellings of query among names, near Earth objects first."""
    import difflib
    q = query.strip().title()
    if not q or not names:
        return []
    hits = difflib.get_close_matches(q, names.keys(), n=12, cutoff=0.72)
    hits.sort(key=lambda h: (not names[h][1], -difflib.SequenceMatcher(None, q, h).ratio()))
    return [(h, names[h][0]) for h in hits[:n]]


def fetch_albedo(session=None):
    """Measured albedo for every near Earth object that has one, keyed by full name."""
    df = _sbdb_query({"fields": "full_name,albedo", "sb-group": "neo",
                      "sb-cdata": json.dumps({"AND": ["albedo|DF"]})}, session, "albedo")
    return pd.to_numeric(df.set_index("full_name")["albedo"], errors="coerce")


def fetch_orbit_info(session=None):
    """For every near Earth object: first sighting, length of the observation record,
    number of observations used, JPL's orbit condition code and hazard flag. Keyed by full name."""
    df = _sbdb_query({"fields": "full_name,first_obs,last_obs,data_arc,condition_code,n_obs_used,pha",
                      "sb-group": "neo"}, session, "orbit_info")
    return df.drop_duplicates("full_name").set_index("full_name")


def search_name(name):
    """A name JPL's search accepts: '99942 Apophis (2004 MN4)' gives '99942', '(2011 TO)' gives
    '2011 TO'. Anything else is left as it is."""
    text = (name or "").strip()
    m = re.match(r"^(\d+)\s+.*\(.+\)$", text) or re.match(r"^(\d+)\s*\(.+\)$", text)
    if m:
        return m.group(1)
    m = re.match(r"^\((.+)\)$", text)
    return m.group(1).strip() if m else text


def lookup_object(name, session=None):
    """JPL's Small-Body Database entry for one object: names, orbit, discovery and
    physical data. Returns (entry, None), or (None, [(name, des), ...]) when the search
    matches several objects, or (None, []) when it matches nothing.

    JPL's full names, like '99942 Apophis (2004 MN4)' or '(2011 TO)', are what the app shows,
    but JPL's search rejects them, so they are cut to the number or the designation first."""
    name = search_name(name)
    label = "object_" + re.sub(r"\W", "_", name.strip())
    payload = _get_json(SBDB_URL, {"sstr": name.strip(), "phys-par": "1", "discovery": "1", "full-prec": "1"},
                        session, label, expect_data=False)
    if "object" in payload:
        return payload, None
    if "list" in payload:
        return None, [(x.get("name", ""), x.get("pdes", "")) for x in payload["list"]]
    return None, []


def fetch_sentry_object(des, session=None):
    """Sentry's detail for one object: a summary and its possible impact dates.
    Returns (summary, impacts DataFrame), ({"removed": date}, None) for an object taken off
    the list, or (None, None) for one that was never on it."""
    label = "sentry_" + re.sub(r"\W", "_", des)
    payload = _get_json(SENTRY_URL, {"des": des}, session, label, expect_data=False)
    if "summary" in payload:
        vi = pd.DataFrame(payload.get("data", []))
        for col in ("ip", "ps", "energy"):
            if col in vi:
                vi[col] = pd.to_numeric(vi[col], errors="coerce")
        return payload["summary"], vi
    if "removed" in payload:
        return {"removed": str(payload["removed"])[:10]}, None
    if "not found" in str(payload.get("error", "")):
        return None, None
    raise RuntimeError(f"JPL's Sentry answer for {des} was not in the expected format.")


def build(cad, sentry=None, removed=None, hazardous=None, albedo=None, orbit_info=None):
    """One row per pass with every column the dashboard uses.

    sentry, removed, hazardous and albedo may each be None when that source failed to
    load. The matching columns are then blank, never guessed.
    """
    df = cad.copy()
    for col in ("diameter_measured_m", "diameter_sigma_m", "h_mag", "speed_kms", "speed_inf_kms",
                "time_sigma_min"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["kind"] = df["full_name"].map(object_kind)
    comet = df["kind"] == "Comet"
    # A comet's brightness is mostly gas and dust, so it says nothing reliable about size.
    df.loc[comet, "h_mag"] = float("nan")
    df["approach_utc"] = tdb_to_utc(df["approach_time"])

    # estimated size from brightness, the same way NeoWs does it
    df["diameter_min_m"] = df["h_mag"].map(lambda h: size_from_h(h, ALBEDO_BRIGHT))
    df["diameter_max_m"] = df["h_mag"].map(lambda h: size_from_h(h, ALBEDO_DARK))
    df["diameter_mid_m"] = (df["diameter_min_m"] * df["diameter_max_m"]).pow(0.5)
    df["size_measured"] = df["diameter_measured_m"].notna()
    df["size_best_m"] = df["diameter_measured_m"].where(df["size_measured"], df["diameter_mid_m"])
    df["albedo"] = df["full_name"].map(albedo) if albedo is not None else float("nan")
    df["albedo"] = pd.to_numeric(df["albedo"], errors="coerce")

    # None means "unknown", not "not hazardous"
    df["hazardous"] = df["full_name"].isin(hazardous) if hazardous is not None else False
    df.attrs["hazard_known"] = hazardous is not None

    # orbit quality and first sighting; blank when that list failed to load
    info = orbit_info if orbit_info is not None else pd.DataFrame()
    get = lambda col: df["full_name"].map(info[col]) if col in info else pd.Series(None, index=df.index)
    df["first_obs"] = pd.to_datetime(get("first_obs"), errors="coerce")
    # JPL leaves the arc blank for very short records, so fall back to last minus first sighting
    span = (pd.to_datetime(get("last_obs"), errors="coerce") - df["first_obs"]).dt.days
    df["data_arc_days"] = pd.to_numeric(get("data_arc"), errors="coerce").fillna(span)
    df["n_obs_used"] = pd.to_numeric(get("n_obs_used"), errors="coerce")
    df["condition_code"] = pd.to_numeric(get("condition_code").astype(str).str[:1], errors="coerce")
    df["orbit_quality"] = df["condition_code"].map(orbit_quality_label)
    ca_day = df["approach_utc"].dt.tz_localize(None).dt.normalize()
    df["found_days_before"] = (ca_day - df["first_obs"]).dt.days
    df["found"] = df["found_days_before"].map(found_label)

    if sentry is not None:
        df = df.merge(sentry.drop(columns="diameter_m", errors="ignore").drop_duplicates("des"), on="des", how="left")
    else:
        for col in ("impact_prob", "palermo_cum", "torino_max", "impact_years"):
            df[col] = None
    for col in ("impact_prob", "palermo_cum", "torino_max"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["on_sentry_list"] = df["impact_prob"].notna()
    df["sentry_status"] = df["on_sentry_list"].map({True: "On list", False: ""})
    if removed is not None and not removed.empty:
        gone = removed.drop_duplicates("des").set_index("des")["removed"]
        when = df["des"].map(gone)
        was = when.notna() & ~df["on_sentry_list"]
        df.loc[was, "sentry_status"] = "Removed " + when[was]

    df["jpl_url"] = "https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=" + df["des"].str.replace(" ", "%20")
    df["time_sigma"] = df["time_sigma_min"].map(format_minutes)
    return df.sort_values("size_best_m", ascending=False).reset_index(drop=True)
