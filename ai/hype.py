"""Headline checks, as a tool in the Ask loop. When a visitor pastes a headline or a claim, the
model fills in this tool's input with the claims it finds (which object, what distance, size,
date or impact claim). Code looks the object up at JPL and decides whether each claim matches.
The model then explains the result, and the number check makes sure it only quotes the headline
or JPL. The model never decides a verdict.
"""
from datetime import date

import pandas as pd

from ai import facts as F

LD_KM = 384_400
AU_KM = 149_597_870.7
TO_KM = {"km": 1, "kilometers": 1, "kilometres": 1, "mi": 1.609344, "miles": 1.609344, "mile": 1.609344,
         "m": 0.001, "meters": 0.001, "metres": 0.001, "ld": LD_KM, "lunar distances": LD_KM,
         "moon distances": LD_KM, "au": AU_KM}
TO_M = {"m": 1, "meters": 1, "metres": 1, "ft": 0.3048, "feet": 0.3048, "foot": 0.3048, "km": 1000,
        "kilometers": 1000, "kilometres": 1000, "mi": 1609.344, "miles": 1609.344, "mile": 1609.344,
        "yards": 0.9144, "yd": 0.9144}
SLACK = 0.15            # within 15% counts as a match: headlines round
LABELS = {"match": "Matches JPL", "over": "Overstated", "under": "Understated", "wrong": "Doesn't match JPL",
          "unknown": "Can't check"}

CLAIM_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["distance", "size", "date", "speed", "impact", "other"]},
        "quote": {"type": "string", "description": "The words in the text that make the claim."},
        "value": {"type": ["number", "null"],
                  "description": "The number in the claim as a plain number (4.5 million becomes 4500000), or null."},
        "unit": {"type": ["string", "null"],
                 "description": "The unit as written, lower case: km, miles, feet, meters, ld, au, km/s or mph. Or null."},
        "date": {"type": ["string", "null"],
                 "description": "A date the claim gives, YYYY-MM-DD, or null. Use the year in the text; if none, null."},
        "impact": {"type": "string", "enum": ["will_hit", "could_hit", "will_not_hit", "none"],
                   "description": "For impact claims: will_hit, could_hit or will_not_hit. none for others."},
    },
    "required": ["kind", "quote", "value", "unit", "date", "impact"],
    "additionalProperties": False,
}

TOOL = {
    "name": "check_claims",
    "description": "Check the claims in a news headline or passage about one asteroid or comet against JPL's "
                   "data. Use it when the visitor pastes a headline, a news snippet or a claim to check. Copy "
                   "the claims as the text states them; don't fix or judge them. Code compares each one with "
                   "JPL and returns a verdict for each and an overall verdict, plus JPL's facts on the object.",
    "input_schema": {
        "type": "object",
        "properties": {
            "object_name": {"type": "string", "description": "The asteroid or comet named in the text, as written."},
            "claims": {"type": "array", "items": CLAIM_SCHEMA},
        },
        "required": ["object_name", "claims"],
        "additionalProperties": False,
    },
}


def _unit(table, unit):
    u = (unit or "").strip().lower().rstrip(".")
    return table.get(u)


def _passes(facts):
    ca = facts.get("close_approaches_1900_2200")
    if not isinstance(ca, dict):
        return []
    seen, out = set(), []
    for p in [ca["closest_of_all"], *ca["last_three_past"], *ca["next_five"]]:
        if p["closest_approach_utc"] not in seen:
            seen.add(p["closest_approach_utc"])
            out.append(p)
    return out


def _pass_for(facts, when):
    """The pass the claim is about: the one nearest its date, or else the next one coming."""
    passes = _passes(facts)
    if not passes:
        return None
    if when:
        d = pd.Timestamp(when, tz="UTC")
        return min(passes, key=lambda p: abs(pd.Timestamp(p["closest_approach_utc"], tz="UTC") - d))
    today = pd.Timestamp(facts["today_utc"], tz="UTC")
    future = [p for p in passes if pd.Timestamp(p["closest_approach_utc"], tz="UTC") >= today]
    return future[0] if future else None


def _ratio_verdict(claimed, actual, bigger_is="over"):
    if actual is None or actual <= 0 or claimed is None:
        return "unknown"
    r = claimed / actual
    if 1 - SLACK <= r <= 1 + SLACK:
        return "match"
    return bigger_is if r > 1 else ("under" if bigger_is == "over" else "over")


