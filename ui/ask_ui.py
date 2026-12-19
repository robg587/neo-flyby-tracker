"""The "Ask about this asteroid" box on the object page."""
import streamlit as st

import ask

EXAMPLES = ("When is its next close pass?", "How big is it?", "Could it hit Earth?")


def ask_section(entry, sentry, impacts, hist, sentry_failed=False):
    st.subheader("Ask about this asteroid")
    if not ask.available():
        st.caption("Questions are turned off on this copy of the app.")
        return
    facts = ask.build_facts(entry, sentry, impacts, hist, sentry_failed=sentry_failed)
    des = entry["object"]["des"]
    used = st.session_state.setdefault("ask_used", 0)
    left = min(ask.PER_VISIT_LIMIT - used, ask.BUDGET.left())

    cols = st.columns(len(EXAMPLES))
    for col, q in zip(cols, EXAMPLES):
        if col.button(q, key=f"ask_ex_{q}", disabled=left <= 0):
            st.session_state["ask_q"] = q
            st.session_state["ask_go"] = True
    with st.form("ask_form", clear_on_submit=False, border=False):
        st.text_input("Your question", key="ask_q", max_chars=ask.MAX_QUESTION_CHARS,
                      placeholder="e.g. How fast will it be going?")
        if st.form_submit_button("Ask", disabled=left <= 0):
            st.session_state["ask_go"] = True

    if st.session_state.pop("ask_go", False):
        question = st.session_state.get("ask_q", "")
        try:
            with st.spinner("Reading JPL's data..."):
                answer, saved = ask.ask(question, facts)
        except ask.AskError as e:
            if e.billed:
                st.session_state["ask_used"] = used + 1
            st.warning(str(e))
        else:
            if not saved:
                st.session_state["ask_used"] = used + 1
            st.session_state["ask_answer"] = (des, question, answer)

    last = st.session_state.get("ask_answer")
    if last and last[0] == des:
        st.markdown(f"**{last[1]}**")
        st.write(last[2])
    st.caption("Answered by Claude, an AI model from Anthropic, using only the JPL data on this page. "
               "AI can make mistakes, so check the numbers above. Your question is sent to Anthropic. "
               f"{max(ask.PER_VISIT_LIMIT - st.session_state['ask_used'], 0)} questions left this visit.")
