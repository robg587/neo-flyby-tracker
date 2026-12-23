"""The flyby: the path past Earth drawn flat in its own plane, and the animation."""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import flyby
import jpl

import share_card
from ui.ai_ui import describe_chart
from ui.autoplay import autoplay
from ui.core import (APP_URL, KM_PER_MILE, LD_KM, dist_ticks, dist_unit, imperial, km_text, local_zone,
                     moon_times, shown_times, size_words, speed_text, to_dist, whole_dist)


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL Horizons for the path past Earth...", max_entries=300)
def load_flyby(spkid, center_tdb, half_span_s):
    return flyby.to_flyby_plane(flyby.fetch_vectors(spkid, center_tdb, half_span_s))


@st.cache_data(ttl=6 * 3600, show_spinner="Asking JPL Horizons where the Moon was...", max_entries=300)
def load_moon(center_tdb, half_span_s):
    return flyby.fetch_vectors(None, center_tdb, half_span_s, command="301")


def default_pass(hist, now):
    """The pass to show first: one within a year of today, the coming one before a past one,
    else the next one, else the last."""
    near = hist[(hist["approach_utc"] - now).abs() <= pd.Timedelta(days=365)]
    future = hist[hist["approach_utc"] >= now]
    if not near.empty:
        ahead = near[near["approach_utc"] >= now]
        return ahead.index[0] if not ahead.empty else near.index[-1]
    return future.index[0] if not future.empty else hist.index[-1]


def _tick_step(half_span_s):
    for step in (600, 1800, 3600, 3 * 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 5 * 86400):
        if half_span_s / step <= 4:
            return step
    return 10 * 86400


def _offset_label(seconds):
    """'6 hours before', '2 days after': time from closest approach, in words."""
    side = "after" if seconds > 0 else "before"
    s = abs(seconds)
    n, unit = ((round(s / 60), "minute") if s < 3600 else
               (round(s / 3600), "hour") if s < 86400 else (round(s / 86400), "day"))
    return f"{n} {unit}{'' if n == 1 else 's'} {side}"


def _km_axes(fig, extent, title):
    """Plain distance labels ('2 million', '500,000') in place of plotly's k, M and G."""
    vals, text = dist_ticks(extent)
    ticks = [-v for v in reversed(vals[1:])] + vals     # either side of Earth reads as a distance
    labels = list(reversed(text[1:])) + text
    for set_axis in (fig.update_xaxes, fig.update_yaxes):
        set_axis(range=[-extent, extent], tickvals=ticks, ticktext=labels, title_text=title, zeroline=False)
    fig.update_yaxes(scaleanchor="x", scaleratio=1)


# Marker sizes in pixels, kept in order of real size: Earth is 3.7 times the Moon's width and
# every asteroid here is far smaller than either. Only distances are to scale at wide zooms.
EARTH_PX, MOON_PX, OBJECT_PX = 20, 8, 7
# beyond this half-width the true Earth disc is under about 20 pixels across, so a marker stands in
EARTH_MARKER_FROM_KM = 150_000


def earth_enlarged(extent):
    return extent > EARTH_MARKER_FROM_KM


def _earth(fig, extent, legend=True):
    """Earth at the center: its true disc, plus a visible marker when the true disc is too small
    to see. Records which one it drew, for the caption."""
    fig.add_shape(type="circle", x0=-flyby.EARTH_RADIUS_KM, y0=-flyby.EARTH_RADIUS_KM,
                  x1=flyby.EARTH_RADIUS_KM, y1=flyby.EARTH_RADIUS_KM,
                  fillcolor="#2f6fb5", line=dict(color="#2f6fb5"))
    big = earth_enlarged(extent)
    fig.add_trace(go.Scatter(x=[0] if big else [None], y=[0] if big else [None], mode="markers+text",
                             name="Earth (enlarged to be seen)" if big else "Earth (to scale)",
                             text=["Earth"] if big else None, textposition="bottom center",
                             textfont=dict(size=11, color="#2f6fb5"),
                             marker=dict(size=EARTH_PX if big else 8, color="#2f6fb5",
                                         line=dict(color="white", width=1)), hoverinfo="name",
                             showlegend=legend))
    fig.update_layout(meta={"earth_enlarged": big})


def scale_words(fig, moon=False):
    """What on the chart is to scale and what is enlarged, in one or two sentences."""
    if (fig.layout.meta or {}).get("earth_enlarged"):
        if moon:
            return ("Distances are to scale. At this zoom Earth and the Moon would be too small to "
                    "see, so they are drawn larger, with Earth still bigger than the Moon. The red "
                    "dot is far larger than the real object.")
        return ("Distances are to scale. At this zoom Earth would be too small to see, so its "
                "marker is enlarged. The red dot is far larger than the real object.")
    return "Earth and distances are to scale. The red dot is far larger than the real object."


