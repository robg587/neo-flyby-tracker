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


ORBIT_INFO = {"fields": ["full_name", "first_obs", "last_obs", "data_arc", "condition_code", "n_obs_used"],
              "data": [["       (2026 WG2)", "2026-11-19", "2026-11-21", None, "7", 40],
                       [" 33342 (1998 WT24)", "1998-11-25", "2026-01-10", "9908", "0", 2500],
                       ["       (2026 AB)", "2026-12-09", "2026-12-12", "3", "8", 22]]}

OBJECT = {"object": {"des": "33342", "fullname": "33342 (1998 WT24)", "spkid": "20033342",
                     "kind": "an", "neo": True, "pha": True, "orbit_class": {"name": "Aten"}},
          "orbit": {"condition_code": "0", "data_arc": "9908", "n_obs_used": 2500, "moid": "0.0047",
                    "first_obs": "1998-11-25", "last_obs": "2026-01-10", "orbit_id": "80",
                    "soln_date": "2026-02-01", "epoch": "2461200.5",
                    "elements": [{"name": "a", "value": "0.718"}, {"name": "per", "value": "222"},
                                 {"name": "e", "value": "0.418"}, {"name": "i", "value": "7.4"},
                                 {"name": "om", "value": "81.6"}, {"name": "w", "value": "167.8"},
                                 {"name": "ma", "value": "120.0"}, {"name": "n", "value": "1.62"}]},
          "phys_par": [{"name": "H", "value": "18.02"}, {"name": "diameter", "value": "0.432"}],
          "discovery": {"discovery": "Discovered 1998 Nov. 25 by LINEAR at Socorro."}}

# The shape of a Horizons CSV ephemeris (geocentric, quantities 1,3,9,20,23,24)
HORIZONS = """*******
 Date__(UT)__HR:MN, , , R.A._(ICRF), DEC__(ICRF), dRA*cosD, d(DEC)/dt,  APmag,  S-brt,  delta,  deldot,  S-O-T,/r,  S-T-O,
**************
$$SOE
 2026-Dec-24 06:30,*, ,  120.00000,  10.00000,  600.0,  -800.0,  12.80,  5.1,  0.102,  -0.5,  150.0,/L,  29.0,
 2026-Dec-24 07:00, , ,  120.10000,  10.10000,  600.0,  -800.0,  12.50,  5.1,  0.101,  -0.1,  151.0,/L,  28.0,
 2026-Dec-24 07:30, , ,  120.20000,  10.20000,  600.0,  -800.0,  12.60,  5.1,  0.101,   0.2,   30.0,/L,  28.5,
$$EOE
*******"""


def _vectors_text():
    """A straight pass in a tilted plane: closest approach 40,000 km at 12:00 TDB, 10 km/s."""
    import numpy as np
    a, b = np.array([1.0, 1.0, 1.0]) / 3 ** 0.5, np.array([1.0, -1.0, 0.0]) / 2 ** 0.5
    rows = []
    for k in range(-12, 13):
        t = k * 600
        r, v = 40_000 * a + 10 * t * b, 10 * b
        rows.append(f"2461399.0, A.D. 2026-Dec-24 {12 + t // 3600:02d}:{(t % 3600) // 60:02d}:00.0000, "
                    + ", ".join(f"{x:.6E}" for x in (*r, *v)) + ",")
    return "header\n$$SOE\n" + "\n".join(rows) + "\n$$EOE\n"


VECTORS = _vectors_text()


class JplSession:
    def __init__(self, fail=False, cad=CAD):
        self.fail, self.cad, self.calls = fail, cad, []
    def get(self, url, params, timeout):
        self.calls.append((url, dict(params)))
        if self.fail:
            return Resp({}, 503)
        if "cad.api" in url:
            return Resp(self.cad)
        if "horizons" in url:
            return Resp({"result": VECTORS if "VECTORS" in str(params.get("EPHEM_TYPE")) else HORIZONS})
        if "sentry" in url and params.get("des"):
            if params["des"] == "2026 AB":
                return Resp({"summary": {"des": "2026 AB", "ip": "0.001", "n_imp": 2, "ts_max": "0",
                                         "ps_cum": "-3.1", "last_obs": "2026-12-12"},
                             "data": [{"date": "2085-03-01.5", "ip": "8e-4", "ps": "-3.2", "ts": "0",
                                       "energy": "1e-2"},
                                      {"date": "2088-03-01.5", "ip": "2e-4", "ps": "-3.8", "ts": "0",
                                       "energy": "1e-2"}]})
            return Resp({"error": "specified object not found"})
        if "sentry" in url and params.get("removed"):
            return Resp({"data": [{"des": "2026 WG2", "removed": "2026-11-30 14:32:14"}]})
        if "sentry" in url:
            return Resp({"data": [{"des": "2026 AB", "ip": "0.001", "ps_cum": "-3.1", "ts_max": "0",
                                   "range": "2080-2090"}]})
        if "sbdb.api" in url and params.get("phys-par"):
            if params["sstr"] in ("33342", "1998 WT24"):
                return Resp(OBJECT)
            if params["sstr"] == "2026":
                return Resp({"code": "300", "list": [{"name": "2026 AB", "pdes": "2026 AB"},
                                                     {"name": "2026 WG2", "pdes": "2026 WG2"}]})
            return Resp({"code": "200", "message": "specified object was not found"})
        if "sbdb.api" in url:
            return Resp({"object": {"des": "2001 MS3", "fullname": "(2001 MS3)"}})
        if "first_obs" in params.get("fields", ""):
            return Resp(ORBIT_INFO)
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


