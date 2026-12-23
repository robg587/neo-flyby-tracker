"""A "Use my location" button. The browser asks the reader's permission, then sends back the
position, rounded to 0.01° (about 1 km) before it leaves the page."""
import streamlit as st

_HTML = """<button type="button" class="locate">📍 Use my location</button><span class="msg"></span>"""
_CSS = """
.locate { font: inherit; font-size: 0.95rem; padding: 0.45rem 0.9rem; border-radius: 0.5rem;
          border: 1px solid rgba(128,128,128,0.45); background: transparent; color: inherit; cursor: pointer; }
.locate:hover { border-color: #d62728; color: #d62728; }
.msg { margin-left: 0.75rem; font-size: 0.85rem; opacity: 0.75; }
"""
_JS = """
export default function(component) {
    const { setTriggerValue, parentElement } = component;
    const button = parentElement.querySelector(".locate");
    const msg = parentElement.querySelector(".msg");
    button.onclick = () => {
        if (!navigator.geolocation) { msg.textContent = "This browser can't share a location."; return; }
        msg.textContent = "Asking your browser...";
        navigator.geolocation.getCurrentPosition(
            (p) => {
                msg.textContent = "";
                const r = (x) => Math.round(x * 100) / 100;
                setTriggerValue("pos", r(p.coords.latitude) + "," + r(p.coords.longitude));
            },
            (e) => {
                msg.textContent = e.code === 1 ? "Location permission was turned down. You can type it below instead."
                                               : "Couldn't get a location just now. You can type it below instead.";
            },
            { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
    };
}
"""
_locate = st.components.v2.component("locate_me", html=_HTML, css=_CSS, js=_JS)


def locate_button(key="locate"):
    """Draw the button. Returns 'lat,lon' on the run right after the reader shares a location,
    else ''."""
    try:
        result = _locate(key=key, on_pos_change=lambda: None)
        return (getattr(result, "pos", None) or "") if result else ""
    except Exception:        # no browser, e.g. in headless tests
        return ""
