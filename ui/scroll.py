"""Scroll to a section of the page once it has drawn, for links like "Where to look"."""
import streamlit as st

_JS = """
export default function(component) {
    const { data } = component;
    if (!data || !data.target) return;
    window.__neoScrolled = window.__neoScrolled || {};
    if (window.__neoScrolled[data.nonce]) return;
    let tries = 0;
    const wait = setInterval(() => {
        const el = document.getElementById(data.target);
        if (el) {
            clearInterval(wait);
            window.__neoScrolled[data.nonce] = true;
            setTimeout(() => el.scrollIntoView({ behavior: "smooth", block: "start" }), 300);
        } else if (++tries > 60) {
            clearInterval(wait);
        }
    }, 200);
}
"""
_scroll = st.components.v2.component("scroll_to", js=_JS)


def scroll_to(target, nonce):
    try:
        _scroll(key="scroll_to", data={"target": target, "nonce": str(nonce)}, height=0)
    except Exception:
        pass
