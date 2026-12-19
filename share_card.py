"""A 1200 x 630 share image for one pass: name, date, distance, size and the path past Earth.
1200 x 630 is the size LinkedIn, X and Facebook use for link previews."""
import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "assets" / "fonts"
W, H = 1200, 630
BG, TEXT, MUTED = (12, 18, 32), (240, 242, 246), (150, 160, 178)
RED, BLUE, GRAY = (213, 94, 0), (0, 114, 178), (110, 118, 132)
EARTH_RADIUS_KM, MOON_KM = 6371.0, 384_400.0


def _font(size, bold=False):
    try:
        return ImageFont.truetype(str(FONTS / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)
    except OSError:
        return ImageFont.load_default(size=size)


def _wrap(draw, text, font, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = w
    return lines + ([line] if line else [])


def make_card(title, lines, footer, path_u=None, path_v=None, miss_km=None):
    """title: e.g. '2026 YV passes Earth'. lines: short sentences under it. path_u/path_v: the
    flyby path in km (from flyby.to_flyby_plane), drawn to scale on the right if given."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, text_w = 60, 620 if path_u is not None else 1080
    d.text((left, 52), "NEO FLYBY TRACKER", font=_font(22, True), fill=RED)
    y = 100
    for ln in _wrap(d, title, _font(52, True), text_w)[:2]:
        d.text((left, y), ln, font=_font(52, True), fill=TEXT)
        y += 64
    y += 18
    for sentence in lines:
        for ln in _wrap(d, sentence, _font(28), text_w):
            d.text((left, y), ln, font=_font(28), fill=TEXT)
            y += 38
        y += 12
    d.text((left, H - 64), footer, font=_font(20), fill=MUTED)

    if path_u is not None and len(path_u):
        u, v = np.asarray(path_u, float), np.asarray(path_v, float)
        cx, cy, box = 960, 300, 230                        # center and half-size of the drawing
        reach = max(np.abs(u).max(), np.abs(v).max(), 3 * EARTH_RADIUS_KM) * 1.05
        k = box / reach
        if MOON_KM * k <= box * 1.2:                      # the Moon's distance, if it fits
            r = MOON_KM * k
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=GRAY, width=2)
        r_e = max(EARTH_RADIUS_KM * k, 4)                  # Earth to scale, at least a dot
        d.ellipse([cx - r_e, cy - r_e, cx + r_e, cy + r_e], fill=BLUE)
        pts = [(cx + a * k, cy - b * k) for a, b in zip(u, v) if abs(a) <= reach and abs(b) <= reach]
        if len(pts) > 1:
            d.line(pts, fill=RED, width=5, joint="curve")
        i = int(np.argmin(np.hypot(u, v)))
        px_, py_ = cx + u[i] * k, cy - v[i] * k
        d.ellipse([px_ - 9, py_ - 9, px_ + 9, py_ + 9], fill=RED, outline=TEXT, width=2)
        note = "Path past Earth, to scale." + (" Circle: the Moon's distance." if MOON_KM * k <= box * 1.2 else "")
        for j, ln in enumerate(_wrap(d, note, _font(18), 2 * box)):
            d.text((cx - box, cy + box + 14 + 24 * j), ln, font=_font(18), fill=MUTED)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