def flyby_figure(path, miss_km, name, extent=None, height=620, lo_km=None, hi_km=None):
    i = path.attrs["ca_index"]
    ca_time = path["time_tdb"].iloc[i]
    if extent is None:
        extent = max(path["u"].abs().max(), path["v"].abs().max()) * 1.08
    fig = go.Figure()
    # rings for scale: Earth to scale, geostationary satellites, the Moon's distance
    for radius, label, dash, show in (
            (flyby.GEO_RADIUS_KM, "Geostationary satellites", "dash", extent < 12 * flyby.GEO_RADIUS_KM),
            (LD_KM, "Moon's distance", "dot", extent > 0.8 * LD_KM)):
        if show:
            cx, cy = flyby.circle(radius)
            fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", name=label, hoverinfo="name",
                                     line=dict(color="#9e9e9e", dash=dash, width=1)))
    _earth(fig, extent)
    # the path, with hover in plain words
    secs = (path["time_tdb"] - ca_time).dt.total_seconds()
    hover = [f"{_offset_label(t) if abs(t) >= 60 else 'closest approach'}<br>"
             f"{whole_dist(d)} from Earth's center<br>{speed_text(v)}"
             for t, d, v in zip(secs, path["dist_km"], path["speed_kms"])]
    fig.add_trace(go.Scatter(x=path["u"], y=path["v"], mode="lines", name=name,
                             line=dict(color="#d62728", width=3), hovertext=hover, hoverinfo="text"))
    # time marks either side of closest approach
    inside = (path["u"].abs() <= extent) & (path["v"].abs() <= extent)
    step = _tick_step(secs[inside].abs().max())
    reach = secs[inside].abs().max()
    marks = [k * step for k in range(-int(reach // step), int(reach // step) + 1) if k]
    idx = [int((secs - m).abs().idxmin()) for m in marks]
    fig.add_trace(go.Scatter(x=path["u"].iloc[idx], y=path["v"].iloc[idx], mode="markers+text",
                             text=[_offset_label(m) for m in marks], textposition="middle right",
                             marker=dict(size=6, color="#d62728"), name="Time from closest approach",
                             hoverinfo="skip", textfont=dict(size=11)))
    # direction of travel
    j = min(len(path) - 1, i + max(3, len(path) // 6))
    k = min(len(path) - 1, j + 3)
    fig.add_annotation(x=path["u"].iloc[k], y=path["v"].iloc[k], ax=path["u"].iloc[j], ay=path["v"].iloc[j],
                       xref="x", yref="y", axref="x", ayref="y", showarrow=True, arrowhead=3,
                       arrowsize=1.5, arrowcolor="#d62728", text="")
    # JPL's 3-sigma range for the closest distance, drawn along the line from Earth's center
    if lo_km is not None and hi_km is not None and hi_km > lo_km:
        v_ca = path["v"].iloc[i]
        fig.add_trace(go.Scatter(
            x=[lo_km, hi_km], y=[v_ca, v_ca], mode="lines", name="JPL's 3-sigma range at closest approach",
            line=dict(color="rgba(213,94,0,0.45)", width=12),
            hovertext=f"Could be as close as {whole_dist(lo_km)} or as far as {whole_dist(hi_km)}",
            hoverinfo="text"))
    # closest approach
    fig.add_trace(go.Scatter(x=[path["u"].iloc[i]], y=[path["v"].iloc[i]], mode="markers",
                             marker=dict(size=11, color="#d62728", line=dict(color="white", width=2)),
                             name="Closest approach", hoverinfo="name"))
    fig.add_annotation(x=path["u"].iloc[i], y=path["v"].iloc[i], text=f"{whole_dist(miss_km)}",
                       showarrow=False, xanchor="left", xshift=10, font=dict(size=13))
    _km_axes(fig, extent, f"{dist_unit()} from Earth's center")
    fig.update_layout(height=height, margin=dict(t=20, b=10), legend=dict(orientation="h", y=-0.12),
                      )
    return fig


MOON_GRAY, MOON_EDGE = "#bdbdbd", "#616161"


def moon_on_circle(moon):
    """The Moon turned flat onto the flyby plane at its true distance from Earth, so it travels
    around the Moon's distance circle. A plain projection squashed its orbit, and seen edge-on the
    Moon seemed to pass through Earth."""
    m = moon.copy()
    flat = np.hypot(m["u"], m["v"]).replace(0, np.nan)
    true = np.sqrt(m["x"] ** 2 + m["y"] ** 2 + m["z"] ** 2)
    m["u"], m["v"] = (m["u"] / flat * true).fillna(0.0), (m["v"] / flat * true).fillna(0.0)
    return m


def moon_in_view(u, v, extent):
    return abs(u) <= 0.95 * extent and abs(v) <= 0.95 * extent


def moon_path_trace(moon, extent, rows=None):
    """The Moon's own path over the pass, faint, only where it's on the chart."""
    m = moon if rows is None else moon.iloc[rows]
    keep = [moon_in_view(a, b, extent) for a, b in zip(m["u"], m["v"])]
    if not any(keep):
        return None
    return go.Scatter(x=m["u"].where(keep), y=m["v"].where(keep), mode="lines", hoverinfo="skip",
                      showlegend=False, line=dict(color=MOON_GRAY, width=1.5), connectgaps=False)


def moon_traces(moon, k, extent, legend=False):
    """The Moon at row k, as two traces that keep their places from frame to frame. On the chart
    it's a gray dot. Off the chart, the dot is hidden and an arrow at the edge points toward it,
    labeled with its distance from Earth."""
    mu, mv = float(moon["u"].iloc[k]), float(moon["v"].iloc[k])
    if moon_in_view(mu, mv, extent):
        dot = go.Scatter(x=[mu], y=[mv], mode="markers+text", text=["Moon"], textposition="top center",
                         textfont=dict(size=11, color="#8a8a8a"), hoverinfo="skip", name="Moon", showlegend=legend,
                         marker=dict(size=MOON_PX + 2, color=MOON_GRAY, line=dict(color=MOON_EDGE, width=1)))
        edge = go.Scatter(x=[None], y=[None], mode="markers+text", text=[""], hoverinfo="skip",
                          showlegend=False, marker=dict(symbol="arrow", size=13, color=MOON_GRAY))
        return [dot, edge]
    s = 0.9 * extent / max(abs(mu), abs(mv))
    ex, ey = mu * s, mv * s
    angle = float(np.degrees(np.arctan2(mu, mv)))       # plotly turns markers clockwise from up
    if abs(ey) >= abs(ex):           # top or bottom edge: the label sits beside the arrow, toward the middle
        side = "middle left" if ex > 0 else "middle right"
    else:                            # left or right edge: the label sits inside, above the arrow
        side = "top left" if ex > 0 else "top right"
    dot = go.Scatter(x=[None], y=[None], mode="markers+text", text=[""], hoverinfo="skip", name="Moon",
                     showlegend=legend, marker=dict(size=MOON_PX + 2, color=MOON_GRAY, line=dict(color=MOON_EDGE, width=1)))
    edge = go.Scatter(x=[ex], y=[ey], mode="markers+text", hoverinfo="skip", showlegend=False,
                      text=[f"Moon this way<br>{whole_dist(float(np.hypot(mu, mv)))} from Earth"],
                      textposition=side,
                      textfont=dict(size=11, color="#8a8a8a"),
                      marker=dict(symbol="arrow", size=13, angle=angle, color=MOON_GRAY,
                                  line=dict(color=MOON_EDGE, width=1)))
    return [dot, edge]


def moon_gap_km(path, moon, k):
    """The real distance between the object and the Moon at row k, in 3D."""
    a = path[["x", "y", "z"]].iloc[k].to_numpy(dtype=float)
    b = moon[["x", "y", "z"]].iloc[k].to_numpy(dtype=float)
    return float(np.linalg.norm(a - b))


def moon_words(path, moon, extent, i_ca):
    """A sentence or two on the Moon in the animation."""
    mu, mv = float(moon["u"].iloc[i_ca]), float(moon["v"].iloc[i_ca])
    where = ("The gray dot is the Moon, moving along its own orbit while the asteroid passes." if
             moon_in_view(mu, mv, extent) else
             "The Moon is off this chart. The gray arrow at the edge points to where it is, and moves as it does.")
    return (f" {where} At closest approach the asteroid is {whole_dist(moon_gap_km(path, moon, i_ca))} "
            "from the Moon. Positions are from JPL Horizons. The Moon is drawn at its true distance from "
            "Earth, turned flat onto the asteroid's plane, so it can look closer to the path than it really is.")


def flyby_animation(path, miss_km, name, moon=None, extent=None, height=640):
    """The pass played out: a moving dot with a trail and a clock, and the Moon where it
    really was, laid onto the same plane. Plotly runs the frames in the browser."""
    i_ca = path.attrs["ca_index"]
    ca_time = path["time_tdb"].iloc[i_ca]
    if extent is None:
        extent = max(path["u"].abs().max(), path["v"].abs().max()) * 1.08
    tdb = path["time_tdb"].dt.tz_localize("UTC").reset_index(drop=True)
    clock_times, clock_zone = shown_times(jpl.tdb_to_utc(tdb).reset_index(drop=True), tdb)
    secs = (path["time_tdb"] - ca_time).dt.total_seconds().reset_index(drop=True)
    idx = flyby.frame_indices(len(path))
    if i_ca not in idx:
        idx = sorted(idx + [i_ca])

    fig = go.Figure()
    for radius, label, dash, show in (
            (flyby.GEO_RADIUS_KM, "Geostationary satellites", "dash", extent < 12 * flyby.GEO_RADIUS_KM),
            (LD_KM, "Moon's distance", "dot", extent > 0.8 * LD_KM)):
        if show:
            cx, cy = flyby.circle(radius)
            fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", name=label, hoverinfo="skip",
                                     line=dict(color="#9e9e9e", dash=dash, width=1)))
    _earth(fig, extent)
    fig.add_trace(go.Scatter(x=path["u"], y=path["v"], mode="lines", name="Full path",
                             line=dict(color="#d62728", width=1, dash="dot"), hoverinfo="skip"))
    show_moon = moon is not None and len(moon) == len(path)
    if show_moon:
        moon = moon.reset_index(drop=True)
        trail = moon_path_trace(moon, extent)
        if trail is not None:
            fig.add_trace(trail.update(name="Moon's path", showlegend=True))

    def moving(k):
        """The traces that change from frame to frame: trail, dot, and the Moon."""
        out = [go.Scatter(x=path["u"].iloc[: k + 1], y=path["v"].iloc[: k + 1], mode="lines",
                          line=dict(color="#d62728", width=3), name=name, hoverinfo="skip"),
               go.Scatter(x=[path["u"].iloc[k]], y=[path["v"].iloc[k]], mode="markers",
                          marker=dict(size=OBJECT_PX, color="#d62728", line=dict(color="white", width=1)),
                          name=name, showlegend=False, hoverinfo="skip")]
        if show_moon:
            out += moon_traces(moon, k, extent, legend=True)
        return out + [clock(k)]

    def clock(k):
        """Time and distance, as a text trace in the top left so it moves with the frames."""
        t = secs.iloc[k]
        when = "closest approach" if abs(t) < 60 else f"{_offset_label(t)} closest approach"
        return go.Scatter(x=[-extent * 0.97], y=[extent * 0.97], mode="text", textposition="bottom right",
                          text=[f"<b>{clock_times.iloc[k]:%Y-%m-%d %H:%M} {clock_zone}</b><br>{when.capitalize()}<br>"
                                f"{whole_dist(path['dist_km'].iloc[k])} from Earth's center"],
                          textfont=dict(size=13), showlegend=False, hoverinfo="skip")

    first = idx[0]
    base = len(fig.data)
    for tr in moving(first):
        fig.add_trace(tr)
    moving_ids = list(range(base, len(fig.data)))
    fig.frames = [go.Frame(data=moving(k), traces=moving_ids, name=str(k)) for k in idx]
    play = dict(frame=dict(duration=70, redraw=False), transition=dict(duration=0),
                fromcurrent=True, mode="immediate")
    fig.update_layout(
        updatemenus=[dict(type="buttons", direction="left", x=0, y=-0.07, xanchor="left", yanchor="top",
                          pad=dict(t=0, r=10), showactive=False, bgcolor="rgba(128,128,128,0.15)",
                          bordercolor="rgba(128,128,128,0.5)",
                          buttons=[dict(label="▶ Play", method="animate", args=[None, play]),
                                   dict(label="❚❚ Pause", method="animate",
                                        args=[[None], dict(frame=dict(duration=0, redraw=False),
                                                           mode="immediate")])])],
        sliders=[dict(active=0, x=0, len=1, y=-0.15, yanchor="top", pad=dict(t=0),
                      bgcolor="rgba(128,128,128,0.25)", bordercolor="rgba(128,128,128,0.5)",
                      currentvalue=dict(visible=False), tickcolor="rgba(0,0,0,0)",
                      font=dict(color="rgba(0,0,0,0)"),
                      steps=[dict(method="animate", label=str(k),
                                  args=[[str(k)], dict(frame=dict(duration=0, redraw=False),
                                                       mode="immediate")]) for k in idx])],
        height=height, margin=dict(t=20, b=150),
        legend=dict(orientation="h", y=-0.24), uirevision="flyby")
    _km_axes(fig, extent, f"{dist_unit()} from Earth's center")
    fig.update_xaxes(title_text=None)    # the y title says it, and this one ran into the buttons
    return fig


def _nice_length(limit):
    """The largest 1, 2 or 5 times a power of ten at or below limit, for the scale bar."""
    return max(m * 10 ** e for e in range(0, 13) for m in (1, 2, 5) if m * 10 ** e <= limit)


def home_extent(miss_km, path=None):
    """How much the home chart shows either side of Earth: enough to frame the closest
    approach with room around it, and the whole of the Moon's distance circle. Given the path,
    it also shrinks to fit a short one, so a slow, distant pass doesn't sit in empty space."""
    if miss_km < LD_KM:
        return max(2.5 * miss_km, 3 * flyby.EARTH_RADIUS_KM)
    extent = max(1.6 * miss_km, 1.25 * LD_KM)
    if path is not None and not path.empty:
        reach = float(max(path["u"].abs().max(), path["v"].abs().max()))
        extent = max(min(extent, 1.05 * reach), 1.25 * miss_km)
    return extent


def home_animation(path, miss_km, name, extent, height=560, moon=None):
    """The home page's flyby: a picture more than a graph. Labels sit on the chart, a line
    shows the closest approach, a scale bar replaces the axes, and only the part of the path
    inside the view is played."""
    attrs = path.attrs
    path = path.reset_index(drop=True)
    path.attrs = attrs
    i_ca = int(path.attrs["ca_index"])
    ca_time = path["time_tdb"].iloc[i_ca]
    if moon is not None and len(moon) != len(path):
        moon = None
    if moon is not None:
        moon = moon.reset_index(drop=True)
    tdb = path["time_tdb"].dt.tz_localize("UTC")
    clock_times, clock_zone = shown_times(jpl.tdb_to_utc(tdb).reset_index(drop=True), tdb)
    secs = (path["time_tdb"] - ca_time).dt.total_seconds()
    u, v = path["u"], path["v"]
    in_view = ((u.abs() <= 0.97 * extent) & (v.abs() <= 0.97 * extent)).to_numpy()
    rows = [k for k in range(len(path)) if in_view[k]] or list(range(len(path)))
    first, last = rows[0], rows[-1]
    idx = [first + k for k in flyby.frame_indices(last - first + 1, frames=80)]
    if i_ca not in idx:
        idx = sorted(idx + [i_ca])
    ux, vy = float(u.iloc[i_ca]), float(v.iloc[i_ca])
    out_dir = np.array([ux, vy]) / max(np.hypot(ux, vy), 1.0)   # from Earth toward closest approach

    # corners for the clock and scale bar: the ones the path stays farthest from
    seen = path.iloc[first:last + 1]
    corners = {(sx, sy): float(np.min(np.hypot(seen["u"] - sx * extent, seen["v"] - sy * extent)))
               for sx in (-1, 1) for sy in (-1, 1)}
    clock_at = max(corners, key=corners.get)
    bar_at = max((c for c in corners if c[1] != clock_at[1]), key=corners.get)

    fig = go.Figure()
    gray = "#8a8a8a"

    def ring(radius, label, dash):
        cx, cy = flyby.circle(radius)
        fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", hoverinfo="skip", showlegend=False,
                                 line=dict(color=gray, dash=dash, width=1)))
        # the label sits just outside the ring, on the side away from the closest approach
        lx, ly = -out_dir * radius
        fig.add_annotation(x=lx, y=ly, text=label, showarrow=False, font=dict(size=11, color=gray),
                           xanchor="right" if lx < -0.3 * radius else "left" if lx > 0.3 * radius else "center",
                           yanchor="bottom" if ly > 0.3 * radius else "top" if ly < -0.3 * radius else "middle",
                           xshift=-4 if lx < -0.3 * radius else 4 if lx > 0.3 * radius else 0,
                           yshift=4 if ly > 0.3 * radius else -4 if ly < -0.3 * radius else 0)

    if 0.6 * LD_KM < extent < 25 * LD_KM:     # farther out the circle shrinks to a dot under Earth
        ring(LD_KM, "Moon's distance", "dash")
    if extent < 12 * flyby.GEO_RADIUS_KM:
        ring(flyby.GEO_RADIUS_KM, "Geostationary satellites", "dot")
    _earth(fig, extent, legend=False)
    if not earth_enlarged(extent):            # the true disc carries no label of its own
        fig.add_annotation(x=0, y=-flyby.EARTH_RADIUS_KM, text="Earth", showarrow=False, yanchor="top",
                           yshift=-3, font=dict(size=11, color="#2f6fb5"))

    # the closest approach: a line from Earth, labeled with the answer people came for
    fig.add_trace(go.Scatter(x=[0, ux], y=[0, vy], mode="lines", hoverinfo="skip", showlegend=False,
                             line=dict(color="#d62728", width=1, dash="dot")))
    fig.add_trace(go.Scatter(x=[ux], y=[vy], mode="markers", hoverinfo="skip", showlegend=False,
                             marker=dict(size=9, color="rgba(0,0,0,0)", line=dict(color="#d62728", width=2))))
    ld = miss_km / LD_KM
    times = (f"{ld:.1f} times the Moon's distance" if ld >= 1 else
             f"{whole_dist(miss_km - flyby.EARTH_RADIUS_KM)} above the surface")
    # on the line itself, like a measurement, so it never runs off the chart. It sits on the
    # far side of the line from Earth's own label.
    above = vy >= 0 or abs(ux) > abs(vy)
    fig.add_annotation(x=ux / 2, y=vy / 2, text=f"<b>Closest, {whole_dist(miss_km)}</b><br>{times}",
                       showarrow=False, yanchor="bottom" if above else "top", yshift=18 if above else -18,
                       font=dict(size=12, color="#d62728"))

    # the whole path, faint, so you can see where it is going
    fig.add_trace(go.Scatter(x=seen["u"], y=seen["v"], mode="lines", hoverinfo="skip", showlegend=False,
                             line=dict(color="#d62728", width=1, dash="dot"), opacity=0.5))
    if moon is not None:
        trail = moon_path_trace(moon, extent, rows=list(range(first, last + 1)))
        if trail is not None:
            fig.add_trace(trail)

    # scale bar in a quiet corner
    length = _nice_length(to_dist(0.5 * extent))       # in the reader's unit
    bar_text = f"{length:,.0f} {dist_unit()}" if length < 1e6 else f"{length / 1e6:g} million {dist_unit()}"
    length = length * KM_PER_MILE if imperial() else length
    bx0 = bar_at[0] * 0.92 * extent - (length if bar_at[0] > 0 else 0)
    by = bar_at[1] * 0.92 * extent
    fig.add_trace(go.Scatter(x=[bx0, bx0 + length], y=[by, by], mode="lines+markers", hoverinfo="skip",
                             showlegend=False, line=dict(color=gray, width=2),
                             marker=dict(symbol="line-ns-open", size=8, color=gray)))
    fig.add_annotation(x=bx0 + length / 2, y=by, text=bar_text, showarrow=False, yshift=10,
                       font=dict(size=11, color=gray))

    cx, cy = clock_at[0] * 0.97 * extent, clock_at[1] * 0.97 * extent
    clock_pos = ("top" if clock_at[1] < 0 else "bottom") + (" left" if clock_at[0] > 0 else " right")

    def moving(k):
        t = secs.iloc[k]
        when = "Closest approach" if abs(t) < 60 else f"{_offset_label(t).capitalize()} closest approach"
        trail = go.Scatter(x=u.iloc[first:k + 1], y=v.iloc[first:k + 1], mode="lines", hoverinfo="skip",
                           showlegend=False, line=dict(color="#d62728", width=3))
        dot = go.Scatter(x=[u.iloc[k]], y=[v.iloc[k]], mode="markers", hoverinfo="skip", showlegend=False,
                         marker=dict(size=OBJECT_PX + 2, color="#d62728", line=dict(color="white", width=1)))
        clock = go.Scatter(x=[cx], y=[cy], mode="text", textposition=clock_pos, hoverinfo="skip",
                           showlegend=False, textfont=dict(size=13),
                           text=[f"<b>{name}</b> · {clock_times.iloc[k]:%b %d, %H:%M} {clock_zone}<br>{when}<br>"
                                 f"{whole_dist(path['dist_km'].iloc[k])} away · {speed_text(path['speed_kms'].iloc[k])}"])
        return [trail, dot] + (moon_traces(moon, k, extent) if moon is not None else []) + [clock]

    base = len(fig.data)
    for tr in moving(first):
        fig.add_trace(tr)
    ids = list(range(base, len(fig.data)))
    fig.frames = [go.Frame(data=moving(k), traces=ids, name=str(k)) for k in idx]
    play = dict(frame=dict(duration=80, redraw=False), transition=dict(duration=0),
                fromcurrent=True, mode="immediate")
    fig.update_layout(
        updatemenus=[dict(type="buttons", direction="left", x=0, y=0, xanchor="left", yanchor="top",
                          pad=dict(t=0, r=10), showactive=False, bgcolor="rgba(128,128,128,0.15)",
                          bordercolor="rgba(128,128,128,0.5)",
                          buttons=[dict(label="▶ Play", method="animate", args=[None, play]),
                                   dict(label="❚❚ Pause", method="animate",
                                        args=[[None], dict(frame=dict(duration=0, redraw=False),
                                                           mode="immediate")])])],
        sliders=[dict(active=0, x=0, len=1, y=0, yanchor="top", pad=dict(t=44),   # its own row, under the buttons
                      bgcolor="rgba(128,128,128,0.25)", bordercolor="rgba(128,128,128,0.5)",
                      currentvalue=dict(visible=False), tickcolor="rgba(0,0,0,0)",
                      font=dict(color="rgba(0,0,0,0)"),
                      steps=[dict(method="animate", label=str(k),
                                  args=[[str(k)], dict(frame=dict(duration=0, redraw=False),
                                                       mode="immediate")]) for k in idx])],
        height=height, margin=dict(t=10, b=100, l=10, r=10), showlegend=False,
        uirevision="flyby", meta={"earth_enlarged": earth_enlarged(extent),
                                  "moon": moon_words(path, moon, extent, i_ca) if moon is not None else ""})
    for set_axis in (fig.update_xaxes, fig.update_yaxes):
        set_axis(range=[-extent, extent], visible=False, constrain="domain")
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig


def _side(u, v):
    """Where a chart point sits, seen from Earth at the center, in words."""
    ang = np.degrees(np.arctan2(v, u)) % 360
    names = ["right", "upper right", "top", "upper left", "left", "lower left", "bottom", "lower right"]
    return names[int(((ang + 22.5) % 360) // 45)]


def path_words(path):
    """The chart in words, for screen readers: where the red path starts and ends and which side
    of Earth it passes. Worked out from the path itself."""
    i = path.attrs["ca_index"]
    first, ca, last = path.iloc[0], path.iloc[i], path.iloc[-1]
    return (f"In the chart, the red line is its path. It comes in from the {_side(first['u'], first['v'])} "
            f"of the chart, passes Earth on the {_side(ca['u'], ca['v'])} side at its closest, and leaves "
            f"toward the {_side(last['u'], last['v'])}.")


def flyby_section(spkid, row):
    st.markdown("**The flyby**")
    miss_km, speed = float(row["miss_km"]), float(row["speed_kms"] or 0)
    half = flyby.half_span_seconds(miss_km, speed)
    try:
        path = load_flyby(spkid, row["approach_time"].tz_localize(None).to_pydatetime(), half)
    except Exception as e:
        st.warning(f"Could not get the path from JPL Horizons. {e}")
        return
    if path.empty:
        st.write("JPL Horizons returned no positions for this pass.")
        return
    name = row.get("name", "Path")
    lo_km, hi_km = row["miss_min_ld"] * LD_KM, row["miss_max_ld"] * LD_KM
    near, zoom = None, None
    if miss_km < LD_KM:
        # close passes get a second chart zoomed in on Earth, with its own finer path
        zoom = max(2.5 * miss_km, 3 * flyby.EARTH_RADIUS_KM)
        try:
            near = load_flyby(spkid, row["approach_time"].tz_localize(None).to_pydatetime(),
                              1.6 * zoom / max(speed, 0.5))
        except Exception:
            near = None
        left, right = st.columns(2)
        with left:
            st.caption("Close up" + ("" if earth_enlarged(zoom) else ", Earth to scale"))
            if near is not None and not near.empty:
                st.plotly_chart(flyby_figure(near, miss_km, name, extent=zoom, height=480, lo_km=lo_km, hi_km=hi_km),
                                width="stretch")
            else:
                st.write("The close up could not be loaded.")
        with right:
            st.caption("Wider view, out past the Moon's distance")
            st.plotly_chart(flyby_figure(path, miss_km, name, height=480, lo_km=lo_km, hi_km=hi_km),
                            width="stretch")
    else:
        st.plotly_chart(flyby_figure(path, miss_km, name, lo_km=lo_km, hi_km=hi_km), width="stretch")
    alt = miss_km - flyby.EARTH_RADIUS_KM
    where = (f"{whole_dist(alt)} above the surface" if alt < 2 * flyby.GEO_RADIUS_KM else
             f"{row['miss_ld']:.2f} times the Moon's distance")
    lines = [f"Closest approach was {whole_dist(miss_km)} from Earth's center, {where}."]
    if miss_km < flyby.GEO_RADIUS_KM:
        lines.append("That is inside the ring of geostationary satellites.")
    elif miss_km < LD_KM:
        lines.append("That is inside the Moon's orbit.")
    # Only inside the Moon's distance, over a few days, is the bend mostly Earth's pull. Farther
    # out, a geocentric path also curves because Earth and the object both circle the Sun.
    bend = flyby.bend_degrees(path)
    if miss_km < LD_KM and half <= 3 * 86400 and bend >= 1:
        lines.append(f"Earth's gravity bent its path by about {bend:.0f}° as it went by.")
    if hi_km - lo_km > 1:
        seen = (hi_km - lo_km) > 0.01 * miss_km
        lines.append(f"JPL's 3-sigma range for the closest distance is {to_dist(lo_km):,.0f} to {whole_dist(hi_km)}"
                     + (", shown as the shaded bar." if seen else
                        ", too narrow to see at this scale. The orbit is very well known."))
    st.write(" ".join(lines))
    st.write(path_words(path))
    describe_chart(path, row, name, key="describe_flyby")
    st.caption("Seen from straight above the plane the object moved in, with Earth at the center. "
               + (("In the wider view, distances are to scale and Earth's marker is enlarged so you "
                   "can see it. " if miss_km < LD_KM else "Distances are to scale. Earth's marker is "
                   "enlarged so you can see it. ")
                  if earth_enlarged(max(path["u"].abs().max(), path["v"].abs().max()) * 1.08)
                  else "Earth and distances are to scale. ")
               + "The dotted circle marks the Moon's distance, not where the "
               "Moon was. Marks show time before and after closest approach. Path from JPL "
               "Horizons, using JPL's current orbit.")

    # the same pass, played out
    st.markdown("**Watch it go by**")
    center = row["approach_time"].tz_localize(None).to_pydatetime()
    if miss_km < LD_KM and near is not None and not near.empty:
        # the close up: the Moon is usually off this scale, so an arrow at the edge points to it
        try:
            moon = moon_on_circle(flyby.project(load_moon(center, 1.6 * zoom / max(speed, 0.5)), near))
        except Exception:
            moon = None
        fig = flyby_animation(near, miss_km, name, moon=moon, extent=zoom)
        st.plotly_chart(fig, width="stretch")
        note = moon_words(near, moon, zoom, near.attrs["ca_index"]) if moon is not None and len(moon) == len(near) else ""
        st.caption("The close up, played out. Press Play or drag the slider. " + scale_words(fig, "gray dot" in note) + note)
    else:
        try:
            moon = moon_on_circle(flyby.project(load_moon(center, half), path))
        except Exception:
            moon = None
        fig = flyby_animation(path, miss_km, name, moon=moon)
        st.plotly_chart(fig, width="stretch")
        moon_note = ""
        if moon is not None and len(moon) == len(path):
            extent = max(path["u"].abs().max(), path["v"].abs().max()) * 1.08
            moon_note = moon_words(path, moon, extent, path.attrs["ca_index"])
        moon_note = " " + scale_words(fig, "gray dot" in moon_note) + moon_note
        st.caption("Press Play or drag the slider." + moon_note)
    future = row["approach_utc"] > pd.Timestamp.now(tz="UTC")
    st.caption(("Predicted" if future else "Computed") + " from JPL's current orbit for this "
               "object. Positions are JPL's best estimate, not a certainty.")
    share_image_button(row, near if (miss_km < LD_KM and near is not None and not near.empty) else path,
                       key="share_object")



# Part of the home figure's cache key. Streamlit's cache only notices changes to the cached
# function's own code, so a chart redesign elsewhere in this file kept serving the old chart
# for up to an hour. Hashing the file, and the two it draws on, throws old charts away whenever one changes.
_CHART_VERSION = hashlib.sha1(b"".join(
    f.read_bytes() for f in (Path(__file__), Path(__file__).with_name("core.py"),
                             Path(__file__).parent.parent / "flyby.py"))).hexdigest()[:12]


@st.cache_resource(max_entries=32, ttl=3600, show_spinner=False)
def _home_figure(des, center, miss_km, speed, name, tz_key, version=None):
    """The home page animation, built once per pass and time zone and shared by every visit.
    Building it takes most of a visit's server time, so this keeps busy hours cheap.
    tz_key is only part of the cache key: the clock reads the zone and units from the session."""
    if miss_km < LD_KM:
        half = 1.6 * home_extent(miss_km) / max(speed, 0.5)
    else:
        half = flyby.half_span_seconds(miss_km, speed)
    path = load_flyby(jpl.horizons_id(des), center, half)
    try:
        moon = moon_on_circle(flyby.project(load_moon(center, half), path))
    except Exception:
        moon = None                      # the pass still plays without the Moon
    return _locked(home_animation(path, miss_km, name, home_extent(miss_km, path), moon=moon)), path


def _locked(fig):
    """No zoom or pan on the home page: a stray drag there zoomed into empty space and lost Earth.
    The object page keeps zoom for a closer look."""
    fig.update_xaxes(fixedrange=True)
    fig.update_yaxes(fixedrange=True)
    fig.update_layout(dragmode=False)
    return fig


def home_flyby(row):
    """The animation alone, for the home page: one pass, played out, with a short caption."""
    miss_km, speed = float(row["miss_km"]), float(row["speed_kms"] or 0)
    center = row["approach_time"].tz_localize(None).to_pydatetime()
    tz_key = (st.session_state["tz"], local_zone() if st.session_state["tz"] == "local" else None,
              st.session_state.get("units", "km"))
    try:
        fig, path = _home_figure(row["des"], center, miss_km, speed, row.get("name", "Path"), tz_key,
                                 _CHART_VERSION)
    except Exception:
        st.caption("The flyby couldn't be loaded from JPL Horizons just now. Try again in a minute.")
        return
    st.plotly_chart(fig, width="stretch", key="home_flyby")
    autoplay("home_flyby", f"{row['des']}|{center:%Y%m%d%H%M}")
    share_image_button(row, path, key="share_home")
    if miss_km >= LD_KM:
        why = (" This far out, Earth's pull barely bends the path, so it looks almost straight. "
               "The slight curve comes mostly from Earth and the asteroid both moving around the Sun.")
    else:
        bend = flyby.bend_degrees(path)
        why = (f" Earth's gravity bends its path by about {bend:.0f}° as it goes by." if bend >= 1 else
               " It moves too fast for Earth's gravity to bend its path much.")
    st.caption("It plays once on its own. Press Play to watch it again. You're looking down on its path, with Earth at the "
               "center. " + scale_words(fig, "gray dot" in fig.layout.meta.get("moon", "")) + " The path is predicted from JPL's "
               "current orbit." + why + fig.layout.meta.get("moon", ""))


@st.cache_data(max_entries=64, ttl=3600, show_spinner=False)
def _card(title, lines, footer, path_u, path_v, miss_km):
    """The share image, drawn once per pass rather than on every visit."""
    return share_card.make_card(title, list(lines), footer, path_u=path_u, path_v=path_v, miss_km=miss_km)


def share_image_button(row, path, key):
    """A download button for a 1200 x 630 image of this pass, sized for social posts."""
    future = row["approach_utc"] > pd.Timestamp.now(tz="UTC")
    name = row.get("name", "This asteroid")
    lines = [f"{row['approach_utc']:%b %d, %Y at %H:%M} UTC.",
             f"{moon_times(row['miss_ld'])[0].upper()}{moon_times(row['miss_ld'])[1:]}, "
             f"{km_text(row['miss_km'])} from Earth's center."]
    words = size_words(row)
    if words:
        lines.append(words[0].upper() + words[1:] + ".")
    png = _card(f"{name} {'passes' if future else 'passed'} Earth", tuple(lines),
                f"{APP_URL.replace('https://', '')} · Data: NASA/JPL",
                tuple(path["u"]) if path is not None else None,
                tuple(path["v"]) if path is not None else None, float(row["miss_km"]))
    st.download_button("Download a share image", png, file_name=f"{name.replace(' ', '_')}_flyby.png",
                       mime="image/png", key=key,
                       help="A 1200 by 630 picture of this pass, the size social sites use.")
