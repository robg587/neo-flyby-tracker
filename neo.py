"""NASA's NeoWs feed, plus the name helpers shared with jpl.py.

In this app NeoWs is the cross-check, not the main source (see jpl.py for why).
"""
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

load_dotenv()
log = logging.getLogger(__name__)

FEED_URL = "https://api.nasa.gov/neo/rest/v1/feed"
# mean Earth to Moon distance. NeoWs's own 'lunar' values imply about 384,570 km,
# 0.04% more; the app computes every distance itself so it is consistent
LUNAR_DISTANCE_KM = 384_400
MAX_DAYS_PER_CALL = 7
CACHE_DIR = Path(__file__).parent / "data"
# bump this whenever COLUMNS changes so old cache files are ignored, not misread
CACHE_VERSION = 3
# past weeks are re-fetched after a day, so corrections NASA makes later get picked up
CACHE_MAX_AGE_S = 24 * 3600

COLUMNS = [
    "spkid", "name", "date", "approach_time", "h_mag", "diameter_min_m", "diameter_max_m",
    "miss_km", "miss_ld", "speed_kmh", "hazardous", "sentry", "jpl_url",
]


def today_utc():
    """Today's date in UTC, so 'past' means the same thing on any server, wherever it runs."""
    return datetime.now(timezone.utc).date()


def redact(text):
    """Strip the API key out of any error text before it reaches the screen or a log."""
    return re.sub(r"api_key=[^&\s'\")]+", "api_key=REDACTED", str(text))


def make_session():
    """A session that retries brief NASA outages (5xx), but not rate limits."""
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504],
                  allowed_methods=["GET"], raise_on_status=False)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


CACHE_KEEP_S = 2 * 86400        # cache files older than this are deleted
CACHE_MAX_FILES = 3000
_last_prune = 0.0


def prune_cache(now=None):
    """Delete cache files older than two days, and the oldest beyond 3,000 files. Runs at
    most once an hour, so a busy app doesn't scan the folder on every write."""
    global _last_prune
    now = now or time.time()
    if now - _last_prune < 3600 or not CACHE_DIR.exists():
        return
    _last_prune = now
    files = []
    for f in CACHE_DIR.iterdir():
        try:
            if f.is_file():
                files.append((f.stat().st_mtime, f))
        except OSError:
            continue
    files.sort()
    for i, (mtime, f) in enumerate(files):
        if now - mtime > CACHE_KEEP_S or len(files) - i > CACHE_MAX_FILES:
            try:
                f.unlink()
            except OSError:
                pass


def atomic_write(path, text):
    """Write the whole file or nothing. Several visitors can load the app at once, and a
    half written cache file would be read as bad data."""
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)
    prune_cache()


def _streamlit_secret():
    """NASA_API_KEY from Streamlit's secrets, anywhere in them. Streamlit copies top level
    secrets into the environment, but not ones inside a [section]. None if there are none."""
    try:
        import streamlit as st
        secrets = st.secrets.to_dict()
    except Exception:
        return None
    if secrets.get("NASA_API_KEY"):
        return str(secrets["NASA_API_KEY"])
    for v in secrets.values():
        if isinstance(v, dict) and v.get("NASA_API_KEY"):
            return str(v["NASA_API_KEY"])
    return None


def get_key():
    key = (os.getenv("NASA_API_KEY") or "").strip() or _streamlit_secret()
    if not key:
        raise RuntimeError("No NASA key found. On Streamlit Cloud, add NASA_API_KEY in the app's "
                           "Settings under Secrets. Running locally, put it in a .env file.")
    return key.strip()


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


def designation_keys(name):
    """Every key an object can be matched on, the main one first.

    A numbered asteroid also keeps its older provisional designation as a second key:
    '33342 (1998 WT24)' gives ['33342', '1998 WT24']. That way an asteroid JPL has
    recently numbered still matches if one source still uses its old name.
    """
    keys = [designation_key(name)]
    for alias in re.findall(r"\(([^()]+)\)", str(name)):
        alias = alias.strip()
        if PROVISIONAL.match(alias) and alias not in keys:
            keys.append(alias)
    return keys


def week_chunks(start, end):
    """Split [start, end] into ranges of at most 7 days, inclusive on both ends."""
    if end < start:
        raise ValueError("end date is before start date")
    chunks = []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=MAX_DAYS_PER_CALL - 1), end)
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def clean_name(name):
    """'(2026 AB)' becomes '2026 AB'. '33342 (1998 WT24)' stays as it is."""
    name = name.strip()
    if name.startswith("(") and name.endswith(")") and name.count("(") == 1:
        return name[1:-1]
    return name


