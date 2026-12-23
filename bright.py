"""Which asteroids passing in the next weeks get bright enough to see, and when. Used by the
daily site build to put "bright enough to see" alerts in the calendar and RSS feeds.

Brightness comes from JPL Horizons. Only passes that could possibly reach the limit, judged from
size and distance with the asteroid fully lit, are sent to Horizons, so most days it asks about
none or a few."""
from datetime import timedelta

import numpy as np
import pandas as pd

import jpl
import visibility

LIMIT_MAG = 12          # about what an 8 inch backyard telescope shows
CANDIDATES = 10
WORDS = {6: "the naked eye", 9: "binoculars", 12: "a backyard telescope"}


def best_case_mag(h, miss_km):
    """The brightest it could be at closest approach: fully lit, 1 AU from the Sun. Real
    brightness is fainter, often much fainter, so this only picks which passes to check."""
    return h + 5 * np.log10(miss_km / jpl.AU_KM)


def needs(mag):
    """'binoculars', for the faintest gear that shows an object this bright."""
    return next(w for m, w in sorted(WORDS.items()) if mag <= m)


def window(eph, limit=LIMIT_MAG):
    """The span when it is at least `limit` bright and far enough from the Sun to see, as
    (first, last, brightest row), or None."""
    obs = visibility.observable(eph, with_site=False)
    obs = obs[obs["mag"] <= limit]
    if obs.empty:
        return None
    return obs["time_utc"].min(), obs["time_utc"].max(), obs.loc[obs["mag"].idxmin()]


def hemisphere(dec_deg):
    """Where on Earth it's best seen, from its declination when brightest."""
    if dec_deg is None or not np.isfinite(dec_deg):
        return ""
    if dec_deg >= 25:
        return "Best seen from the Northern Hemisphere."
    if dec_deg <= -25:
        return "Best seen from the Southern Hemisphere."
    return "It can be seen from most of the world."


def bright_passes(today, days=60, session=None):
    """Passes in the next `days` days that get bright enough to see, brightest first."""
    df = jpl.build(jpl.fetch_close_approaches(today, today + timedelta(days=days), session))
    df = df[(df["kind"] != "Comet") & df["h_mag"].notna()].copy()
    df["best_case"] = best_case_mag(df["h_mag"], df["miss_km"])
    out = []
    for _, r in df[df["best_case"] <= LIMIT_MAG].nsmallest(CANDIDATES, "best_case").iterrows():
        ca = pd.Timestamp(r["approach_utc"]).floor("h")
        try:
            eph = visibility.ephemeris(jpl.horizons_id(r["des"]), (ca - pd.Timedelta(days=7)).to_pydatetime(),
                                       (ca + pd.Timedelta(days=7)).to_pydatetime(), step="2 h", session=session)
        except Exception as e:
            print(f"No brightness for {r['des']}: {e}")
            continue
        got = window(eph)
        if got is None:
            continue
        first, last, best = got
        out.append({"des": r["des"], "name": r["name"], "first": first, "last": last,
                    "best_mag": float(best["mag"]), "best_time": best["time_utc"],
                    "needs": needs(float(best["mag"])), "miss_ld": r["miss_ld"],
                    "where": hemisphere(float(best.get("dec_deg", np.nan))),
                    "size_best_m": r["size_best_m"], "approach_time": r["approach_time"]})
    return sorted(out, key=lambda b: b["best_mag"])