def _date(s):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def compare(claims, facts):
    """Code decides each verdict. Returns a list of checks, one per claim."""
    checks = []
    date_claims = [_date(c.get("date")) for c in claims if _date(c.get("date"))]
    when = date_claims[0] if date_claims else None
    p = _pass_for(facts, when)
    for c in claims:
        kind, check = c["kind"], {"claim": c["quote"], "kind": c["kind"]}
        if kind == "distance":
            k = _unit(TO_KM, c.get("unit"))
            if p is None or k is None or c.get("value") is None:
                check["verdict"] = "unknown"
            else:
                km = c["value"] * k
                check.update(claimed_km=round(km), jpl_km=p["distance_km"], jpl_pass_utc=p["closest_approach_utc"],
                             # a distance claimed too small makes it sound closer: that's the overstatement
                             verdict=_ratio_verdict(km, p["distance_km"], bigger_is="under"))
        elif kind == "size":
            k = _unit(TO_M, c.get("unit"))
            size = facts.get("size")
            if k is None or c.get("value") is None or not isinstance(size, dict):
                check["verdict"] = "unknown"
            else:
                m = c["value"] * k
                lo, hi = (size["measured_diameter_m"],) * 2 if "measured_diameter_m" in size \
                    else size["estimated_diameter_m_range"]
                check.update(claimed_m=round(m), jpl_m_low=lo, jpl_m_high=hi)
                check["verdict"] = ("match" if lo * (1 - SLACK) <= m <= hi * (1 + SLACK)
                                    else "over" if m > hi else "under")
        elif kind == "date":
            d = _date(c.get("date"))
            if d is None or p is None:
                check["verdict"] = "unknown"
            else:
                jd = pd.Timestamp(p["closest_approach_utc"]).date()
                check.update(jpl_pass_utc=p["closest_approach_utc"],
                             verdict="match" if abs((jd - d).days) <= 1 else "wrong")
        elif kind == "speed":
            u = (c.get("unit") or "").lower()
            per_s = {"km/s": 1, "kps": 1, "mph": 1.609344 / 3600, "km/h": 1 / 3600, "kph": 1 / 3600,
                     "mi/s": 1.609344}.get(u)
            if p is None or per_s is None or c.get("value") is None or p.get("speed_km_s") is None:
                check["verdict"] = "unknown"
            else:
                kms = c["value"] * per_s
                check.update(claimed_km_s=round(kms, 1), jpl_km_s=p["speed_km_s"],
                             verdict=_ratio_verdict(kms, p["speed_km_s"]))
        elif kind == "impact":
            risk = facts.get("impact_risk")
            on_list = isinstance(risk, dict)
            certain = on_list and (risk.get("torino_scale_max") or 0) >= 8
            check["jpl"] = risk
            check["verdict"] = {"will_hit": "match" if certain else "wrong",
                                "could_hit": "match" if on_list else "over",
                                "will_not_hit": "unknown" if on_list else "match"}.get(c.get("impact"), "unknown")
        else:
            check["verdict"] = "unknown"
        checks.append(check)
    return checks


def overall(checks):
    v = [c["verdict"] for c in checks]
    if not v or all(x == "unknown" for x in v):
        return "Can't check"
    if any(x in ("over", "wrong") for x in v):
        return "Exaggerated" if "over" in v or any(c["kind"] == "impact" for c in checks if c["verdict"] == "wrong") \
            else "Doesn't match JPL"
    if "under" in v:
        return "Partly accurate"
    return "Accurate"


def check_claims(object_name, claims, lookup=None):
    """The tool. Returns what the model and the page need: the verdicts, decided here, and the
    facts they came from."""
    lookup = lookup or F.object_facts
    name = str(object_name or "").strip()[:80]
    if not name:
        return {"verdict": "Can't check", "reason": "The text doesn't name an asteroid or comet."}
    if not isinstance(claims, list) or not all(isinstance(c, dict) and "kind" in c and "quote" in c for c in claims):
        raise ValueError("claims must be a list of objects with kind and quote.")
    facts, matches = lookup(name)
    if facts is None:
        return {"verdict": "Can't check", "object_name": name,
                "reason": f"JPL's database has nothing called '{name}'." if not matches else
                          f"'{name}' matches more than one object at JPL."}
    checks = compare(claims, facts)
    return {"headline_check": True, "object": facts["name"], "designation": facts.get("designation"),
            "verdict": overall(checks),
            "checks": [{**c, "verdict": LABELS[c["verdict"]]} for c in checks], "jpl_facts": facts}
