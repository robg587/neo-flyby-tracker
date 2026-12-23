"""The AI features, with a fake Claude client: no network and no cost. The live model is checked
separately with scripts/eval_ai.py."""
from datetime import date
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from ai import ask as ask_ai
from ai import client as ai
from ai import hype, writer
from ai.grounding import numbers_in, unsupported
from tests.test_app import run


# ---- a fake Messages API ------------------------------------------------------------------
def say(t, stop="end_turn"):
    return NS(content=[NS(type="text", text=t)], stop_reason=stop,
              usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


def use(*calls):
    blocks = [NS(type="tool_use", id=f"t{i}", name=n, input=a) for i, (n, a) in enumerate(calls)]
    return NS(content=blocks, stop_reason="tool_use",
              usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


class FakeAPI:
    """Answers from a script: each entry is a response, or a function of the request."""

    def __init__(self, *script):
        self.script, self.calls = list(script), []
        self.beta = self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        r = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return r(kw) if callable(r) else r


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(ai, "BUDGET", ai.Budget({"visitor": 5, "writer": 5}))
    monkeypatch.setattr(ai, "SAVED", ai.Saved())


# ---- the number check -----------------------------------------------------------------------
def test_numbers_in_reads_commas_decimals_and_millions():
    assert numbers_in("about 4.5 million km, or 1,115 ft, in 2029") == [4_500_000, 1115, 2029]


def test_grounded_text_passes_with_rounding_and_miles():
    facts = {"distance_km": 38012, "size_m": [340, 375], "when": "2029-04-13 21:46"}
    assert unsupported("On April 13, 2029 at 21:46 it passes 38,000 km (23,600 miles) away. "
                       "It is 340 to 375 meters wide, about 1,115 to 1,230 feet.", facts) == []


def test_made_up_numbers_are_caught():
    facts = {"distance_km": 38012}
    assert unsupported("It passes 52,000 km away.", facts) == [52000]
    assert unsupported("There is a 2.7% chance it hits.", facts) == [2.7]
    assert unsupported("Two passes, 1 in a lifetime.", facts) == []      # small counts are words


def test_percent_of_a_probability_is_allowed():
    assert unsupported("about 0.0037%", {"ip": 3.7e-5}) == []


# ---- Ask ------------------------------------------------------------------------------------
PASSES = {"start_date": "2026-12-23", "end_date": "2026-12-30", "matching_passes": 3, "sorted_by": "closest",
          "passes": [{"name": "2026 XA", "closest_approach_utc": "2026-12-25 04:10", "distance_km": 210500,
                      "distance_moon_distances": 0.55}]}


def test_ask_runs_a_tool_and_answers_from_it(monkeypatch):
    seen = []
    monkeypatch.setitem(ask_ai.RUNNERS, "find_passes", lambda **a: (seen.append(a), PASSES)[1])
    api = FakeAPI(use(("find_passes", {"start_date": "2026-12-23", "end_date": "2026-12-30", "sort_by": "closest"})),
                  say("The closest this week is 2026 XA on December 25, about 210,500 km away, "
                      "or 0.55 times the Moon's distance."))
    out = ask_ai.ask("closest this week?", api=api, today=date(2026, 12, 23))
    assert out["answer"].startswith("The closest") and out["tools"] == ["find_passes"]
    assert seen[0]["sort_by"] == "closest"
    # the tool result went back to the model, and the request had tools and the cache marker
    sent = api.calls[1]["messages"][-1]["content"][0]
    assert sent["type"] == "tool_result" and "210500" in sent["content"] and not sent["is_error"]
    assert api.calls[0]["tools"] == ask_ai.TOOLS and api.calls[0]["cache_control"]["type"] == "ephemeral"
    assert api.calls[0]["fallbacks"] == "default"


def test_ask_hides_an_answer_with_a_made_up_number(monkeypatch):
    monkeypatch.setitem(ask_ai.RUNNERS, "find_passes", lambda **a: PASSES)
    api = FakeAPI(use(("find_passes", {"start_date": "2026-12-23", "end_date": "2026-12-30", "sort_by": "closest"})),
                  say("2026 XA passes 150,000 km away."))
    out = ask_ai.ask("closest?", api=api, today=date(2026, 12, 23))
    assert out["answer"] is None and out["evidence"] == [PASSES] and out["unchecked"] == [150000]


def test_ask_sends_bad_tool_input_back_as_an_error():
    api = FakeAPI(use(("find_passes", {"start_date": "soon", "end_date": "2026-12-30", "sort_by": "closest"})),
                  say("I couldn't answer that from JPL's data."))
    ask_ai.ask("what's soon?", api=api, today=date(2026, 12, 23))
    result = api.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "start_date" in result["content"]


def test_ask_rejects_long_ranges_and_unknown_inputs():
    out, err = ask_ai.run_tool("find_passes", {"start_date": "2026-01-01", "end_date": "2028-01-01", "sort_by": "closest"})
    assert err and "at most" in out
    out, err = ask_ai.run_tool("find_passes", {"start_date": "2026-01-01", "end_date": "2026-02-01",
                                               "sort_by": "closest", "sql": "drop"})
    assert err and "Unknown inputs" in out
    assert ask_ai.run_tool("shell", {})[1]


def test_ask_stops_after_too_many_rounds(monkeypatch):
    monkeypatch.setitem(ask_ai.RUNNERS, "impact_risk_list", lambda **a: {"objects": []})
    api = FakeAPI(use(("impact_risk_list", {"limit": 3})))
    with pytest.raises(ai.AIError, match="too many lookups"):
        ask_ai.ask("risk?", api=api)
    assert len(api.calls) == ask_ai.MAX_ROUNDS


def test_ask_saves_answers_and_has_a_daily_limit(monkeypatch):
    api = FakeAPI(say("Ask me about asteroids passing Earth."))
    ask_ai.ask("hello", api=api)
    assert ask_ai.ask("Hello?", api=api)["saved"] and len(api.calls) == 1
    for i in range(4):
        ask_ai.ask(f"question {i}", api=api)
    with pytest.raises(ai.AIError, match="today's AI requests"):
        ask_ai.ask("one more", api=api)


def test_failed_requests_give_their_place_back(monkeypatch):
    def down(**kw):
        raise ai.AIError("Couldn't reach the AI service.")
    monkeypatch.setattr(ai, "create", lambda feature, api=None, **kw: down())
    with pytest.raises(ai.AIError):
        ask_ai.ask("anything", api=FakeAPI(say("")))
    assert ai.BUDGET.left("visitor") == 5


def test_refusal_is_billed_and_explained():
    api = FakeAPI(say("", stop="refusal"))
    with pytest.raises(ai.AIError) as e:
        ask_ai.ask("something else", api=api)
    assert e.value.billed and ai.BUDGET.left("visitor") == 4


def test_find_passes_filters_and_sorts():
    df = pd.DataFrame({"name": ["A", "B", "C"], "des": ["a", "b", "c"],
                       "approach_utc": pd.to_datetime(["2026-12-24", "2026-12-25", "2026-12-26"], utc=True),
                       "miss_km": [500_000, 100_000, 300_000], "miss_ld": [1.3, 0.26, 0.78],
                       "speed_kms": [5.0, 7.0, 9.0], "hazardous": [False, True, False],
                       "on_sentry_list": [False, False, False], "size_best_m": [30.0, 10.0, None],
                       "size_measured": [True, False, False], "diameter_min_m": [None, 7.0, None],
                       "diameter_max_m": [None, 15.0, None]})
    out = ask_ai.find_passes("2026-12-23", "2026-12-30", "closest", within_moon_distances=1,
                             load=lambda s, e: df)
    assert out["matching_passes"] == 2 and [p["name"] for p in out["passes"]] == ["B", "C"]
    assert out["passes"][0]["diameter_m_estimated_range"] == [7, 15]
    out = ask_ai.find_passes("2026-12-23", "2026-12-30", "largest", load=lambda s, e: df)
    assert out["passes"][0]["name"] == "A" and out["passes"][0]["diameter_m_measured"] == 30


# ---- hype check -----------------------------------------------------------------------------
FACTS = {"today_utc": "2026-12-23", "name": "99942 Apophis (2004 MN4)",
         "size": {"estimated_diameter_m_range": [340, 375]},
         "impact_risk": "Not on JPL's Sentry list: no possible impact found in about the next 100 years.",
         "close_approaches_1900_2200": {
             "closest_of_all": {"closest_approach_utc": "2029-04-13 21:46", "distance_km": 38012, "speed_km_s": 7.4},
             "last_three_past": [], "next_five": [
                 {"closest_approach_utc": "2029-04-13 21:46", "distance_km": 38012, "speed_km_s": 7.4}]}}


def claim(kind, quote, value=None, unit=None, when=None, impact="none"):
    return {"kind": kind, "quote": quote, "value": value, "unit": unit, "date": when, "impact": impact}


def test_hype_compare_decides_in_code():
    checks = hype.compare([claim("distance", "23,600 miles", 23600, "miles", "2029-04-13"),
                           claim("size", "a mile wide", 1, "mile"),
                           claim("impact", "could hit Earth", impact="could_hit"),
                           claim("date", "on April 13, 2029", when="2029-04-13")], FACTS)
    assert [c["verdict"] for c in checks] == ["match", "over", "over", "match"]
    assert checks[0]["jpl_km"] == 38012 and checks[1]["claimed_m"] == 1609
    assert hype.overall(checks) == "Exaggerated"


def test_hype_closer_claim_is_overstated():
    c = hype.compare([claim("distance", "just 10,000 km", 10000, "km")], FACTS)
    assert c[0]["verdict"] == "over"


def test_headline_check_runs_inside_ask(monkeypatch):
    """A pasted headline: the model fills in check_claims, code decides, the model explains."""
    monkeypatch.setattr(hype.F, "object_facts", lambda n: (FACTS, None))
    claims = [claim("distance", "just 32,000 km", 32000, "km")]
    api = FakeAPI(use(("check_claims", {"object_name": "Apophis", "claims": claims})),
                  say("The headline says 32,000 km, but JPL puts the closest point at about 38,000 km."))
    out = ask_ai.ask("Apophis to pass just 32,000 km from Earth", api=api)
    check = out["evidence"][0]
    assert check["headline_check"] and check["verdict"] == "Exaggerated"
    assert check["checks"][0]["verdict"] == "Overstated"
    assert out["answer"].startswith("The headline")


def test_headline_explanation_with_made_up_numbers_is_hidden_but_verdicts_stay(monkeypatch):
    monkeypatch.setattr(hype.F, "object_facts", lambda n: (FACTS, None))
    api = FakeAPI(use(("check_claims", {"object_name": "Apophis", "claims": [claim("distance", "32,000 km", 32000, "km")]})),
                  say("JPL says 45,000 km."))
    out = ask_ai.ask("Apophis to pass 32,000 km away", api=api)
    assert out["answer"] is None and out["evidence"][0]["verdict"] == "Exaggerated"


def test_headline_without_a_name_or_bad_claims():
    assert hype.check_claims("", [])["verdict"] == "Can't check"
    out, err = ask_ai.run_tool("check_claims", {"object_name": "Apophis", "claims": [{"oops": 1}]})
    assert err and "claims must be" in out


# ---- texts the app writes on its own --------------------------------------------------------
def test_writer_keeps_grounded_text_and_drops_the_rest(monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)
    facts = {"passes_in_next_7_days": 14, "closest": {"distance_km": 210500}}
    assert writer.explain(facts, "kids", api=FakeAPI(say("Fourteen objects pass. The closest is 210,500 km away.")))
    assert writer.explain(facts, "expert", api=FakeAPI(say("The closest is 90,000 km away."))) is None
    assert writer.explain(facts, "kids", api=FakeAPI(say("", stop="max_tokens"))) is None


# ---- on the page ----------------------------------------------------------------------------
def ai_on(monkeypatch, reply):
    api = FakeAPI(reply)
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "client", lambda: api)
    import ui.ai_ui as ui_ai
    monkeypatch.setattr(ui_ai, "_KEPT", {})
    monkeypatch.setattr(ui_ai, "_FAILED", {})
    return api


def test_no_ai_without_a_key(monkeypatch, tmp_path):
    monkeypatch.setattr(ai, "available", lambda: False)
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342"})
    assert not at.exception
    assert not [s for s in at.get("button_group") if "Explain" in str(s)]
    at = run(monkeypatch, tmp_path, params={"v": "ask"})
    assert "turned off" in " ".join(i.value for i in at.info)


def test_reading_level_switch(monkeypatch, tmp_path):
    ai_on(monkeypatch, say("This asteroid is a big space rock that goes around the Sun."))
    at = run(monkeypatch, tmp_path, params={"v": "object", "obj": "33342"})
    assert not at.exception
    at.session_state["level"] = "kids"
    at.run()
    assert not at.exception
    assert any("big space rock" in m.value for m in at.markdown)


def test_ask_page_answers_an_example(monkeypatch, tmp_path):
    ai_on(monkeypatch, say("I only answer questions about objects passing Earth."))
    at = run(monkeypatch, tmp_path, params={"v": "ask"})
    assert not at.exception
    next(b for b in at.button if "Could Apophis" in b.label).click()
    at.run()
    assert not at.exception
    assert any("only answer questions" in m.value for m in at.markdown)
    assert "4 AI requests left this visit" in " ".join(c.value for c in at.caption)


def test_each_request_counts_against_the_visit(monkeypatch, tmp_path):
    ai_on(monkeypatch, say("I only answer questions about objects passing Earth."))
    at = run(monkeypatch, tmp_path, params={"v": "ask"})
    next(b for b in at.button if "Could Apophis" in b.label).click()
    at.run()
    assert at.session_state["ai_used"] == 1
    next(b for b in at.button if "closest asteroid" in b.label).click()
    at.run()
    assert at.session_state["ai_used"] == 2


def test_full_names_become_search_names():
    import jpl
    assert jpl.search_name("99942 Apophis (2004 MN4)") == "99942"
    assert jpl.search_name("5693 (1993 EA)") == "5693"
    assert jpl.search_name("(2011 TO)") == "2011 TO"
    assert jpl.search_name("2024 YR4") == "2024 YR4" and jpl.search_name("1P/Halley") == "1P/Halley"


def test_headline_check_survives_jpl_being_down(monkeypatch):
    def down(name):
        raise RuntimeError("JPL returned an error (503)")
    monkeypatch.setattr(hype.F, "object_facts", down)
    out, err = ask_ai.run_tool("check_claims", {"object_name": "Apophis", "claims": []})
    assert err and "couldn't be loaded" in out


def test_impact_list_gives_sizes_and_can_sort_by_palermo():
    s = pd.DataFrame({"des": ["tiny", "big"], "impact_prob": [0.1, 1e-5], "palermo_cum": [-3.0, -1.5],
                      "torino_max": [0, 0], "impact_years": ["2095-2122", "2182"], "diameter_m": [7.0, 490.0]})
    out = ask_ai.impact_risk_list(2, load=lambda: s)
    assert out["objects"][0]["designation"] == "tiny" and out["objects"][0]["estimated_diameter_m"] == 7
    assert ask_ai.impact_risk_list(2, sort_by="palermo", load=lambda: s)["objects"][0]["designation"] == "big"


def test_ask_page_shows_a_headline_verdict(monkeypatch, tmp_path):
    monkeypatch.setattr(hype.F, "object_facts", lambda n: (FACTS, None))
    api = ai_on(monkeypatch, say("The headline makes it sound closer than JPL says."))
    api.script = [use(("check_claims", {"object_name": "Apophis",
                                        "claims": [claim("distance", "just 20,000 miles", 20000, "miles", "2029-04-13")]})),
                  say("The headline makes it sound closer than JPL says.")]
    at = run(monkeypatch, tmp_path, params={"v": "ask"})
    next(b for b in at.button if b.label == "Check a headline").click()
    at.run()
    assert not at.exception
    shown = " ".join(m.value for m in at.markdown)
    assert "Verdict: Exaggerated" in shown and "Overstated" in shown
    assert any(b.label.startswith("Open 99942 Apophis") for b in at.button)
