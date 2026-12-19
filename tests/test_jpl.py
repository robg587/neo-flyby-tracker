import math
from datetime import date

import pandas as pd
import pytest

import jpl


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status
    ok = property(lambda self: self.status_code < 400)
    def json(self): return self.payload


CAD_FIELDS = ["des", "orbit_id", "jd", "cd", "dist", "dist_min", "dist_max", "v_rel", "v_inf",
              "t_sigma_f", "h", "diameter", "diameter_sigma", "fullname"]
CAD = {"count": "3", "fields": CAD_FIELDS, "data": [
    # tiny, found the day it passed, closer than the Moon
    ["2026 WG2", "5", "2461364.3", "2026-Nov-19 19:56", "0.0000784779", "0.0000784", "0.0000785",
     "15.2", "9.1", "< 00:01", "30.59", None, None, "       (2026 WG2)"],
    # numbered, measured size, on the hazardous list
    ["33342", "80", "2461399.8", "2026-Dec-24 07:40", "0.10123", "0.10122", "0.10124",
     "11.0", "10.9", "< 00:01", "18.02", "0.432", "0.030", " 33342 (1998 WT24)"],
    # poorly known: time uncertain by 1 day 3 hours
    ["2026 AB", "3", "2461380.1", "2026-Dec-05 03:00", "0.05", "0.04", "0.06",
     "8.0", "7.9", "1_03:00", "25.0", None, None, "       (2026 AB)"],
]}


class JplSession:
    def __init__(self, fail=False, cad=CAD):
        self.fail, self.cad, self.calls = fail, cad, []
    def get(self, url, params, timeout):
        self.calls.append((url, dict(params)))
        if self.fail:
            return Resp({}, 503)
        if "cad.api" in url:
            return Resp(self.cad)
        if "sentry" in url and params.get("removed"):
            return Resp({"data": [{"des": "2026 WG2", "removed": "2026-11-30 14:32:14"}]})
        if "sentry" in url:
            return Resp({"data": [{"des": "2026 AB", "ip": "0.001", "ps_cum": "-3.1", "ts_max": "0",
                                   "range": "2080-2090"}]})
        if "sbdb.api" in url:
            return Resp({"object": {"des": "2001 MS3", "fullname": "(2001 MS3)"}})
        if params.get("sb-group") == "pha":
            return Resp({"fields": ["full_name"], "data": [[" 33342 (1998 WT24)"]]})
        return Resp({"fields": ["full_name", "albedo"], "data": [[" 33342 (1998 WT24)", "0.654"]]})


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)
    return tmp_path


def built(session):
    s = session
    return jpl.build(jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), s),
                     jpl.fetch_sentry(s), jpl.fetch_sentry_removed(s), jpl.fetch_hazardous(s), jpl.fetch_albedo(s))


def test_under_a_minute_is_shown_as_such():
    assert jpl.format_minutes(jpl.parse_time_sigma("< 00:01")) == "under 1 min"
    assert jpl.format_minutes(jpl.parse_time_sigma("00:01")) == "1 min"


def test_size_formula_matches_neows():
    # NeoWs gives 662 to 1,479 m for H = 18.02
    assert round(jpl.size_from_h(18.02, 0.25)) == 662
    assert round(jpl.size_from_h(18.02, 0.05)) == 1479
    assert math.isnan(jpl.size_from_h(None, 0.25))


@pytest.mark.parametrize("text,minutes", [
    ("< 00:01", 0.5), ("00:12", 12), ("02:30", 150), ("1_03:00", 27 * 60), ("", None), ("junk", None)])
def test_parse_time_sigma(text, minutes):
    assert jpl.parse_time_sigma(text) == minutes


def test_close_approaches_parsed(cache):
    s = JplSession()
    df = jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), s)
    url, params = s.calls[0]
    assert params["date-max"] == "2026-12-31T23:59:59"   # whole last day, in the format JPL accepts
    assert params["dist-max"] == "0.2"
    wg2 = df.set_index("des").loc["2026 WG2"]
    assert wg2["name"] == "2026 WG2" and wg2["full_name"] == "(2026 WG2)"
    assert abs(wg2["miss_km"] - 11_740) < 1
    assert wg2["miss_ld"] < 1
    assert str(wg2["approach_time"]) == "2026-11-19 19:56:00+00:00"


def test_count_mismatch_is_an_error(cache):
    bad = dict(CAD, count="4")
    with pytest.raises(RuntimeError, match="listed 4"):
        jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), JplSession(cad=bad))


def test_jpl_error_message_is_not_read_as_empty(cache):
    err = {"message": "invalid value specified for query parameter 'date-max'", "code": "400"}
    with pytest.raises(RuntimeError, match="expected format"):
        jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), JplSession(cad=err))


def test_build_joins_every_jpl_source(cache):
    df = built(JplSession()).set_index("des")
    wt24 = df.loc["33342"]
    assert wt24["name"] == "33342 (1998 WT24)"
    assert bool(wt24["hazardous"])
    assert wt24["size_best_m"] == 432 and bool(wt24["size_measured"])
    assert wt24["albedo"] == 0.654
    assert round(wt24["diameter_min_m"]) == 662
    ab = df.loc["2026 AB"]
    assert ab["impact_prob"] == 0.001 and ab["sentry_status"] == "On list"
    assert ab["time_sigma"] == "1.1 days"
    assert df.loc["2026 WG2", "sentry_status"] == "Removed 2026-11-30"
    assert not bool(df.loc["2026 WG2", "hazardous"])


def test_build_with_sources_missing(cache):
    s = JplSession()
    df = jpl.build(jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), s))
    assert len(df) == 3
    assert not df["on_sentry_list"].any()
    assert df["albedo"].isna().all()
    assert df.attrs["hazard_known"] is False
    assert df["size_best_m"].notna().all()


def test_reference_lists_cached_for_the_day(cache):
    s = JplSession()
    jpl.fetch_sentry(s)
    jpl.fetch_sentry(s)
    assert len(s.calls) == 1


def test_current_range_is_not_cached(cache):
    s = JplSession()
    today = jpl.today_utc()
    jpl.fetch_close_approaches(today, today, s)
    jpl.fetch_close_approaches(today, today, s)
    assert len(s.calls) == 2   # JPL keeps refining orbits and finding asteroids


def test_current_designations(cache):
    assert jpl.current_designations(["2026 GF"], JplSession()) == {"2026 GF": "2001 MS3"}


def test_current_designations_is_capped(cache):
    s = JplSession()
    jpl.current_designations([f"2026 A{i}" for i in range(50)], s)
    assert len(s.calls) == jpl.MAX_LOOKUPS