# ---- time scale, object kind, orbit quality, first seen ----------------------

def test_tdb_to_utc_uses_leap_seconds():
    t = pd.Series(pd.to_datetime(["2026-12-20 00:01:00", "1990-06-01 00:00:00"], utc=True))
    utc = jpl.tdb_to_utc(t)
    assert (t - utc).dt.total_seconds().round(3).tolist() == [69.184, 57.184]


@pytest.mark.parametrize("name,kind", [
    ("169P/NEAT", "Comet"), ("P/2021 N1 (ZTF)", "Comet"), ("C/2023 A3 (Tsuchinshan-ATLAS)", "Comet"),
    ("1I/'Oumuamua (A/2017 U1)", "Interstellar object"), ("A/2017 U1", "Asteroid"),
    ("433 Eros (A898 PA)", "Asteroid"), ("(2026 WG2)", "Asteroid")])
def test_object_kind(name, kind):
    assert jpl.object_kind(name) == kind


@pytest.mark.parametrize("days,label", [
    (0, "same day"), (1, "1 day before"), (-3, "3 days after"), (90, "3 months before"),
    (3650, "10 years before"), (float("nan"), "")])
def test_found_label(days, label):
    assert jpl.found_label(days) == label


def test_orbit_quality_label():
    assert jpl.orbit_quality_label("0") == "0 (excellent)"
    assert jpl.orbit_quality_label(7) == "7 (poor)"
    assert jpl.orbit_quality_label("E") == "" and jpl.orbit_quality_label(None) == ""


def test_build_adds_orbit_quality_first_seen_and_utc(cache):
    s = JplSession()
    df = jpl.build(jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), s),
                   orbit_info=jpl.fetch_orbit_info(s)).set_index("name")
    assert df.loc["2026 WG2", "found"] == "same day"
    assert df.loc["2026 AB", "found"] == "4 days after"          # passed Dec 5, first seen Dec 9
    assert df.loc["2026 WG2", "orbit_quality"] == "7 (poor)"
    assert df.loc["2026 WG2", "data_arc_days"] == 2          # JPL left it blank; last minus first
    assert df.loc["2026 AB", "data_arc_days"] == 3
    assert df.loc["33342 (1998 WT24)", "found"] == "28 years before"
    assert (df["approach_time"] - df["approach_utc"]).dt.total_seconds().round(3).eq(69.184).all()
    assert df.loc["2026 WG2", "speed_inf_kms"] == 9.1


def test_build_without_orbit_info_leaves_it_blank(cache):
    df = jpl.build(jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), JplSession()))
    assert df["orbit_quality"].eq("").all() and df["found"].eq("").all()


def test_comets_get_no_size_and_are_labeled(cache):
    cad = {"count": "1", "fields": CAD_FIELDS, "data": [
        ["169P", "177", "2461300.5", "2026-Sep-01 00:00", "0.15", "0.149", "0.151",
         "20.0", "19.9", "00:05", "16.0", None, None, "  169P/NEAT"]]}
    df = jpl.build(jpl.fetch_close_approaches(date(2026, 9, 1), date(2026, 9, 2), JplSession(cad=cad)))
    assert df.loc[0, "kind"] == "Comet"
    assert math.isnan(df.loc[0, "size_best_m"])


def test_moon_and_single_object_queries(cache):
    s = JplSession()
    jpl.fetch_close_approaches(date(2026, 12, 1), date(2026, 12, 31), s, body="Moon")
    jpl.fetch_close_approaches(date(1900, 1, 1), date(2200, 12, 31), s, des="99942")
    moon, one = s.calls[0][1], s.calls[1][1]
    assert moon["body"] == "Moon" and moon["dist-max"] == "0.01"
    assert one["des"] == "99942" and "body" not in one and one["dist-max"] == "0.2"


def test_lookup_object(cache):
    s = JplSession()
    entry, matches = jpl.lookup_object("33342", s)
    assert entry["object"]["spkid"] == "20033342" and matches is None
    entry, matches = jpl.lookup_object("2026", s)
    assert entry is None and ("2026 AB", "2026 AB") in matches
    assert jpl.lookup_object("nothing", s) == (None, [])


def test_sentry_object(cache):
    s = JplSession()
    summary, vi = jpl.fetch_sentry_object("2026 AB", s)
    assert summary["n_imp"] == 2 and vi["ip"].max() == 8e-4
    assert jpl.fetch_sentry_object("33342", s) == (None, None)


@pytest.mark.parametrize("size,effect", [(7, "break up high"), (20, "break up high"), (60, "local"),
                                         (300, "regional"), (2000, "global"), (float("nan"), "")])
def test_likely_effect(size, effect):
    assert effect in jpl.likely_effect(size)


@pytest.mark.parametrize("size,text", [(2, "a car"), (10, "a bus"), (30, "blue whale"), (43, "Statue of Liberty"),
                                       (62, "jumbo jet"), (100, "football field"), (340, "Eiffel Tower"),
                                       (432, "Empire State Building"), (1750, "1.8 km"), (0, ""), (float("nan"), "")])
def test_size_comparison(size, text):
    assert text in jpl.size_comparison(size)


def test_horizons_id():
    assert jpl.horizons_id("99942") == "20099942"
    assert jpl.horizons_id("33342") == "20033342"
    assert jpl.horizons_id("2026 XC10") == "2026 XC10"
