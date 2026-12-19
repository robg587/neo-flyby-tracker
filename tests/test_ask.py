"""The question box: facts, limits, saved answers and error handling, with a fake client."""
import copy
from datetime import date, datetime, timezone
from types import SimpleNamespace

import anthropic
import httpx2
import pandas as pd
import pytest

import ask
import jpl
from tests.test_jpl import OBJECT, JplSession

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


@pytest.fixture
def hist(tmp_path, monkeypatch):
    monkeypatch.setattr(jpl, "CACHE_DIR", tmp_path)
    return jpl.build(jpl.fetch_close_approaches(date(2026, 11, 1), date(2026, 12, 31), JplSession()))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(ask, "BUDGET", ask.Budget(3))
    ask._SAVED.clear()


class FakeClient:
    def __init__(self, text="It passes on December 24.", stop="end_turn", error=None):
        self.calls, self.text, self.stop, self.error = [], text, stop, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop,
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=self.text)])


def facts(hist, **kw):
    return ask.build_facts(OBJECT, None, None, hist, now=NOW, **kw)


def test_facts_hold_what_the_page_shows(hist):
    f = facts(hist)
    assert f["name"] == "33342 (1998 WT24)" and f["kind"] == "asteroid"
    assert f["size"]["measured_diameter_m"] == 432
    assert f["orbit"]["closest_orbit_gap_to_earth_km"] == round(0.0047 * jpl.AU_KM)
    assert "Not on JPL's Sentry list" in f["impact_risk"]
    ca = f["close_approaches_1900_2200"]
    assert ca["count"] == 3
    assert ca["closest_of_all"]["closest_approach_utc"].startswith("2026-11-19")
    assert [p["closest_approach_utc"][:10] for p in ca["next_five"]] == ["2026-12-24"]


def test_facts_say_when_sentry_was_unreachable(hist):
    assert facts(hist, sentry_failed=True)["impact_risk"].startswith("unknown")


def test_facts_for_an_object_on_sentry(hist):
    impacts = pd.DataFrame({"date": ["2032-12-22", "2047-12-20"], "ip": [3e-5, 1e-7]})
    f = ask.build_facts(OBJECT, {"ip": "3e-5", "n_imp": 2, "ts_max": "0", "ps_cum": "-3.1",
                                 "diameter": "0.06"}, impacts, hist, now=NOW)
    risk = f["impact_risk"]
    assert risk["odds"] == "1 in 33,333" and risk["sentry_diameter_m"] == 60
    assert risk["most_likely_dates"][0]["date"] == "2032-12-22"


def test_estimated_size_is_a_range(hist):
    obj = copy.deepcopy(OBJECT)
    obj["phys_par"] = [{"name": "H", "value": "22"}]
    size = ask.build_facts(obj, None, None, hist, now=NOW)["size"]
    lo, hi = size["estimated_diameter_m_range"]
    assert lo < hi


def test_facts_text_is_stable(hist):
    assert ask.facts_json(facts(hist)) == ask.facts_json(facts(hist))


def test_ask_sends_facts_and_question(hist):
    c = FakeClient()
    answer, saved = ask.ask("When does it pass?", facts(hist), client=c)
    assert answer == "It passes on December 24." and not saved
    kw = c.calls[0]
    assert kw["model"] == ask.MODEL and kw["fallbacks"] == "default"
    assert kw["output_config"] == {"effort": "low"}
    first, second = kw["messages"][0]["content"]
    assert first["text"].startswith("FACTS") and "1998 WT24" in first["text"]
    assert second["text"] == "Question: When does it pass?"
    assert "Answer only from the FACTS" in kw["system"]


def test_same_question_is_answered_from_memory(hist):
    c = FakeClient()
    ask.ask("When does it pass?", facts(hist), client=c)
    answer, saved = ask.ask("  when does it PASS  ", facts(hist), client=c)
    assert saved and len(c.calls) == 1 and ask.BUDGET.left() == 2


def test_daily_limit(hist):
    c = FakeClient()
    for i in range(3):
        ask.ask(f"question {i}", facts(hist), client=c)
    with pytest.raises(ask.AskError, match="today's questions"):
        ask.ask("one more", facts(hist), client=c)
    assert len(c.calls) == 3


def test_budget_resets_each_day():
    b = ask.Budget(1)
    assert b.take(date(2026, 1, 1)) and not b.take(date(2026, 1, 1))
    assert b.take(date(2026, 1, 2)) and b.left(date(2026, 1, 3)) == 1


@pytest.mark.parametrize("q,msg", [("", "Type a question"), ("x" * 301, "under 300")])
def test_bad_questions_never_reach_the_api(hist, q, msg):
    c = FakeClient()
    with pytest.raises(ask.AskError, match=msg):
        ask.ask(q, facts(hist), client=c)
    assert c.calls == [] and ask.BUDGET.left() == 3


def test_refusal_and_truncation_are_not_shown_as_answers(hist):
    with pytest.raises(ask.AskError, match="can't be answered"):
        ask.ask("q1", facts(hist), client=FakeClient(stop="refusal"))
    with pytest.raises(ask.AskError, match="incomplete"):
        ask.ask("q2", facts(hist), client=FakeClient(stop="max_tokens"))


def test_api_errors_become_plain_messages(hist):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.AuthenticationError("bad key sk-ant-secret", response=httpx2.Response(401, request=req), body=None)
    with pytest.raises(ask.AskError) as e:
        ask.ask("q", facts(hist), client=FakeClient(error=err))
    assert "isn't set up" in str(e.value) and "sk-ant" not in str(e.value)
    with pytest.raises(ask.AskError, match="Couldn't reach"):
        ask.ask("q3", facts(hist), client=FakeClient(error=anthropic.APIConnectionError(request=req)))


def test_eval_grading_rules():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("eval_ask", Path(__file__).parent.parent / "scripts" / "eval_ask.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    f = {"size": {"measured_diameter_m": 16840}, "impact_risk": "Not on JPL's Sentry list.", "x": 38011}
    assert ev.numbers("38,011 km, or 1.2 million km") == [38011, 1.2e6]
    assert ev.size()[0]("About 16.8 km across.", f)
    assert ev.ungrounded("It passed 38,000 km away.", f) == []
    assert ev.ungrounded("It passed 52,000 km away.", f) == [52000]
    assert ev.risk()[0]("JPL's Sentry system has found no possible impact.", f)
    assert not ev.risk()[0]("It will hit Earth.", f)
    assert ev.unknown()[0](ask.UNKNOWN + " The facts cover its passes.", f)


def test_failed_requests_give_the_question_back_but_billed_ones_do_not(hist):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    with pytest.raises(ask.AskError) as e:
        ask.ask("q", facts(hist), client=FakeClient(error=anthropic.APIConnectionError(request=req)))
    assert not e.value.billed and ask.BUDGET.left() == 3
    with pytest.raises(ask.AskError) as e:
        ask.ask("q", facts(hist), client=FakeClient(stop="refusal"))
    assert e.value.billed and ask.BUDGET.left() == 2
