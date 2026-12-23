"""Plain dicts of what JPL says, for the model to read. Only these numbers may appear in AI text."""
import math
from datetime import datetime, timezone

import pandas as pd

import jpl
import neo


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _round(x, digits=0):
    return None if x is None else (round(x) if digits == 0 else round(x, digits))


def _km(ld):
    x = _num(ld)
    return None if x is None else round(x * neo.LUNAR_DISTANCE_KM)


def _pass(row):
    return {
        "closest_approach_utc": f"{row['approach_utc']:%Y-%m-%d %H:%M}",
        "distance_km": _round(_num(row["miss_km"])),
        "height_above_surface_km": _round(_num(row["miss_km"]) - 6371),
        "distance_moon_distances": _round(_num(row["miss_ld"]), 3),
        "distance_3sigma_range_km": [_km(row["miss_min_ld"]), _km(row["miss_max_ld"])],
        "timing_uncertainty": row.get("time_sigma") or None,
        "speed_km_s": _round(_num(row["speed_kms"]), 1),
    }


def build_facts(entry, sentry, impacts, hist, now=None, sentry_failed=False):
    """One plain dict of what JPL says about this object. entry is jpl.lookup_object's answer,
    sentry/impacts are jpl.fetch_sentry_object's (None for unknown), hist is jpl.build's table."""
    now = now or datetime.now(timezone.utc)
    obj, orbit = entry["object"], entry.get("orbit", {})
    phys = {p["name"]: p for p in entry.get("phys_par", [])}
    el = {e["name"]: _num(e.get("value")) for e in orbit.get("elements", [])}
    kind = "comet" if str(obj.get("kind", "")).startswith("c") else jpl.object_kind(obj.get("fullname", "")).lower()

    facts = {
        "today_utc": f"{now:%Y-%m-%d}",
        "name": obj.get("fullname") or obj.get("des"),
        "designation": obj.get("des"),
        "kind": kind,
        "orbit_class": (obj.get("orbit_class") or {}).get("name"),
        "near_earth_object": bool(obj.get("neo")),
        "potentially_hazardous_flag": bool(obj.get("pha")),
        "potentially_hazardous_meaning": "JPL's label for objects about 140 m or larger whose orbit comes "
                                         "within 7.5 million km of Earth's orbit. It is not a risk estimate.",
        "discovery": (entry.get("discovery") or {}).get("discovery"),
        "orbit": {
            "quality_code_0_best_9_worst": orbit.get("condition_code"),
            "first_observed": orbit.get("first_obs"),
            "last_observed": orbit.get("last_obs"),
            "observations_used": orbit.get("n_obs_used"),
            "solution_date": orbit.get("soln_date"),
            "closest_orbit_gap_to_earth_km": _round(_num(orbit.get("moid")) * jpl.AU_KM) if _num(orbit.get("moid")) is not None else None,
            "semi_major_axis_au": _round(el.get("a"), 4),
            "eccentricity": _round(el.get("e"), 4),
            "inclination_deg": _round(el.get("i"), 2),
            "closest_to_sun_au": _round(el.get("q"), 4),
            "farthest_from_sun_au": _round(el.get("ad"), 4),
            "orbital_period_years": _round(el["per"] / 365.25, 2) if el.get("per") else None,
        },
    }
    h = _num(phys.get("H", {}).get("value"))
    d = _num(phys.get("diameter", {}).get("value"))
    if d is not None:
        facts["size"] = {"measured_diameter_m": _round(d * 1000), "comparison": jpl.size_comparison(d * 1000)}
    elif h is not None and kind != "comet":
        lo, hi = jpl.size_from_h(h, jpl.ALBEDO_BRIGHT), jpl.size_from_h(h, jpl.ALBEDO_DARK)
        facts["size"] = {"estimated_diameter_m_range": [_round(lo), _round(hi)],
                         "how": "Estimated from brightness, assuming the surface reflects 5% to 25% of sunlight.",
                         "comparison_for_middle_of_range": jpl.size_comparison((lo + hi) / 2)}
    else:
        facts["size"] = "unknown"

    if sentry_failed:
        facts["impact_risk"] = "unknown (JPL's Sentry system could not be reached)"
    elif sentry is None:
        facts["impact_risk"] = "Not on JPL's Sentry list: no possible impact found in about the next 100 years."
    elif "removed" in sentry:
        facts["impact_risk"] = (f"Removed from JPL's Sentry list on {sentry['removed']} after new observations "
                                "ruled out the impacts it was watching.")
    else:
        ip = _num(sentry.get("ip"))
        risk = {"on_sentry_list": True,
                "combined_impact_probability": ip,
                "odds": f"1 in {1 / ip:,.0f}" if ip else None,
                "possible_impact_dates": sentry.get("n_imp"),
                "torino_scale_max": sentry.get("ts_max"),
                "palermo_scale_cumulative": sentry.get("ps_cum"),
                "sentry_diameter_m": _round(_num(sentry.get("diameter")) * 1000) if _num(sentry.get("diameter")) else None}
        if impacts is not None and not impacts.empty:
            top = impacts.sort_values("ip", ascending=False).head(5)
            risk["most_likely_dates"] = [{"date": str(r["date"]), "probability": _num(r["ip"])} for _, r in top.iterrows()]
        facts["impact_risk"] = risk

    if hist is None or hist.empty:
        facts["close_approaches_1900_2200"] = "JPL lists no passes within 0.2 AU (about 78 Moon distances) of Earth."
    else:
        h2 = hist.sort_values("approach_utc")
        past, future = h2[h2["approach_utc"] < now], h2[h2["approach_utc"] >= now]
        facts["close_approaches_1900_2200"] = {
            "note": "Passes within 0.2 AU (about 78 Moon distances) of Earth's center. Distances are from Earth's center; "
                    "Earth's radius is 6,371 km.",
            "count": int(len(h2)),
            "closest_of_all": _pass(h2.loc[h2["miss_km"].idxmin()]),
            "last_three_past": [_pass(r) for _, r in past.tail(3).iterrows()],
            "next_five": [_pass(r) for _, r in future.head(5).iterrows()],
        }
    return facts


