from datetime import date

import neo


def approach(day, km, kmh):
    return {"close_approach_date": day,
            "miss_distance": {"kilometers": str(km), "lunar": str(km / 384400)},
            "relative_velocity": {"kilometers_per_hour": str(kmh)}}


def obj(name, dmin, dmax, approaches, hazardous=False):
    return {"name": f"({name})", "nasa_jpl_url": "https://example.test",
            "estimated_diameter": {"meters": {"estimated_diameter_min": dmin,
                                              "estimated_diameter_max": dmax}},
            "is_potentially_hazardous_asteroid": hazardous,
            "close_approach_data": approaches}


PAYLOAD = {"element_count": 2, "near_earth_objects": {
    "2026-10-12": [obj("2026 AB", 10, 22, [approach("2026-10-12", 768800, 36000)]),
                   obj("no approach", 1, 2, [])],
    "2026-10-13": [obj("Big One", 300, 670, [approach("2026-01-01", 1, 1),
                                             approach("2026-10-13", 5000000, 72000)], True)],
}}


def test_week_chunks_splits_long_ranges():
    chunks = neo.week_chunks(date(2026, 10, 1), date(2026, 10, 31))
    assert chunks[0] == (date(2026, 10, 1), date(2026, 10, 7))
    assert chunks[-1] == (date(2026, 10, 29), date(2026, 10, 31))
    assert all((e - s).days < 7 for s, e in chunks)
    # no gaps, no overlaps
    for (s1, e1), (s2, e2) in zip(chunks, chunks[1:]):
        assert (s2 - e1).days == 1


def test_flatten_casts_strings_and_picks_matching_approach():
    df = neo.add_derived(neo.flatten(PAYLOAD))
    assert len(df) == 2  # object with no approach data is skipped
    big = df.iloc[0]
    assert big["name"] == "Big One"
    assert big["miss_km"] == 5_000_000.0  # the approach for its own date
    assert big["speed_kms"] == 20.0
    small = df[df["name"] == "2026 AB"].iloc[0]
    assert small["lunar_distances"] == 2.0
    assert abs(small["diameter_mid_m"] - (10 * 22) ** 0.5) < 1e-9


class FakeResp:
    def __init__(self, status=200, payload=PAYLOAD):
        self.status_code, self.payload = status, payload
    @property
    def ok(self): return self.status_code < 400
    def json(self): return self.payload


class FakeSession:
    def __init__(self, resp=None, exc=None):
        self.calls, self.resp, self.exc = [], resp or FakeResp(), exc
    def get(self, url, params, timeout):
        self.calls.append(params)
        if self.exc:
            raise self.exc
        return self.resp


def test_fetch_range_makes_one_call_per_week(tmp_path, monkeypatch):
    monkeypatch.setattr(neo, "CACHE_DIR", tmp_path)
    s = FakeSession()
    neo.fetch_range(date(2030, 1, 1), date(2030, 1, 20), key="x", session=s)
    assert [c["start_date"] for c in s.calls] == ["2030-01-01", "2030-01-08", "2030-01-15"]


def test_clean_name_keeps_numbered_names_whole():
    assert neo.clean_name("(2026 AB)") == "2026 AB"
    assert neo.clean_name("33342 (1998 WT24)") == "33342 (1998 WT24)"


def test_errors_never_show_the_api_key(tmp_path, monkeypatch):
    import pytest, requests
    monkeypatch.setattr(neo, "CACHE_DIR", tmp_path)
    err = requests.ConnectionError("Max retries exceeded with url: /feed?start_date=x&api_key=SECRET123")
    with pytest.raises(RuntimeError) as e:
        neo.fetch_chunk(date(2030, 1, 1), date(2030, 1, 7), key="SECRET123", session=FakeSession(exc=err))
    assert "SECRET123" not in str(e.value)
    with pytest.raises(RuntimeError) as e:
        neo.fetch_chunk(date(2030, 1, 1), date(2030, 1, 7), key="SECRET123", session=FakeSession(FakeResp(500)))
    assert "SECRET123" not in str(e.value)


