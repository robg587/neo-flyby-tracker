"""The AI features on the page: Ask (questions and headline checks), reading levels and chart
descriptions. Each one shows plain JPL facts instead when AI is off or its text fails the check."""
import threading
import time

import pandas as pd
import streamlit as st

from ai import client as ai
from ai import facts as F
from ai import ask as ask_ai
from ai import writer
from ui.core import km_text, m_text, open_object

CREDIT = ("Written by Claude, an AI model from Anthropic, from JPL's data. Code checks that every number "
          "in it matches JPL's data before it's shown. The wording can still be off, so check anything "
          "that matters on the object's page.")
EXAMPLES = (("What's the closest asteroid this month?", "What's the closest asteroid this month?"),
            ("Could Apophis hit Earth?", "Could Apophis hit Earth?"),
            ("Check a headline", "Asteroid Apophis will skim past Earth at just 20,000 miles in April 2029"))


# ---- texts the app writes on its own, kept for the day ------------------------------------
# Only successes are kept. A failure is tried again after RETRY seconds, not on every visit.
_KEPT, _FAILED, _LOCK = {}, {}, threading.Lock()
RETRY = 1800


def kept_text(key, make):
    """The kept text for key, making it if needed."""
    with _LOCK:
        if key in _KEPT:
            return _KEPT[key]
        if time.time() - _FAILED.get(key, 0) < RETRY:
            return None
    return _store(key, _safe(make))


def _safe(make):
    try:
        return make()
    except Exception as e:      # the page shows its plain version instead
        ai.log.warning("ai text failed: %s", e)
        return None


def _store(key, text):
    with _LOCK:
        if text:
            _KEPT[key] = text
            if len(_KEPT) > 2000:
                _KEPT.pop(next(iter(_KEPT)))
        else:
            _FAILED[key] = time.time()
    return text


WRITES_PER_VISIT = 10


def _may_write(key):
    """Reading levels and chart descriptions are kept for everyone, so a kept one is free. A new
    one counts against this visit, so one visitor can't use up the day's writing."""
    with _LOCK:
        if key in _KEPT:
            return True
    n = st.session_state.get("ai_written", 0)
    if n >= WRITES_PER_VISIT:
        return False
    st.session_state["ai_written"] = n + 1
    return True


def _per_visit_left():
    return ai.PER_VISIT_LIMIT - st.session_state.get("ai_used", 0)


def _count():
    st.session_state["ai_used"] = st.session_state.get("ai_used", 0) + 1


# ---- reading levels on an asteroid page ---------------------------------------------------
LEVELS = {"kids": "For kids", "everyone": "For everyone", "expert": "For experts"}


def reading_level(entry, sentry, impacts, hist, sentry_failed, plain):
    """The one-line answer, or the same page explained for kids or experts."""
    if not ai.available():
        st.markdown(f'<p class="answer">{plain}</p>', unsafe_allow_html=True)
        return
    level = st.segmented_control("Explain it", list(LEVELS), format_func=LEVELS.get, key="level",
                                 default="everyone", label_visibility="collapsed")
    if level in (None, "everyone"):
        st.markdown(f'<p class="answer">{plain}</p>', unsafe_allow_html=True)
        return
    des = entry["object"]["des"]
    today = pd.Timestamp.now(tz="UTC").date()
    key = ("level", des, level, str(today))
    text = None
    if _may_write(key):
        with st.spinner("Writing it out..."):
            text = kept_text(key, lambda: writer.explain(
                F.build_facts(entry, sentry, impacts, hist, sentry_failed=sentry_failed), level))
    if text:
        st.write(text)
        st.caption(CREDIT)
    else:
        st.markdown(f'<p class="answer">{plain}</p>', unsafe_allow_html=True)
        st.caption("The other reading levels aren't available just now, so here's the plain version.")


# ---- chart descriptions --------------------------------------------------------------------
def describe_chart(path, row, name, key):
    """A button that writes a fuller description of the flyby chart, for screen reader users."""
    if not ai.available():
        return
    k = ("chart", row["des"] if "des" in row else name, f"{row['approach_utc']:%Y-%m-%d %H}")
    if st.button("Describe the chart in more detail", key=key, icon=":material/description:",
                 type="tertiary"):
        st.session_state[key + "_on"] = k          # for this pass only, not every page after it
    if st.session_state.get(key + "_on") == k:
        text = None
        if _may_write(k):
            with st.spinner("Describing the chart..."):
                text = kept_text(k, lambda: writer.describe_chart(F.flyby_facts(path, row, name)))
        if text:
            st.write(text)
            st.caption(CREDIT)
        else:
            st.caption("A fuller description isn't available just now. The summary above covers the main points.")


