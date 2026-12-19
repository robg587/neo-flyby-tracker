import io

import numpy as np
from PIL import Image

import share_card


def test_card_is_a_1200_by_630_png():
    t = np.linspace(-1, 1, 50)
    png = share_card.make_card("2026 YV passes Earth", ["Dec 21, 2026.", "2.7 times the Moon's distance."],
                               "neo-flyby-tracker.streamlit.app · Data: NASA/JPL",
                               path_u=1e6 + 0 * t, path_v=4e6 * t, miss_km=1e6)
    img = Image.open(io.BytesIO(png))
    assert img.size == (1200, 630) and img.format == "PNG"


def test_card_without_a_path():
    png = share_card.make_card("A title", ["One line."], "footer")
    assert Image.open(io.BytesIO(png)).size == (1200, 630)