def test_count_mismatch_is_caught(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(neo, "CACHE_DIR", tmp_path)
    bad = dict(PAYLOAD, element_count=99)
    with pytest.raises(RuntimeError, match="Expected 99"):
        neo.fetch_chunk(date(2030, 1, 1), date(2030, 1, 7), key="x", session=FakeSession(FakeResp(payload=bad)))


def test_past_weeks_are_cached_and_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(neo, "CACHE_DIR", tmp_path)
    s = FakeSession()
    first = neo.fetch_chunk(date(2020, 1, 1), date(2020, 1, 7), key="x", session=s)
    second = neo.fetch_chunk(date(2020, 1, 1), date(2020, 1, 7), key="x", session=s)
    assert len(s.calls) == 1
    assert list(first.columns) == list(second.columns)
    assert second["hazardous"].dtype == bool


def row(name, when, spkid, km=1e7):
    return dict(spkid=spkid, name=name, date=when[:10], approach_time=when, h_mag=20,
                diameter_min_m=100, diameter_max_m=224, miss_km=km, miss_ld=km / 384400,
                speed_kmh=36000, hazardous=False, sentry=False, jpl_url="")


def test_same_pass_listed_under_old_and_new_name_is_counted_once():
    import pandas as pd
    df = neo.add_derived(pd.DataFrame([
        row("2010 TK7", "2026-11-27T13:46:00+00:00", "3548081"),
        row("706765 Ushas (2010 TK7)", "2026-11-27T13:46:00+00:00", "2706765"),
        # same pass, one minute apart because the two records use different orbits
        row("2020 KW7", "2026-12-07T04:29:00+00:00", "54017449"),
        row("679757 (2020 KW7)", "2026-12-07T04:30:00+00:00", "2679757"),
        # a real second pass months later must stay
        row("2008 NP3", "2026-04-17T05:46:00+00:00", "3418110"),
        row("2008 NP3", "2026-12-04T11:05:00+00:00", "3418110"),
    ]))
    assert sorted(df["name"]) == ["2008 NP3", "2008 NP3", "679757 (2020 KW7)", "706765 Ushas (2010 TK7)"]
    assert df.attrs["duplicates_removed"] == 2


def test_key_from_a_streamlit_secret_section(monkeypatch):
    import streamlit as st
    monkeypatch.delenv("NASA_API_KEY", raising=False)

    class Secrets:
        def to_dict(self):
            return {"nasa": {"NASA_API_KEY": " abc123 "}}
    monkeypatch.setattr(st, "secrets", Secrets())
    assert neo.get_key() == "abc123"


def test_missing_key_message_mentions_streamlit_secrets(monkeypatch):
    import pytest
    import streamlit as st
    monkeypatch.delenv("NASA_API_KEY", raising=False)

    class Secrets:
        def to_dict(self):
            return {}
    monkeypatch.setattr(st, "secrets", Secrets())
    with pytest.raises(RuntimeError, match="Secrets"):
        neo.get_key()


def test_prune_cache_deletes_old_and_excess_files(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(neo, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(neo, "CACHE_MAX_FILES", 3)
    monkeypatch.setattr(neo, "_last_prune", 0.0)
    now = 1_000_000_000.0
    for i in range(5):
        f = tmp_path / f"f{i}.json"
        f.write_text("x")
        os.utime(f, (now - i * 3600, now - i * 3600))     # f0 newest, f4 oldest
    old = tmp_path / "old.json"
    old.write_text("x")
    os.utime(old, (now - 3 * 86400, now - 3 * 86400))
    neo.prune_cache(now)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["f0.json", "f1.json", "f2.json"]
    # runs at most once an hour
    (tmp_path / "f9.json").write_text("x")
    os.utime(tmp_path / "f9.json", (now - 9 * 86400, now - 9 * 86400))
    neo.prune_cache(now + 60)
    assert (tmp_path / "f9.json").exists()
