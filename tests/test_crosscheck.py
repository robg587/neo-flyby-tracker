"""The NeoWs to JPL cross-check, built around real cases found while auditing 2026 data."""
import pandas as pd

import crosscheck

LD = 384_400


def jpl_rows(*rows):
    df = pd.DataFrame(rows, columns=["des", "full_name", "name", "approach_time", "miss_km"])
    df["approach_time"] = pd.to_datetime(df["approach_time"], utc=True)
    df["miss_ld"] = df["miss_km"] / LD
    df["hazardous"] = False
    df["on_sentry_list"] = False
    df["sentry_status"] = ""
    return df


def neows_rows(*rows):
    df = pd.DataFrame(rows, columns=["name", "approach_time", "miss_km"])
    df["approach_time"] = pd.to_datetime(df["approach_time"], utc=True)
    df["date"] = df["approach_time"].dt.tz_localize(None).dt.normalize()
    df["hazardous"] = False
    df["sentry"] = False
    return df


def test_same_object_matches():
    j = jpl_rows(["33342", "33342 (1998 WT24)", "33342 (1998 WT24)", "2026-12-24 07:40", 15.14e6])
    n = neows_rows(["33342 (1998 WT24)", "2026-12-24 07:40", 15.14e6])
    assert crosscheck.match(n, j).tolist() == [0]


def test_stale_orbit_days_off_still_matches_same_object():
    # 2015 LM24: NeoWs said Jun 22, JPL's current orbit says Jun 25
    j = jpl_rows(["2015 LM24", "(2015 LM24)", "2015 LM24", "2026-06-25 13:35", 10.5e6])
    n = neows_rows(["2015 LM24", "2026-06-22 10:41", 6.95e6])
    assert crosscheck.match(n, j).tolist() == [0]


def test_near_miss_between_two_asteroids_is_not_guessed():
    # 2026 DU14 (merged into 2011 EC41 by JPL) and 2026 CP: under a day apart, distances 1% apart
    j = jpl_rows(["2011 EC41", "(2011 EC41)", "2011 EC41", "2026-02-24 22:47", 23_232_443],
                 ["2026 CP", "(2026 CP)", "2026 CP", "2026-02-25 21:58", 23_477_560])
    n = neows_rows(["2026 DU14", "2026-02-24 22:47", 23_338_973])
    # only the tight rule (3 hours, 1.5%) applies, and only 2011 EC41 fits it
    assert crosscheck.match(n, j).tolist() == [0]
    n_far = neows_rows(["2026 DU14", "2026-02-25 10:00", 23_338_973])   # 11 h from both
    assert crosscheck.match(n_far, j).tolist() == [None]


def test_renamed_object_resolved_through_jpl():
    # 2026 GF is 2001 MS3 at JPL, and NeoWs's time is 11 hours off, so only the lookup works
    j = jpl_rows(["2001 MS3", "(2001 MS3)", "2001 MS3", "2026-05-13 02:27", 7.9e6])
    n = neows_rows(["2026 GF", "2026-05-13 13:45", 7.93e6])
    _, report, warnings = crosscheck.compare(j, n, resolve=lambda names: {"2026 GF": "2001 MS3"})
    assert report["neows_not_in_jpl"] == 0 and report["matched_after_rename"] == 1
    assert warnings == []
    _, report, warnings = crosscheck.compare(j, n)        # without the lookup it is reported
    assert report["neows_not_in_jpl"] == 1 and "2026 GF" in warnings[0]


def test_report_counts_coverage_and_time_disagreement():
    j = jpl_rows(["2026 WG2", "(2026 WG2)", "2026 WG2", "2026-11-19 19:56", 11_740],
                 ["2016 AG9", "(2016 AG9)", "2016 AG9", "2026-12-25 04:22", 16.38e6])
    n = neows_rows(["2016 AG9", "2026-12-25 05:27", 16.4e6])
    out, report, warnings = crosscheck.compare(j, n)
    assert report["jpl_passes"] == 2 and report["jpl_in_neows"] == 1
    assert report["under_1ld"] == 1 and report["under_1ld_in_neows"] == 0
    assert report["time_off_30min"] == 1 and report["time_off_max_min"] == 65
    assert out.set_index("des")["in_neows"].to_dict() == {"2026 WG2": False, "2016 AG9": True}


def test_neows_passes_beyond_0_2_au_are_out_of_scope():
    j = jpl_rows(["2026 WG2", "(2026 WG2)", "2026 WG2", "2026-11-19 19:56", 11_740])
    n = neows_rows(["2024 BY15", "2026-06-08 12:23", 73.4e6])   # 0.49 AU
    _, report, warnings = crosscheck.compare(j, n)
    assert report["neows_passes"] == 0 and warnings == []


def test_unexplained_sentry_flag_is_shown():
    j = jpl_rows(["2026 ZZ9", "(2026 ZZ9)", "2026 ZZ9", "2026-10-14 00:00", 5e5],
                 ["2010 VQ", "(2010 VQ)", "2010 VQ", "2026-10-20 00:00", 6e5])
    j.loc[1, "sentry_status"] = "Removed 2026-11-30"      # explained: JPL removed it
    n = neows_rows(["2026 ZZ9", "2026-10-14 00:00", 5e5], ["2010 VQ", "2026-10-20 00:00", 6e5])
    n["sentry"] = True
    _, _, warnings = crosscheck.compare(j, n)
    assert len(warnings) == 1 and "2026 ZZ9" in warnings[0] and "2010 VQ" not in warnings[0]


def test_two_candidates_inside_the_tight_rule_means_no_match():
    j = jpl_rows(["2026 AA", "(2026 AA)", "2026 AA", "2026-03-01 10:00", 20.00e6],
                 ["2026 AB", "(2026 AB)", "2026 AB", "2026-03-01 11:00", 20.10e6])
    n = neows_rows(["2026 OLDNAME", "2026-03-01 10:30", 20.05e6])
    assert crosscheck.match(n, j).tolist() == [None]
