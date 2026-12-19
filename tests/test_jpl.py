import pandas as pd
import pytest

import jpl
import neo


@pytest.mark.parametrize("name,key", [
    ("2015 MN116", "2015 MN116"),            # provisional, starts with a year: not number 2015
    ("(2011 TO)", "2011 TO"),
    ("      (2015 AB)", "2015 AB"),           # SBDB pads full_name with spaces
    ("33342 (1998 WT24)", "33342"),
    ("101955 Bennu (1999 RQ36)", "101955"),
    ("   433 Eros (A898 PA)", "433"),
    ("6344 P-L", "6344 P-L"),                 # old survey designation
    ("101955", "101955"),                     # Sentry's form for numbered objects
])
def test_designation_key(name, key):
    assert jpl.designation_key(name) == key


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status
    ok = property(lambda self: self.status_code < 400)
    def json(self): return self.payload


class JplSession:
    """Answers like JPL's two APIs. Sentry uses 'des', SBDB uses padded 'full_name'."""
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0
    def get(self, url, params, timeout):
        self.calls += 1
        if self.fail:
            return Resp({}, 503)
        if "sentry" in url:
            return Resp({"data": [{"des": "2026 AB", "ip": "0.001", "ps_cum": "-3.1", "ts_max": "0",
                                   "range": "2080-2090", "n_imp": 3}]})
        return Resp({"fields": ["full_name", "diameter", "diameter_sigma", "albedo"],
                     "data": [["  1000 Bigrock (1990 XY)", "0.432", "0.030", "0.654"]]})


def base():
    return neo.add_derived(pd.DataFrame([
        dict(spkid="1", name="2026 AB", date="2026-10-12", approach_time="2026-10-12T03:00:00+00:00",
             h_mag=25, diameter_min_m=20, diameter_max_m=45, miss_km=1e6, miss_ld=2.6, speed_kmh=36000,
             hazardous=False, sentry=True, jpl_url=""),
        dict(spkid="2", name="1000 Bigrock (1990 XY)", date="2026-10-13", approach_time="2026-10-13T12:00:00+00:00",
             h_mag=18, diameter_min_m=660, diameter_max_m=1480, miss_km=2e7, miss_ld=52, speed_kmh=72000,
             hazardous=True, sentry=False, jpl_url=""),
        dict(spkid="3", name="2026 ZZ9", date="2026-10-14", approach_time="2026-10-14T00:00:00+00:00",
             h_mag=27, diameter_min_m=8, diameter_max_m=18, miss_km=5e5, miss_ld=1.3, speed_kmh=30000,
             hazardous=False, sentry=True, jpl_url=""),   # flagged by NeoWs but not on the live list
    ]))


def test_enrich_joins_sentry_and_measured(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)
    df, warnings = jpl.enrich(base(), session=JplSession())
    assert warnings == []
    assert len(df) == 3
    row = df.set_index("name")
    assert row.loc["2026 AB", "impact_prob"] == 0.001
    assert bool(row.loc["2026 AB", "on_sentry_list"])
    assert not bool(row.loc["2026 ZZ9", "on_sentry_list"])  # JPL's live list wins over the stale flag
    assert row.loc["1000 Bigrock (1990 XY)", "size_best_m"] == 432
    assert df.iloc[0]["name"] == "1000 Bigrock (1990 XY)"  # sorted by best size


def test_enrich_survives_jpl_outage(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)
    df, warnings = jpl.enrich(base(), session=JplSession(fail=True))
    assert len(warnings) == 2
    assert len(df) == 3
    assert df["on_sentry_list"].sum() == 2  # falls back to NeoWs's own flag
    assert not df["size_measured"].any()


def test_jpl_is_called_once_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)
    s = JplSession()
    jpl.enrich(base(), session=s)
    jpl.enrich(base(), session=s)
    assert s.calls == 2  # one per source, the second run reads the cache
