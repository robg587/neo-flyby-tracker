"""Remember small settings in the reader's own browser (localStorage), never on the server or
in the page address: their location, miles or km, and whether they've seen the welcome note.
Built on st.components.v2, which runs this small script in the page."""
import streamlit as st

_JS = """
export default function(component) {
    const { data, setStateValue } = component;
    const KEY = "neo-flyby-tracker." + ((data && data.name) || "site");
    try {
        if (data && data.action === "save" && data.value) localStorage.setItem(KEY, data.value);
        if (data && data.action === "forget") localStorage.removeItem(KEY);
        setStateValue("saved", localStorage.getItem(KEY) || "");
    } catch (e) {
        setStateValue("saved", "");      // storage blocked, e.g. private browsing
    }
}
"""
_store = st.components.v2.component("site_store", js=_JS)


def device_value(name, action=None, value=""):
    """Read the value saved under name on this device ('' if none). action 'save' stores
    value first, 'forget' clears it."""
    try:
        result = _store(key=f"store_{name}", data={"name": name, "action": action, "value": value},
                        default={"saved": ""}, on_saved_change=lambda: None, height=0)
        return (result or {}).get("saved", "") or ""
    except Exception:        # no browser, e.g. in headless tests
        return ""


def site_store(action=None, value=""):
    """The saved location as 'lat,lon' ('' if none)."""
    return device_value("site", action, value)


def parse_site(text):
    """'51.48,-0.01' to (51.48, -0.01), or None."""
    try:
        lat, lon = (float(x) for x in text.split(","))
    except (ValueError, AttributeError):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None
