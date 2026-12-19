"""Add JPL data to the NeoWs feed: Sentry impact risk and measured diameters.

Both come from JPL's Solar System Dynamics APIs (ssd-api.jpl.nasa.gov). No key needed.
Each source is one call that returns the whole list, cached once per UTC day.
"""
import json
import re

import pandas as pd
import requests

from neo import CACHE_DIR, make_session, today_utc

SENTRY_URL = "https://ssd-api.jpl.nasa.gov/sentry.api"
SBDB_QUERY_URL = "https://ssd-api.jpl.nasa.gov/sbdb_query.api"
PROVISIONAL = re.compile(r"^\d{4} ([A-Z]{1,2}\d*|[PT]-[L123])$")


def designation_key(name):
    """A key both NASA and JPL agree on.

    NeoWs and JPL number their IDs differently (NeoWs '2033342' is JPL '20033342'),
    so join on the designation instead. A numbered asteroid like '33342 (1998 WT24)'
    or '101955 Bennu (1999 RQ36)' becomes '33342'. An unnumbered one like
    '(2011 TO)' becomes '2011 TO'.
    """
    name = str(name).strip()
    inner = name[1:-1].strip() if name.startswith("(") and name.endswith(")") else name
    # provisional designations start with a year, so check for them before numbers:
    # '2015 MN116', '2011 TO', or old survey ones like '6344 P-L'
    if PROVISIONAL.match(inner):
        return inner
    m = re.match(r"^(\d+)(?=\s|$)", inner)
    if m:
        return m.group(1)
    return inner


def _get_json(url, params, session, label):
    """One cached GET per source per UTC day. JPL asks for no parallel requests, so we keep it to one."""
    CACHE_DIR.mkdir(exist_ok=True)
    cache_file = CACHE_DIR / f"jpl_{label}_{today_utc()}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text())
    try:
        r = (session or make_session()).get(url, params=params, timeout=60)
    except requests.RequestException as e:
        raise RuntimeError(f"Could not reach JPL for {label} data ({type(e).__name__}).") from None
    if not r.ok:
        raise RuntimeError(f"JPL returned an error ({r.status_code}) for {label} data.")
    payload = r.json()
    cache_file.write_text(json.dumps(payload))
    return payload


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fetch_sentry(session=None):
    """Every object on JPL's Sentry impact monitoring list, with its risk numbers."""
    payload = _get_json(SENTRY_URL, {}, session, "sentry")
    rows = [{
        "key": designation_key(d.get("des", "")),
        "impact_prob": _num(d.get("ip")),          # cumulative impact probability
        "palermo_cum": _num(d.get("ps_cum")),       # Palermo scale, log10 risk vs background
        "torino_max": _num(d.get("ts_max")),        # Torino scale 0 to 10
        "impact_years": d.get("range"),             # years with possible impacts
        "n_impacts": d.get("n_imp"),                # number of possible impact scenarios
    } for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["key", "impact_prob", "palermo_cum", "torino_max",
                                       "impact_years", "n_impacts"])


def fetch_measured(session=None):
    """Every near Earth object with a diameter in JPL's Small-Body Database.

    These come from published measurements (many from the NEOWISE infrared survey, others
    from radar, spacecraft and other methods), not from the brightness formula NeoWs uses.
    """
    params = {
        "fields": "full_name,diameter,diameter_sigma,albedo",
        "sb-group": "neo",
        "sb-cdata": json.dumps({"AND": ["diameter|DF"]}),  # DF = diameter is defined
    }
    payload = _get_json(SBDB_QUERY_URL, params, session, "measured")
    fields = payload.get("fields", [])
    rows = []
    for rec in payload.get("data", []):
        r = dict(zip(fields, rec))
        d_km = _num(r.get("diameter"))
        if d_km is None:
            continue
        sigma_km = _num(r.get("diameter_sigma"))
        rows.append({
            "key": designation_key(r.get("full_name", "")),
            "diameter_measured_m": d_km * 1000,
            "diameter_sigma_m": sigma_km * 1000 if sigma_km is not None else None,
            "albedo": _num(r.get("albedo")),
        })
    return pd.DataFrame(rows, columns=["key", "diameter_measured_m", "diameter_sigma_m", "albedo"])


def enrich(df, session=None, sentry=None, measured=None):
    """Join JPL data onto the NeoWs rows. Never fails: returns (df, list of warnings).

    sentry and measured are optional zero argument functions that return the JPL tables.
    The dashboard passes its own cached versions so a failed call is not cached.
    """
    df = df.copy()
    df["key"] = df["name"].map(designation_key)
    warnings = []
    loaded = set()
    session = session or make_session()
    sentry = sentry or (lambda: fetch_sentry(session))
    measured = measured or (lambda: fetch_measured(session))

    for label, fetch in (("Sentry impact risk", sentry), ("measured size", measured)):
        try:
            extra = fetch().drop_duplicates("key")
            df = df.merge(extra, on="key", how="left")
            loaded.add(label)
        except Exception as e:  # the dashboard still works on NeoWs data alone
            warnings.append(f"Could not load {label} from JPL. {e}")

    for col in ("impact_prob", "palermo_cum", "torino_max", "n_impacts",
                "diameter_measured_m", "diameter_sigma_m", "albedo"):
        # always numeric, even when JPL was down and the column had to be made up
        df[col] = pd.to_numeric(df[col], errors="coerce") if col in df else float("nan")
    if "impact_years" not in df:
        df["impact_years"] = None
    # JPL's live list is the source of truth. NeoWs's own flag can lag behind it
    # (objects get removed from Sentry as new observations rule impacts out),
    # so only fall back to that flag when JPL could not be reached.
    if "Sentry impact risk" in loaded:
        df["on_sentry_list"] = df["impact_prob"].notna()
    else:
        df["on_sentry_list"] = df["sentry"]
    df["size_measured"] = df["diameter_measured_m"].notna()
    df["size_best_m"] = df["diameter_measured_m"].where(df["size_measured"], df["diameter_mid_m"])
    df = df.sort_values("size_best_m", ascending=False).reset_index(drop=True)
    return df, warnings