# ---- the Ask page ---------------------------------------------------------------------------
def _evidence(evidence):
    """What JPL returned, shown when the AI's wording didn't pass the number check."""
    for ev in evidence:
        if "passes" in ev:
            rows = [{"Name": p["name"], "Closest (UTC)": p["closest_approach_utc"],
                     "Distance": km_text(p["distance_km"]) if p["distance_km"] is not None else "",
                     "Moon distances": p["distance_moon_distances"]} for p in ev["passes"]]
            st.write(f"JPL lists {ev['matching_passes']:,} matching passes from {ev['start_date']} to {ev['end_date']}.")
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True)
        elif "name" in ev and "orbit" in ev:
            st.button(f"Open {ev['name']}'s page", on_click=open_object,
                      args=(ev.get("designation") or ev["name"],), key=f"ev_{ev['name']}")
        elif "objects" in ev:
            st.dataframe(pd.DataFrame(ev["objects"]), hide_index=True)


def _headline(check):
    """A headline check's verdicts, worked out by code, shown whatever the wording said."""
    if check.get("verdict") == "Can't check" and not check.get("checks"):
        return
    st.markdown(f"**Verdict: {check['verdict']}** · {check['object']}")
    for c in check["checks"]:
        st.markdown(f"- {c['verdict']}: \"{c['claim']}\"" + _jpl_says(c))
    st.caption("Each verdict is worked out by code from JPL's numbers, allowing 15% for rounding.")
    st.button(f"Open {check['object']}'s page", on_click=open_object,
              args=(check.get("designation") or check["object"],), key="hype_open")


def ask_view():
    st.subheader("Ask")
    if not ai.available():
        st.info("The AI features are turned off on this copy of the app.")
        return
    left = min(_per_visit_left(), ai.BUDGET.left("visitor"))
    cols = st.columns(len(EXAMPLES))
    for c, (label, q) in zip(cols, EXAMPLES):
        if c.button(label, key=f"ask_ex_{label}", disabled=left <= 0, width="stretch"):
            st.session_state["ask_q"], st.session_state["ask_go"] = q, True
    with st.form("ask_form", border=False):
        st.text_area("Your question or headline", key="ask_q", max_chars=ask_ai.MAX_QUESTION_CHARS, height=90,
                     placeholder="e.g. Is anything passing closer than the Moon this week?")
        if st.form_submit_button("Ask", disabled=left <= 0, type="primary"):
            st.session_state["ask_go"] = True
    if st.session_state.pop("ask_go", False):
        q = st.session_state.get("ask_q", "")
        try:
            with st.spinner("Looking it up in JPL's data..."):
                st.session_state["ask_result"] = (q, ask_ai.ask(q))
        except ai.AIError as e:
            if e.billed:
                _count()
            st.warning(str(e))
        except Exception as e:
            ai.log.warning("ask failed: %s", e)
            st.warning("Something went wrong answering that. Try again in a minute.")
        else:
            if not st.session_state["ask_result"][1]["saved"]:
                _count()
    got = st.session_state.get("ask_result")
    if got:
        q, res = got
        st.markdown(f"**{q}**")
        checks = [ev for ev in res["evidence"] if ev.get("headline_check")]
        if res["answer"]:
            st.write(res["answer"])
            st.caption(CREDIT)
        elif not checks:
            st.info("The AI's answer had a number that didn't match JPL's data, so it isn't shown. "
                    "Here is what JPL returned for your question.")
            _evidence(res["evidence"])
        for check in checks[-1:]:
            _headline(check)
    left = max(min(_per_visit_left(), ai.BUDGET.left("visitor")), 0)
    st.caption(f"{left} AI requests left this visit. The app pays for each one, so there's a daily limit. "
               "What you type is sent to Anthropic to answer it. Don't include personal details.")


def _jpl_says(c):
    if "jpl_km" in c:
        return f" JPL: {km_text(c['jpl_km'])} on {c['jpl_pass_utc'][:10]}."
    if "jpl_m_low" in c:
        lo, hi = c["jpl_m_low"], c["jpl_m_high"]
        return f" JPL: {m_text(lo)}." if lo == hi else f" JPL: {m_text(lo)} to {m_text(hi)}, estimated."
    if "jpl_km_s" in c:
        return f" JPL: {c['jpl_km_s']} km/s."
    if "jpl_pass_utc" in c:
        return f" JPL: closest on {c['jpl_pass_utc'][:10]}."
    return ""

