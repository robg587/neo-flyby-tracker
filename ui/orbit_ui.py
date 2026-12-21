"""A 3D view of an object's orbit around the Sun next to Earth's."""
import numpy as np
import plotly.graph_objects as go
import streamlit as st

import jpl
import orbit3d

EARTH_BLUE, OBJECT_COLOR, SUN = "#0072B2", "#D55E00", "#E69F00"


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def elements_from_sbdb(orbit):
    el = {e["name"]: _num(e.get("value")) for e in orbit.get("elements", [])}
    el["epoch"] = _num(orbit.get("epoch"))
    need = ("a", "e", "i", "om", "w", "ma", "n", "epoch")
    if any(not np.isfinite(el.get(k, np.nan)) for k in need) or el["e"] >= 1:
        return None          # missing data, or a hyperbolic orbit with no ellipse to draw
    return el


def orbit_figure(el, name, jd, moid_au=None, height=560):
    obj = orbit3d.orbit_path(el["a"], el["e"], el["i"], el["om"], el["w"], n=721)
    earth = orbit3d.earth_path(jd, n=721)
    p_obj, p_earth = orbit3d.position_at(el, jd), orbit3d.earth_position(jd)
    near_a, near_b, _ = orbit3d.closest_points(obj, earth)
    fig = go.Figure()
    line = lambda pts, nm, color, dash=None: go.Scatter3d(
        x=pts[:, 0], y=pts[:, 1], z=pts[:, 2], mode="lines", name=nm, hoverinfo="name",
        line=dict(color=color, width=5, dash=dash))
    fig.add_trace(line(earth, "Earth's orbit", EARTH_BLUE))
    fig.add_trace(line(obj, f"{name}'s orbit", OBJECT_COLOR))
    fig.add_trace(go.Scatter3d(x=[0], y=[0], z=[0], mode="markers", name="Sun", hoverinfo="name",
                               marker=dict(size=9, color=SUN)))
    fig.add_trace(go.Scatter3d(x=[p_earth[0]], y=[p_earth[1]], z=[p_earth[2]], mode="markers",
                               name="Earth at this pass", hoverinfo="name",
                               marker=dict(size=6, color=EARTH_BLUE)))
    fig.add_trace(go.Scatter3d(x=[p_obj[0]], y=[p_obj[1]], z=[p_obj[2]], mode="markers",
                               name=f"{name} at this pass", hoverinfo="name",
                               marker=dict(size=6, color=OBJECT_COLOR, symbol="diamond")))
    gap = f" ({moid_au * jpl.AU_KM:,.0f} km, from JPL)" if moid_au is not None and np.isfinite(moid_au) else ""
    fig.add_trace(go.Scatter3d(x=[near_a[0], near_b[0]], y=[near_a[1], near_b[1]], z=[near_a[2], near_b[2]],
                               mode="lines+markers", name="Where the orbits come closest" + gap,
                               hoverinfo="name", line=dict(color="#999999", width=4),
                               marker=dict(size=3, color="#999999")))
    reach = max(np.abs(obj).max(), 1.05)
    axis = dict(range=[-reach, reach], title_text="AU from the Sun", showbackground=False, zeroline=False)
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=10, b=0),
                      legend=dict(orientation="h", y=-0.02),
                      scene=dict(xaxis=axis, yaxis=axis, zaxis=dict(axis, range=[-reach / 2, reach / 2]),
                                 aspectmode="manual", aspectratio=dict(x=1, y=1, z=0.5),
                                 camera=dict(eye=dict(x=0.9, y=-1.3, z=0.8))))
    return fig


def orbit_section(orbit, name, row):
    """Draw the orbit beside Earth's, with both bodies placed at the chosen pass."""
    el = elements_from_sbdb(orbit)
    if el is None:
        return
    st.subheader("Its orbit around the Sun")
    jd = orbit3d.jd_from_timestamp(row["approach_time"])
    moid = _num(orbit.get("moid"))
    st.plotly_chart(orbit_figure(el, name, jd, moid), width="stretch")
    period = 360 / el["n"] / 365.25
    st.caption(
        f"Chart summary: {name} goes around the Sun every {period:.2f} years, between "
        f"{el['a'] * (1 - el['e']):.2f} and {el['a'] * (1 + el['e']):.2f} AU from it (Earth stays "
        f"near 1 AU). Its orbit is tilted {el['i']:.1f}° to Earth's. Drag to turn it. 1 AU (astronomical unit) is "
        "Earth's average distance from the Sun, about 150 million km. Positions use a simple two-body orbit, good for the shape and "
        "where the orbits meet but not for exact distances. The close approach and orbit gap "
        "numbers elsewhere on this page are JPL's own.")
