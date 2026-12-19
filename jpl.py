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
from datetime import datetime, timezone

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
    "miss_min_ld", "miss_max_ld", "speed_kms", "time_sigma_min", "h_mag",
    "diameter_measured_m", "diameter_sigma_m",
]


def fetch_close_approaches(start, end, session=None):
    """Every asteroid pass within 0.2 AU of Earth, start to end with both days included,
    from JPL's close approach database. One call covers the whole range.

    Times are TDB, JPL's time scale, about a minute ahead of UTC. Distances come with
    JPL's 3-sigma minimum and maximum, sizes with JPL's measured diameter where known.
    """
    params = {
        "date-min": start.isoformat(),
        "date-max": f"{end.isoformat()}T23:59:59",   # JPL needs seconds; include the whole last day
        "dist-max": str(MAX_DIST_AU),
        "fullname": "true",
        "diameter": "true",
    }
    # Ranges that reach today or later change as JPL refines orbits and finds new
    # asteroids, so only fully past ranges are cached (for the rest of the UTC day).
    payload = _get_json(CAD_URL, params, session, f"cad_{start}_{end}", cache=end < today_utc())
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
    } for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["des", "impact_prob", "palermo_cum", "torino_max", "impact_years"])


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


def fetch_hazardous(session=None):
    """JPL's current list of potentially hazardous asteroids, as a set of full names."""
    df = _sbdb_query({"fields": "full_name", "sb-group": "pha"}, session, "pha")
    return set(df["full_name"])


def fetch_albedo(session=None):
    """Measured albedo for every near Earth object that has one, keyed by full name."""
    df = _sbdb_query({"fields": "full_name,albedo", "sb-group": "neo",
                      "sb-cdata": json.dumps({"AND": ["albedo|DF"]})}, session, "albedo")
    return pd.to_numeric(df.set_index("full_name")["albedo"], errors="coerce")


def build(cad, sentry=None, removed=None, hazardous=None, albedo=None):
    """One row per pass with every column the dashboard uses.

    sentry, removed, hazardous and albedo may each be None when that source failed to
    load. The matching columns are then blank, never guessed.
    """
    df = cad.copy()
    for col in ("diameter_measured_m", "diameter_sigma_m", "h_mag", "speed_kms", "time_sigma_min"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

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

    if sentry is not None:
        df = df.merge(sentry.drop_duplicates("des"), on="des", how="left")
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
