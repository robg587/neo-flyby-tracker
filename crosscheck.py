"""Compare NASA's NeoWs feed with JPL's close approach list.

JPL is the main source (see jpl.py). This module answers three questions, and the dashboard
shows the answers instead of hiding them.

1. How much of JPL's list does NeoWs have?
2. Does NeoWs have any pass inside 0.2 AU that JPL doesn't? That should not happen, so
   each one is named in a warning.
3. Where both have a pass, do they agree on the time, the hazard flag and Sentry?

Matching. A NeoWs pass matches a JPL pass when they are the same object (by number or
designation) less than 7 days apart. The window is wide on purpose: NeoWs sometimes uses
an older orbit, and its pass time can be days off (2015 LM24 in June 2026 was 3 days off).
One asteroid can't make two close approaches to Earth within a week, so this is safe.

If the names don't match, which happens when JPL has merged two designations and NeoWs
still uses the old one, a pass within 3 hours at a distance within 1.5% also counts, but
only if exactly one JPL pass fits. Looser rules are not safe: two different asteroids can
pass within a day of each other at distances 1% apart (2026 DU14, really 2011 EC41, and
2026 CP on Feb 24 to 25, 2026).
"""
from collections import defaultdict

import pandas as pd

from jpl import AU_KM, MAX_DIST_AU
from neo import designation_keys

SAME_OBJECT = pd.Timedelta(days=7)
LOOSE_TIME = pd.Timedelta(hours=3)
LOOSE_DIST = 0.015
TIME_DISAGREE = pd.Timedelta(minutes=30)


def match(neows, jpl):
    """For each NeoWs row, the index of its JPL row, or None."""
    by_key = defaultdict(list)
    for i, (des, full) in enumerate(zip(jpl["des"], jpl["full_name"])):
        for k in set(designation_keys(full) + designation_keys(des)):
            by_key[k].append(i)
    # compare times as nanosecond integers: simple, and no time zone mix ups
    jt = jpl["approach_time"].map(lambda x: x.value).to_numpy()
    jd = jpl["miss_km"].to_numpy()
    out = []
    for name, t, day, km in zip(neows["name"], neows["approach_time"], neows["date"], neows["miss_km"]):
        # NeoWs nearly always gives an exact time; if not, use noon on its date
        t64 = (t if pd.notna(t) else pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=12)).value
        hit = None
        for k in designation_keys(name):
            near = [i for i in by_key.get(k, []) if abs(jt[i] - t64) < SAME_OBJECT.value]
            if near:
                hit = min(near, key=lambda i: abs(jt[i] - t64))
                break
        if hit is None:
            # merged designations: same moment, same distance
            near = [i for i in range(len(jpl))
                    if abs(jt[i] - t64) < LOOSE_TIME.value and abs(jd[i] / km - 1) < LOOSE_DIST]
            if len(near) == 1:
                hit = near[0]
        out.append(hit)
    return pd.Series(out, index=neows.index, dtype=object)


def compare(jpl, neows, resolve=None):
    """Returns (jpl with an 'in_neows' column, report dict, list of warnings).

    resolve is an optional function that takes a list of names and returns
    {name: JPL's current designation}. It's used for the few passes that don't match,
    usually because JPL merged two designations and NeoWs still uses the old one.
    """
    jpl = jpl.reset_index(drop=True).copy()
    inner = neows[neows["miss_km"] <= MAX_DIST_AU * AU_KM].copy()
    idx = match(inner, jpl)
    matched = idx.notna()
    renamed = 0
    if resolve is not None and (~matched).any():
        current = resolve(list(inner.loc[~matched, "name"]))
        if current:
            retry = inner.loc[~matched].copy()
            retry["name"] = retry["name"].map(lambda n: current.get(n, n))
            again = match(retry, jpl)
            renamed = int(again.notna().sum())
            idx.loc[again.index[again.notna()]] = again[again.notna()]
            matched = idx.notna()
    jpl["in_neows"] = False
    jpl.loc[[int(i) for i in idx[matched]], "in_neows"] = True

    warnings = []
    only_neows = inner[~matched]
    if len(only_neows):
        names = ", ".join(only_neows["name"].head(10))
        warnings.append(
            f"{len(only_neows)} pass(es) in NASA's NeoWs feed could not be found in JPL's close "
            f"approach list. They are {names}. Check them on JPL's website.")

    pairs = inner[matched].assign(j=[int(i) for i in idx[matched]])
    jrows = jpl.loc[pairs["j"]].reset_index(drop=True)
    pairs = pairs.reset_index(drop=True)
    time_off = (pairs["approach_time"] - jrows["approach_time"]).abs()
    late = time_off > TIME_DISAGREE

    hazard_differs = 0
    if jpl.attrs.get("hazard_known", True):
        hazard_differs = int((pairs["hazardous"].astype(bool) != jrows["hazardous"].astype(bool)).sum())

    # Every object NeoWs flags as a Sentry object should be on JPL's live Sentry list
    # or on its removed list. If it's on neither, our join failed: say so.
    flagged = pairs["sentry"].astype(bool)
    sentry_unexplained = flagged & ~jrows["on_sentry_list"] & ~jrows["sentry_status"].str.startswith("Removed")
    if sentry_unexplained.any():
        names = ", ".join(jrows.loc[sentry_unexplained, "name"].head(10))
        warnings.append(
            f"{int(sentry_unexplained.sum())} asteroid(s) that NASA marks as Sentry objects are on neither "
            f"of JPL's Sentry lists, so their impact data may be missing. They are {names}.")

    report = {
        "jpl_passes": len(jpl),
        "neows_passes": len(inner),
        "jpl_in_neows": int(jpl["in_neows"].sum()),
        "neows_not_in_jpl": len(only_neows),
        "closest_ld_missing_from_neows": (float(jpl.loc[~jpl["in_neows"], "miss_ld"].min())
                                          if (~jpl["in_neows"]).any() else None),
        "under_1ld": int((jpl["miss_ld"] < 1).sum()),
        "under_1ld_in_neows": int(((jpl["miss_ld"] < 1) & jpl["in_neows"]).sum()),
        "time_off_30min": int(late.sum()),
        "time_off_max_min": float(time_off.max().total_seconds() / 60) if len(time_off) else 0.0,
        "hazard_differs": hazard_differs,
        "duplicates_removed": neows.attrs.get("duplicates_removed", 0),
        "matched_after_rename": renamed,
    }
    return jpl, report, warnings
