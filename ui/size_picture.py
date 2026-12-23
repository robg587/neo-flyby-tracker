"""The asteroid drawn to scale next to the familiar thing its size is compared with, so the
words "about the size of the Eiffel Tower" come with a picture. Plain SVG, no images to load."""
import base64
import html
import math

import numpy as np

import jpl

# Side views of each familiar thing, as (width m, height m, shapes). Each shape is a polygon in a
# box from (0, 0) at bottom left to (1, 1) at top right, stretched to the thing's real size.
SHAPES = {
    "a car": (4.5, 1.5, [[(0, .12), (0, .5), (.22, .56), (.32, 1), (.72, 1), (.84, .56), (1, .5), (1, .12)]]),
    "a bus": (12, 3.2, [[(0, .1), (0, 1), (.97, 1), (1, .85), (1, .1)]]),
    "a tennis court": (24, 1.07, [[(0, 0), (0, .08), (1, .08), (1, 0)], [(.49, 0), (.49, 1), (.51, 1), (.51, 0)]]),
    "a blue whale": (30, 5, [[(0, .45), (.08, .8), (.35, 1), (.7, .85), (.85, .55), (.92, .55), (1, .95),
                              (.97, .5), (1, .05), (.92, .4), (.85, .4), (.6, .15), (.25, .1), (.05, .2)]]),
    "the Statue of Liberty": (12, 46, [[(.1, 0), (.25, .55), (.3, .7), (.4, .75), (.42, .82), (.5, .86),
                                        (.58, .82), (.6, .75), (.7, .72), (.78, .95), (.74, 1), (.84, 1),
                                        (.82, .95), (.74, .68), (.7, .55), (.9, 0)]]),
    "a jumbo jet": (70, 19, [[(0, .25), (.05, .45), (.9, .45), (.95, 1), (1, 1), (1, .3), (.9, .2), (.05, .15)],
                             [(.35, .3), (.55, .3), (.62, .05), (.55, .05)]]),
    "a football field": (110, 10, [[(0, 0), (0, .04), (1, .04), (1, 0)],
                                   [(0, 0), (0, 1), (.01, 1), (.01, 0)], [(.99, 0), (.99, 1), (1, 1), (1, 0)]]),
    "the Washington Monument": (17, 169, [[(0, 0), (.15, .94), (.5, 1), (.85, .94), (1, 0)]]),
    "the Eiffel Tower": (125, 330, [[(0, 0), (.3, .35), (.44, .7), (.48, 1), (.52, 1), (.56, .7), (.7, .35),
                                     (1, 0), (.75, 0), (.5, .2), (.25, 0)]]),
    "the Empire State Building": (57, 443, [[(0, 0), (0, .2), (.1, .2), (.1, .6), (.25, .6), (.25, .8),
                                             (.4, .8), (.45, .87), (.48, 1), (.52, 1), (.55, .87),
                                             (.6, .8), (.75, .8), (.75, .6), (.9, .6), (.9, .2), (1, .2), (1, 0)]]),
}
W, H, PAD, GROUND = 360, 175, 12, 140
THING, ROCK = "#7d8796", "#a8744a"


FLAT = ("a tennis court", "a football field")     # nearly invisible from the side


def _thing_for(size_m):
    """The nearest familiar thing that reads well from the side, or the biggest one for very large
    asteroids. Flat things are skipped, so the picture can name a different thing than the words."""
    if size_m >= 600:
        return "the Empire State Building"
    refs = [r for r in jpl.SIZE_REFERENCES if r[1] not in FLAT]
    return min(refs, key=lambda r: abs(math.log(size_m / r[0])))[1]


def _rock(cx, cy, r):
    """A lumpy round shape. The same lumps every time, so the picture doesn't change on reload."""
    pts = []
    for i in range(14):
        a = 2 * math.pi * i / 14
        k = 1 + 0.09 * math.sin(3 * a + 1) + 0.05 * math.cos(5 * a)
        pts.append(f"{cx + r * k * math.cos(a):.1f},{cy + r * k * math.sin(a):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{ROCK}"/>'


def _draw(shapes, x0, w, h, s):
    out = []
    for poly in shapes:
        pts = " ".join(f"{x0 + px * w * s:.1f},{GROUND - py * h * s:.1f}" for px, py in poly)
        out.append(f'<polygon points="{pts}" fill="{THING}"/>')
    return "".join(out)


def size_svg(size_m, fmt):
    """An SVG of the asteroid (size_m wide) beside a familiar thing, to scale. fmt turns meters
    into words in the reader's units. Empty if there's no size."""
    if size_m is None or not np.isfinite(size_m) or size_m <= 0:
        return ""
    name = _thing_for(size_m)
    tw, th, shapes = SHAPES[name]
    gap = max(size_m, tw) * 0.35
    span = tw + gap + size_m
    s = min((W - 2 * PAD) / span, (GROUND - 30) / max(th, size_m))
    x = PAD + ((W - 2 * PAD) - span * s) / 2
    parts = [_draw(shapes, x, tw, th, s)]
    tx = x + tw * s / 2
    x += (tw + gap) * s
    r = size_m * s / 2
    parts.append(_rock(x + r, GROUND - r, r))
    ax = x + r
    thing_size = f"{fmt(max(tw, th))} {'tall' if th > tw else 'long'}"
    desc = f"The asteroid, about {fmt(size_m)} wide, drawn to scale next to {name}, {thing_size}."
    label = 'font-size="12" fill="#8a8a8a" text-anchor="middle" font-family="sans-serif"'
    thing = name[0].upper() + name[1:]
    # keep the two names from running into each other: about 6.5 px a letter at this size
    tx = max(tx, PAD + len(thing) * 3.3)
    ay = GROUND + (30 if ax - tx < (len(thing) + 13) * 3.4 else 16)
    svg = (f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">'
            f'<line x1="0" y1="{GROUND}" x2="{W}" y2="{GROUND}" stroke="#8a8a8a" stroke-width="1"/>'
            + "".join(parts) +
            f'<text x="{tx:.0f}" y="{GROUND + 16}" {label}>{thing}</text>'
            f'<text x="{ax:.0f}" y="{ay}" {label}>This asteroid</text></svg>')
    # Streamlit strips inline SVG, so it goes in as an image with the description as its alt text
    data = base64.b64encode(svg.encode()).decode()
    return (f'<img src="data:image/svg+xml;base64,{data}" alt="{html.escape(desc)}" '
            f'style="width:100%;max-width:{W * 1.4:.0f}px">')
