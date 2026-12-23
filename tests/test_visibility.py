from datetime import datetime

import numpy as np
import pytest

import jpl
import visibility
from tests.test_jpl import HORIZONS, JplSession


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)


def test_parse_reads_columns_by_name():
    eph = visibility.parse(HORIZONS)
    assert len(eph) == 3
    row = eph.iloc[1]
    assert row["mag"] == 12.5 and row["elongation_deg"] == 151.0 and row["ra_deg"] == 120.1
    # 600 and -800 arcsec per hour make 1,000 arcsec per hour in total
    assert row["rate_arcsec_min"] == pytest.approx(1000 / 60)
    assert eph.iloc[0]["sun"] == "*" and eph.iloc[1]["sun"] == ""


def test_parse_without_ephemeris_raises():
    with pytest.raises(RuntimeError, match="did not return"):
        visibility.parse("No matches found.")


def test_summary_skips_times_too_close_to_the_sun():
    eph = visibility.parse(HORIZONS)
    best = visibility.summary(eph, with_site=False)
    # 07:30 is near the Sun in the sky (30 degrees), so 07:00 at 12.5 is the best
    assert best["best"]["mag"] == 12.5
    assert best["hours"] == 1.0
    assert best["equipment"] == "A larger amateur telescope should show it."


def test_with_a_site_daylight_does_not_count():
    eph = visibility.parse(HORIZONS)
    eph["alt_deg"] = 40.0
    obs = visibility.observable(eph, with_site=True)
    assert "*" not in set(obs["sun"])


@pytest.mark.parametrize("mag,text", [(5, "naked eye"), (8, "Binoculars"), (11, "backyard telescope"),
                                      (17, "camera"), (21, "professional"), (np.nan, "no brightness")])
def test_equipment(mag, text):
    assert text in visibility.equipment(mag)


def test_ephemeris_asks_for_a_site_when_given():
    s = JplSession()
    visibility.ephemeris("20033342", datetime(2026, 12, 21), datetime(2026, 12, 27), site=(40.0, -75.0, 0.0), session=s)
    p = s.calls[0][1]
    # Horizons rejects a bare JPL ID for small bodies; it must be written DES=<id>;
    assert p["COMMAND"] == "'DES=20033342;'"
    assert p["CENTER"] == "'coord@399'" and p["SITE_COORD"] == "'-75.0000,40.0000,0.000'"
    assert "4" in p["QUANTITIES"].strip("'").split(",")
