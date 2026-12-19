"""Daily check against the live NASA and JPL services.

The unit tests use saved answers, so they can't tell when a service changes its format or
goes down. This script asks the real services and checks the answers against known facts,
mostly Apophis's 2029 pass, which JPL has pinned down well. It exits 1 if any check fails.

    python scripts/live_check.py

NeoWs is checked only when NASA_API_KEY is set.
"""
import datetime as dt
import os
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import neo   # noqa: E402
import jpl   # noqa: E402
import visibility   # noqa: E402
import flyby   # noqa: E402

# never read or write the app's cache; every answer here must be fresh
_tmp = Path(tempfile.mkdtemp(prefix="live_check_"))
neo.CACHE_DIR = jpl.CACHE_DIR = _tmp

APOPHIS = "99942"
APOPHIS_DATE = dt.date(2029, 4, 13)
APOPHIS_KM = 38_012          # JPL CAD, from Earth's center
APOPHIS_MAG = 3.1            # NASA's published peak brightness


def near(value, target, tol):
    return abs(value - target) <= tol


def check_upcoming(session):
    today = dt.date.today()
    cad = jpl.fetch_close_approaches(today, today + dt.timedelta(days=7), session=session)
    assert len(cad) > 0, "no passes listed for the next 7 days"
    missing = [c for c in jpl.CAD_COLUMNS if c not in cad.columns]
    assert not missing, f"close approach columns missing: {missing}"
    assert cad["miss_km"].between(0, 0.2 * jpl.AU_KM * 1.01).all(), "a miss distance is out of range"
    return f"{len(cad)} passes in the next 7 days"


def check_apophis_pass(session):
    cad = jpl.fetch_close_approaches(APOPHIS_DATE, APOPHIS_DATE, session=session, des=APOPHIS)
    assert len(cad) == 1, f"expected 1 Apophis pass on {APOPHIS_DATE}, got {len(cad)}"
    km = float(cad["miss_km"].iloc[0])
    assert near(km, APOPHIS_KM, 100), f"Apophis 2029 miss distance {km:,.0f} km, expected about {APOPHIS_KM:,}"
    return f"Apophis 2029 at {km:,.0f} km"


def check_sentry(session):
    sentry = jpl.fetch_sentry(session=session)
    assert len(sentry) > 100, f"Sentry list has only {len(sentry)} objects"
    assert sentry["impact_prob"].notna().mean() > 0.9, "most Sentry rows lack impact odds"
    removed = jpl.fetch_sentry_removed(session=session)
    assert APOPHIS in " ".join(removed["des"].astype(str)), "Apophis missing from Sentry's removed list"
    return f"{len(sentry)} on the impact risk list"


def check_sbdb(session):
    entry, matches = jpl.lookup_object("Apophis", session=session)
    assert entry, f"SBDB lookup for Apophis failed (matches: {matches})"
    spkid = entry["object"]["spkid"]
    assert spkid == "20099942", f"Apophis spkid is {spkid}"
    haz = jpl.fetch_hazardous(session=session)
    assert len(haz) > 2000, f"only {len(haz)} potentially hazardous asteroids listed"
    return f"Apophis spkid {spkid}, {len(haz):,} hazardous asteroids"


def check_horizons_sky(session):
    start = dt.datetime(2029, 4, 13, 18, 0)
    eph = visibility.ephemeris("20099942", start, start + dt.timedelta(hours=8), session=session)
    mag = float(eph["mag"].min())
    assert near(mag, APOPHIS_MAG, 0.5), f"Apophis peak magnitude {mag}, expected about {APOPHIS_MAG}"
    return f"Apophis peak magnitude {mag:.1f}"


def check_horizons_vectors(session):
    center = dt.datetime(2029, 4, 13, 21, 46)
    path = flyby.to_flyby_plane(flyby.fetch_vectors("20099942", center, 6 * 3600, session=session))
    km = float(path["dist_km"].min())
    # 240 steps over 12 hours, so the sampled minimum sits slightly above the true one
    assert near(km, APOPHIS_KM, 300), f"Horizons flyby minimum {km:,.0f} km, expected about {APOPHIS_KM:,}"
    assert path["off_plane_km"].max() < 0.01 * km, "flyby path is not flat in its own plane"
    return f"Horizons flyby minimum {km:,.0f} km"


def check_neows(session):
    if not os.environ.get("NASA_API_KEY"):
        return None
    today = dt.date.today()
    df = neo.fetch_range(today, today, session=session)
    assert len(df) > 0, "NeoWs listed nothing for today"
    return f"NeoWs lists {len(df)} objects today"


CHECKS = [check_upcoming, check_apophis_pass, check_sentry, check_sbdb,
          check_horizons_sky, check_horizons_vectors, check_neows]


def main():
    session = neo.make_session()
    failed = 0
    for check in CHECKS:
        name = check.__name__.removeprefix("check_")
        try:
            note = check(session)
            print(f"ok    {name}: {note}" if note else f"skip  {name}: no NASA_API_KEY")
        except Exception as e:   # report every failure, then fail the run once
            failed += 1
            print(f"FAIL  {name}: {neo.redact(e)}")
            traceback.print_exc(limit=2, file=sys.stderr)
    print(f"\n{len(CHECKS) - failed} of {len(CHECKS)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