def pass_facts(row):
    """One pass from the app's passes table, for list answers."""
    size = _num(row.get("size_best_m"))
    out = {
        "name": row.get("name"),
        "designation": row.get("des"),
        "closest_approach_utc": f"{row['approach_utc']:%Y-%m-%d %H:%M}",
        "distance_km": _round(_num(row.get("miss_km"))),
        "height_above_surface_km": _round(_num(row.get("miss_km")) - 6371) if _num(row.get("miss_km")) else None,
        "distance_moon_distances": _round(_num(row.get("miss_ld")), 2),
        "speed_km_s": _round(_num(row.get("speed_kms")), 1),
        "potentially_hazardous": bool(row.get("hazardous")),
        "on_impact_risk_list": bool(row.get("on_sentry_list")),
    }
    if size is not None:
        if bool(row.get("size_measured")):
            out["diameter_m_measured"] = _round(size)
        else:
            out["diameter_m_estimated_range"] = [_round(_num(row.get("diameter_min_m"))),
                                                 _round(_num(row.get("diameter_max_m")))]
        out["size_comparison"] = jpl.size_comparison(size)
    return out


def week_facts(df, sentry, today):
    """What the daily summary may say about the next seven days."""
    future = df[df["approach_utc"] >= pd.Timestamp.now(tz="UTC")].sort_values("approach_utc")
    facts = {"today_utc": f"{today:%Y-%m-%d}", "passes_in_next_7_days": int(len(future)),
             "closer_than_the_moon": int((future["miss_ld"] < 1).sum())}
    if not future.empty:
        facts["next"] = pass_facts(future.iloc[0])
        facts["closest"] = pass_facts(future.loc[future["miss_km"].idxmin()])
        sized = future[future["size_best_m"].notna()]
        if not sized.empty:
            facts["largest"] = pass_facts(sized.loc[sized["size_best_m"].idxmax()])
    if sentry is not None and "torino_max" in sentry:
        top = pd.to_numeric(sentry["torino_max"], errors="coerce").max()
        facts["impact_risk_list"] = {"objects": int(len(sentry)),
                                     "highest_torino_rating": None if pd.isna(top) else int(top),
                                     "torino_meaning": "0 means no hazard; the scale runs 0 to 10."}
    return facts


def flyby_facts(path, row, name):
    """What a chart description may say about one flyby: the path every few hours, distances and
    speed, and where the path is relative to Earth on the chart."""
    i = path.attrs["ca_index"]
    ca = path.iloc[i]
    pts = []
    step = max(len(path) // 8, 1)
    for k in range(0, len(path), step):
        r = path.iloc[k]
        hours = (r["time_tdb"] - ca["time_tdb"]).total_seconds() / 3600
        pts.append({"hours_from_closest": round(hours, 1),
                    "distance_km": _round(_num(r["dist_km"])),
                    "chart_x_km": _round(_num(r["u"])), "chart_y_km": _round(_num(r["v"]))})
    return {
        "object": name,
        "closest_approach_utc": f"{row['approach_utc']:%Y-%m-%d %H:%M}",
        "closest_distance_km": _round(_num(row["miss_km"])),
        "closest_height_above_surface_km": _round(_num(row["miss_km"]) - 6371),
        "moon_distance_km": 384400,
        "geostationary_ring_km": 42164,
        "speed_at_closest_km_s": _round(_num(ca["speed_kms"]), 1),
        "earth_radius_km": 6371,
        "chart": "Seen from above the plane the object moved in, Earth at the center. +x is right, +y is up.",
        "closest_point_on_chart_km": {"x": _round(_num(ca["u"])), "y": _round(_num(ca["v"]))},
        "path_points": pts,
    }


def object_facts(name):
    """Everything the app knows about one object, looked up by name. Returns (facts, None),
    (None, [(label, designation), ...]) when the name matches several, or (None, []) if none."""
    from ui.core import load_history, load_object, load_sentry_object
    entry, matches = load_object(name)
    if entry is None:
        return None, matches
    des = entry["object"]["des"]
    hist = load_history(des)
    hist = jpl.build(hist) if not hist.empty else hist
    failed = False
    try:
        sentry, impacts = load_sentry_object(des)
    except Exception:
        sentry, impacts, failed = None, None, True
    return build_facts(entry, sentry, impacts, hist, sentry_failed=failed), None