def flatten(payload):
    """Turn the feed's {date: [objects]} shape into one row per asteroid approach."""
    rows = []
    for day, objects in payload["near_earth_objects"].items():
        for o in objects:
            approaches = o.get("close_approach_data") or []
            # pick the approach for this day if there is one, else the first
            ca = next((a for a in approaches if a.get("close_approach_date") == day),
                      approaches[0] if approaches else None)
            if ca is None:
                continue
            d = o["estimated_diameter"]["meters"]
            epoch_ms = ca.get("epoch_date_close_approach")
            rows.append({
                "spkid": str(o.get("neo_reference_id") or o.get("id")),
                "name": clean_name(o["name"]),
                "date": day,
                # exact moment of closest approach, in TDB (JPL's time scale, about a minute ahead of UTC)
                "approach_time": (datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).isoformat()
                                  if epoch_ms is not None else None),
                "h_mag": o.get("absolute_magnitude_h"),
                "diameter_min_m": float(d["estimated_diameter_min"]),
                "diameter_max_m": float(d["estimated_diameter_max"]),
                "miss_km": float(ca["miss_distance"]["kilometers"]),
                # use NASA's own lunar distance value so we match their numbers exactly
                "miss_ld": float(ca["miss_distance"]["lunar"]),
                "speed_kmh": float(ca["relative_velocity"]["kilometers_per_hour"]),
                "hazardous": bool(o["is_potentially_hazardous_asteroid"]),
                "sentry": bool(o.get("is_sentry_object", False)),
                "jpl_url": o.get("nasa_jpl_url", ""),
            })
    return pd.DataFrame(rows, columns=COLUMNS)


def fetch_chunk(start, end, key=None, session=None):
    """Fetch one chunk of at most 7 days. Uses a local CSV cache for past weeks."""
    CACHE_DIR.mkdir(exist_ok=True)
    cache_file = CACHE_DIR / f"neo_v{CACHE_VERSION}_{start}_{end}.csv"
    past = end < today_utc()
    # only cache ranges that are fully in the past, and only for a day
    if past and cache_file.exists() and time.time() - cache_file.stat().st_mtime < CACHE_MAX_AGE_S:
        return pd.read_csv(cache_file, dtype={"spkid": str})

    http = session or make_session()
    try:
        r = http.get(FEED_URL, params={
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "api_key": key or get_key(),
        }, timeout=30)
    except requests.RequestException as e:
        # requests puts the full URL, key included, in its error text
        log.warning("NeoWs request failed: %s", redact(e))
        raise RuntimeError(f"Could not reach NASA. {redact(e)}") from None
    if r.status_code == 403:
        raise RuntimeError("NASA rejected the API key (403). Check NASA_API_KEY in your .env file.")
    if r.status_code == 429:
        raise RuntimeError("Hit the NASA API rate limit (429). Wait a bit, or use your own key instead of DEMO_KEY.")
    if not r.ok:
        raise RuntimeError(f"NASA returned an error ({r.status_code}) for {start} to {end}. Try again in a minute.")

    payload = r.json()
    df = flatten(payload)
    expected = payload.get("element_count")
    if expected is not None and expected != len(df):
        raise RuntimeError(f"Expected {expected} objects for {start} to {end} but parsed {len(df)}.")
    if past:
        atomic_write(cache_file, df.to_csv(index=False))
    return df


def fetch_range(start, end, key=None, session=None):
    """Fetch any date range by looping week by week, then add derived columns."""
    session = session or make_session()
    frames = [fetch_chunk(s, e, key, session) for s, e in week_chunks(start, end)]
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
    return add_derived(df)


def add_derived(df):
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["hazardous"] = df["hazardous"].astype(bool)
    df["sentry"] = df["sentry"].astype(bool)
    df["spkid"] = df["spkid"].astype(str)
    df["approach_time"] = pd.to_datetime(df["approach_time"], utc=True)
    # geometric mean, so the dot sits in the visual middle of the bar on a log axis
    df["diameter_mid_m"] = (df["diameter_min_m"] * df["diameter_max_m"]).pow(0.5)
    df["lunar_distances"] = df["miss_ld"]
    df["speed_kms"] = df["speed_kmh"] / 3600
    df = drop_duplicate_listings(df)
    return df.sort_values("diameter_max_m", ascending=False).reset_index(drop=True)


def drop_duplicate_listings(df):
    """NeoWs sometimes lists one pass twice: once under an asteroid's old provisional
    record (like '2010 TK7') and once under its newer numbered record ('706765 Ushas
    (2010 TK7)'). They have different IDs and slightly different orbits.

    Same object, passes less than a day apart, means one pass. An asteroid can't make
    two separate close approaches to Earth within a day. Keep the numbered record,
    which matched JPL's current orbit as well or better in the 4 pairs checked.
    The number removed is kept in df.attrs["duplicates_removed"].
    """
    if df.empty:
        df.attrs["duplicates_removed"] = 0
        return df
    df = df.copy()
    keys = df["name"].map(designation_keys)
    df["_obj"] = keys.map(lambda k: k[-1])           # old designation if there is one
    # a numbered asteroid's main key is all digits ('706765'); '2010 TK7' is not, because of the space
    df["_numbered"] = keys.map(lambda k: k[0].isdigit())
    when = df["approach_time"].fillna(df["date"].dt.tz_localize("UTC"))
    df["_when"] = when
    df = df.sort_values(["_obj", "_when"])
    new_pass = (df["_obj"] != df["_obj"].shift()) | (df["_when"].diff() > pd.Timedelta(days=1))
    df["_pass"] = new_pass.cumsum()
    before = len(df)
    df = (df.sort_values(["_pass", "_numbered"], ascending=[True, False], kind="stable")
            .drop_duplicates("_pass")
            .drop(columns=["_obj", "_numbered", "_when", "_pass"]))
    df.attrs["duplicates_removed"] = before - len(df)
    return df


if __name__ == "__main__":
    today = today_utc()
    data = fetch_range(today, today + timedelta(days=6))
    print(f"{len(data)} approaches, {data['hazardous'].sum()} flagged hazardous")
    print(data[["name", "date", "diameter_min_m", "diameter_max_m", "lunar_distances"]].head(10))
