import datetime as dt
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_site  # noqa: E402


def test_calendar_is_valid_ics():
    t = pd.Timestamp("2027-01-13 19:22", tz="UTC")
    df = pd.DataFrame([dict(des="2024 RR14", name="2024 RR14", approach_utc=t, approach_time=t,
                            miss_km=3_225_062.0, miss_ld=8.39, size_best_m=157.0,
                            time_sigma="< 1 min")])
    ics = build_site.calendar(df, dt.datetime(2026, 12, 19, tzinfo=dt.timezone.utc))
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20270113T192200Z" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    unfolded = ics.replace("\r\n ", "")
    assert "SUMMARY:2024 RR14 passes Earth\\, 8.39 times the Moon's distance" in unfolded
    assert "obj=2024%20RR14&pass=2027-01-13" in unfolded


def test_fold_keeps_utf8_whole():
    line = "DESCRIPTION:" + "é" * 80
    folded = build_site._fold(line)
    assert folded.replace("\r\n ", "") == line


def test_rss_feed_is_valid_and_stable():
    import xml.etree.ElementTree as ET
    t = pd.Timestamp("2027-01-13 19:22", tz="UTC")
    late = pd.Timestamp("2026-12-21 03:00", tz="UTC")
    df = pd.DataFrame([dict(des="2024 RR14", name="2024 RR14", approach_utc=t, approach_time=t,
                            miss_km=3_225_062.0, miss_ld=8.39, size_best_m=157.0, time_sigma="< 1 min",
                            first_obs=pd.Timestamp("2024-09-01")),
                       dict(des="2026 YA", name="2026 YA & co", approach_utc=late, approach_time=late,
                            miss_km=200_000.0, miss_ld=0.52, size_best_m=float("nan"), time_sigma="",
                            first_obs=pd.Timestamp("2026-12-18"))])
    now = dt.datetime(2026, 12, 19, tzinfo=dt.timezone.utc)
    root = ET.fromstring(build_site.rss(df, now))
    items = root.findall("./channel/item")
    assert len(items) == 2
    assert items[0].find("guid").text == "2024RR14-20270113"
    assert items[0].find("pubDate").text == "Sat, 14 Nov 2026 19:22:00 +0000"     # 60 days before
    assert items[1].find("pubDate").text == "Fri, 18 Dec 2026 00:00:00 +0000"     # found late: first seen
    assert "closer than the Moon" in items[1].find("title").text and "&" in items[1].find("title").text
    # the same pass gives the same item on a later day, so readers show it once
    again = ET.fromstring(build_site.rss(df, now + dt.timedelta(days=1))).findall("./channel/item")
    assert again[0].find("guid").text == items[0].find("guid").text


def test_bright_asteroids_go_in_both_feeds():
    import xml.etree.ElementTree as ET
    t = pd.Timestamp("2027-01-13 19:22", tz="UTC")
    b = {"des": "2027 AB", "name": "2027 AB", "first": pd.Timestamp("2027-01-11 04:00"),
         "last": pd.Timestamp("2027-01-14 20:00"), "best_mag": 8.6, "best_time": pd.Timestamp("2027-01-13 18:00"),
         "needs": "binoculars", "miss_ld": 0.6, "where": "Best seen from the Southern Hemisphere.", "size_best_m": 300.0, "approach_time": t}
    now = dt.datetime(2026, 12, 19, tzinfo=dt.timezone.utc)
    empty = pd.DataFrame(columns=["des", "name", "approach_utc", "approach_time", "miss_km", "miss_ld",
                                  "size_best_m", "time_sigma", "first_obs"])
    ics = build_site.calendar(empty, now, [b]).replace("\r\n ", "")
    assert "DTSTART;VALUE=DATE:20270111" in ics and "DTEND;VALUE=DATE:20270115" in ics
    assert "SUMMARY:2027 AB is bright enough to see with binoculars" in ics
    assert "Best seen from the Southern Hemisphere." in ics.replace("\\,", ",")
    item = ET.fromstring(build_site.rss(empty, now, [b])).find("./channel/item")
    assert item.find("guid").text == "bright-2027AB-20270113"
    assert "jump=see" in item.find("link").text


def test_bright_window_and_gear():
    import bright
    eph = pd.DataFrame({"time_utc": pd.date_range("2027-01-10", periods=5, freq="D"),
                        "mag": [13.0, 11.5, 8.7, 11.9, 12.5], "elongation_deg": [90, 90, 90, 30, 90]})
    first, last, best = bright.window(eph)
    assert (first.day, last.day, best["mag"]) == (11, 12, 8.7)      # the day 30° from the Sun is left out
    assert bright.needs(8.7) == "binoculars" and bright.needs(5) == "the naked eye"
    assert bright.window(eph.assign(mag=14.0)) is None
    assert "Southern" in bright.hemisphere(-40) and "Northern" in bright.hemisphere(30)
    assert "most of the world" in bright.hemisphere(5) and bright.hemisphere(float("nan")) == ""
