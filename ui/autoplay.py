"""Play the home flyby once, on its own, the first time it scrolls into view. Built on
st.components.v2, which runs this small script in the page. It presses the chart's own Play
button, so Pause and the slider work as usual. People who ask their device for reduced
motion don't get it."""
import streamlit as st

_JS = """
export default function(component) {
    const { data } = component;
    const target = data && data.target;
    const id = data && data.id;
    if (!target || !id) return;
    window.__neoAutoplayed = window.__neoAutoplayed || {};
    if (window.__neoAutoplayed[id]) return;           // once per pass per page load
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const press = (box) => {
        const play = box.querySelector(".updatemenu-button");
        if (!play) return false;
        window.__neoAutoplayed[id] = true;
        play.dispatchEvent(new MouseEvent("click", { bubbles: true }));
        return true;
    };
    let tries = 0;
    const wait = setInterval(() => {                  // the chart draws a moment after this runs
        const box = document.querySelector(".st-key-" + target);
        if (box && box.querySelector(".updatemenu-button")) {
            clearInterval(wait);
            const seen = new IntersectionObserver((entries) => {
                if (entries.some((e) => e.isIntersecting) && !window.__neoAutoplayed[id]) {
                    seen.disconnect();
                    setTimeout(() => press(box), 600);    // a beat to take in the still picture
                }
            }, { threshold: 0.5 });
            seen.observe(box);
        } else if (++tries > 50) {
            clearInterval(wait);
        }
    }, 200);
}
"""
_autoplay = st.components.v2.component("flyby_autoplay", js=_JS)


def autoplay(target_key, pass_id):
    """Press Play on the chart whose Streamlit key is target_key, once for pass_id."""
    try:
        _autoplay(key=f"autoplay_{target_key}", data={"target": target_key, "id": pass_id}, height=0)
    except Exception:        # no browser, e.g. in headless tests
        pass
