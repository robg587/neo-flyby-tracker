"""The number check. Every number in text the model writes must match a number in the data it
was given, allowing for rounding and for km or miles. Anything else is treated as made up, and
the text isn't shown.

This is what lets the app put AI text next to NASA data: the model can choose words, never figures.
"""
import math
import re

KM_PER_MILE = 1.609344
FT_PER_M = 3.280839895
SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s*(thousand|million|billion))?", re.I)
# small whole numbers are words more than data ("two passes", "1 in", "3-sigma")
FREE = set(range(0, 13)) | {100}


def _read(whole, frac, scale):
    """A written number and how precisely it was written: '38,000' means to the nearest 1,000,
    '0.55' to the nearest 0.01, '4.5 million' to the nearest 100,000."""
    digits = whole.replace(",", "")
    x = float(digits + (frac or ""))
    if frac:
        unit = 10.0 ** -(len(frac) - 1)
    else:
        unit = 10.0 ** (len(digits) - len(digits.rstrip("0"))) if x else 1.0
    k = SCALE[scale.lower()] if scale else 1.0
    return x * k, unit * k


def numbers_in(text):
    """Every number written in text, as floats, with 'million' and friends applied."""
    return [_read(*m)[0] for m in _NUM.findall(text or "")]


def _walk(value, out):
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if math.isfinite(value):
            out.append(float(value))
    elif isinstance(value, str):
        out.extend(numbers_in(value))
    elif isinstance(value, dict):
        for v in value.values():
            _walk(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _walk(v, out)


def allowed_numbers(*facts):
    """The numbers in the data, plus each one in miles, feet and as a percent, since the reader may want those.
    Every number gets the conversions; a few extra allowed values cost far less than refusing a
    correct answer."""
    base = []
    for f in facts:
        _walk(f, base)
    out = set(base)
    for x in base:
        out.update((x / KM_PER_MILE, x * FT_PER_M, x * 1000 / KM_PER_MILE, x / 1000, x * 100))
    return out


def supported(x, unit, allowed):
    """A written number matches the data when it's the data rounded to the precision it was
    written with: 38,000 matches 38,012, but 1,234,567 must match to the unit. A little slack
    on top covers unit conversions done with slightly different constants."""
    if x in FREE and float(x).is_integer():
        return True
    tol = unit + 0.003 * abs(x)
    return any(abs(x - f) <= tol for f in allowed)


def unsupported(text, *facts):
    """Numbers in text that appear nowhere in facts. Empty means the text passes."""
    allowed = allowed_numbers(*facts)
    found = [_read(*m) for m in _NUM.findall(text or "")]
    return [x for x, unit in found if not supported(x, unit, allowed)]
