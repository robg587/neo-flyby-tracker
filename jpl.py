"""Add JPL data to the NeoWs feed: Sentry impact risk and measured diameters.

Both come from JPL's Solar System Dynamics APIs (ssd-api.jpl.nasa.gov). No key needed.
Each source is one call that returns the whole list, cached once per UTC day.
"""
import json

import pandas as pd
import requests

from neo import PROVISIONAL, CACHE_DIR, designation_key, designation_keys, make_session, today_utc  # noqa: F401

SENTRY_URL = "https://ssd-api.jpl.nasa.gov/sentry.api"
SBDB_QUERY_URL = "https://ssd-api.jpl.nasa.gov/sbdb_query.api"


def _match(df, table):
    """For each NeoWs row, the index of the matching JPL row, or None.

    Tries the row's keys in order. A key that points to two different JPL objects
    is ambiguous and never used.
    """
    lookup, ambiguous = {}, set()
    for idx, keys in table["keys"].items():
        for k in keys:
            if k in lookup and lookup[k] != idx:
                ambiguous.add(k)
            lookup.setdefault(k, idx)
    for k in ambiguous:
        lookup.pop(k, None)
    # build it by hand: pandas would turn "no match" (None) into NaN and the indexes into floats
    found = [next((lookup[k] for k in keys if k in lookup), None) for keys in df["keys"]]
    return pd.Series(found, index=df.index, dtype=object)


def _attach(df, table, columns):
    """Copy the matched JPL columns onto the NeoWs rows."""
    idx = _match(df, table)
    for col in columns:
        df[col] = [table.at[i, col] if i is not None else None for i in idx]
    return idx.notna()


def _get_json(url, params, session, label):
    """One cached GET per source per UTC day, so we go easy on JPL's servers."""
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
        # Sentry's 'des' is the number for numbered objects; 'fullname' adds the old designation
        "keys": list(dict.fromkeys(designation_keys(d.get("des", "")) + designation_keys(d.get("fullname", "")))),
        "impact_prob": _num(d.get("ip")),          # cumulative impact probability
        "palermo_cum": _num(d.get("ps_cum")),       # Palermo scale, log10 risk vs background
        "torino_max": _num(d.get("ts_max")),        # Torino scale 0 to 10
        "impact_years": d.get("range"),             # years with possible impacts
        "n_impacts": d.get("n_imp"),                # number of possible impact scenarios
    } for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["keys", "impact_prob", "palermo_cum", "torino_max",
                                       "impact_years", "n_impacts"])


def fetch_sentry_removed(session=None):
    """Objects JPL has taken off the Sentry list, with the date. New observations usually
    rule their impacts out. NeoWs's own Sentry flag can lag behind these removals."""
    payload = _get_json(SENTRY_URL, {"removed": "1"}, session, "sentry_removed")
    rows = [{"keys": designation_keys(d.get("des", "")), "removed": str(d.get("removed", ""))[:10]}
            for d in payload.get("data", [])]
    return pd.DataFrame(rows, columns=["keys", "removed"])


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
            "keys": designation_keys(r.get("full_name", "")),
            "diameter_measured_m": d_km * 1000,
            "diameter_sigma_m": sigma_km * 1000 if sigma_km is not None else None,
            "albedo": _num(r.get("albedo")),
        })
    return pd.DataFrame(rows, columns=["keys", "diameter_measured_m", "diameter_sigma_m", "albedo"])


SENTRY_COLS = ["impact_prob", "palermo_cum", "torino_max", "impact_years", "n_impacts"]
MEASURED_COLS = ["diameter_measured_m", "diameter_sigma_m", "albedo"]


def enrich(df, session=None, sentry=None, measured=None, removed=None):
    """Join JPL data onto the NeoWs rows. Never fails: returns (df, list of warnings).

    sentry, measured and removed are optional zero argument functions that return the JPL
    tables. The dashboard passes its own cached versions so a failed call is not cached.
    """
    dupes = df.attrs.get("duplicates_removed", 0)
    df = df.copy()
    df["keys"] = df["name"].map(designation_keys)
    warnings = []
    session = session or make_session()
    sentry = sentry or (lambda: fetch_sentry(session))
    measured = measured or (lambda: fetch_measured(session))
    removed = removed or (lambda: fetch_sentry_removed(session))

    def load(fetch, what):
        try:
            return fetch()
        except Exception as e:  # the dashboard still works on NeoWs data alone
            warnings.append(f"Could not load {what} from JPL, so it is left out. {e}")
            return None

    live = load(sentry, "the Sentry impact risk list")
    on_live = _attach(df, live, SENTRY_COLS) if live is not None else pd.Series(False, index=df.index)
    sizes = load(measured, "measured sizes")
    if sizes is not None:
        _attach(df, sizes, MEASURED_COLS)

    for col in SENTRY_COLS + MEASURED_COLS:
        # always numeric (impact_years is text), even when JPL was down
        if col == "impact_years":
            df[col] = df[col] if col in df else None
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce") if col in df else float("nan")

    # JPL's live list is the source of truth. NeoWs's own flag can lag behind it,
    # so only fall back to that flag when JPL could not be reached.
    df["on_sentry_list"] = on_live if live is not None else df["sentry"]
    df["sentry_status"] = df["on_sentry_list"].map({True: "On list", False: ""})

    # Cross-check: every object NeoWs flags as a Sentry object should be either on
    # JPL's live list or on its removed list. If it's on neither, our match failed,
    # and we say so on screen instead of quietly showing no impact data.
    if live is not None:
        gone = load(removed, "the list of objects removed from Sentry")
        if gone is None:
            warnings.append("The Sentry cross-check was skipped, because the removed list did not load.")
        else:
            idx = _match(df, gone)
            was_removed = idx.notna() & ~df["on_sentry_list"]
            df.loc[was_removed, "sentry_status"] = [
                f"Removed {gone.at[i, 'removed']}" for i in idx[was_removed]]
            unmatched = df["sentry"] & ~df["on_sentry_list"] & idx.isna()
            if unmatched.any():
                names = ", ".join(df.loc[unmatched, "name"].head(10))
                warnings.append(
                    f"{int(unmatched.sum())} asteroid(s) that NASA marks as Sentry objects could not be "
                    f"matched to JPL's Sentry data, so their impact odds may be missing. They are {names}. "
                    "NASA's record may be out of date, or the match failed. Check them on JPL's Sentry page.")

    df["size_measured"] = df["diameter_measured_m"].notna()
    df["size_best_m"] = df["diameter_measured_m"].where(df["size_measured"], df["diameter_mid_m"])
    df = df.drop(columns=["keys"]).sort_values("size_best_m", ascending=False).reset_index(drop=True)
    df.attrs["duplicates_removed"] = dupes
    return df, warnings
