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
