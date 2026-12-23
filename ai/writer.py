"""Short texts the app writes on its own from JPL facts: the daily summary, an asteroid page at
three reading levels, and chart descriptions for screen readers.

Each returns the text, or None when the AI is off, fails, or writes a number that isn't in the
facts. The page then shows its plain, code-written version instead, so nothing breaks without AI.
"""
import json

from ai import client as ai
from ai.grounding import unsupported

RULES = """Rules for every text
- Use only the FACTS. Every number you write must come from them, rounded sensibly, with units. \
Don't do arithmetic that makes new numbers. If a fact is missing, leave it out.
- Say "times the Moon's distance", not "LD". Dates are UTC.
- Sizes estimated from brightness are a range. Say so.
- On impact risk, say only what the facts say. Never add odds or scenarios of your own.
- No headings, lists or markdown. No greetings. No hype words like "incredible" or "terrifying". \
No exclamation marks."""

SUMMARY_SYSTEM = f"""You write the short daily note at the top of a website that tracks asteroids \
passing Earth, from NASA JPL's data. Two or three plain sentences, under 70 words, for a general \
reader. Say how many objects pass in the next seven days, name the next one and the closest one with \
their distances, and say whether any comes closer than the Moon. End with one calm line on risk from \
the impact risk facts, if they're given.

{RULES}"""

LEVELS = {
    "kids": "a curious 10-year-old. Short sentences and everyday words. Compare sizes and distances "
            "to things a child knows, like a school bus or a trip around the world, but only when the "
            "facts' own comparison supports it. Four to six sentences, under 110 words.",
    "expert": "an amateur astronomer or scientist. Use the proper terms: orbit class, semi-major axis, "
              "eccentricity, inclination, MOID (the facts call it closest_orbit_gap_to_earth_km), "
              "condition code, Palermo and Torino scales, 3-sigma ranges. Dense and exact. Four to six "
              "sentences, under 130 words.",
}

LEVEL_SYSTEM = """You explain one asteroid or comet from NASA JPL's data for {reader} Cover what it \
is, how big it is, its closest passes (the closest ever and the next one), and its impact risk.

""" + RULES

CHART_SYSTEM = f"""You write the text description of a flyby chart for people using screen readers. \
The chart shows one object's path past Earth, seen from above the plane it moved in, with Earth at \
the center. The FACTS give points along the path in chart coordinates (+x right, +y up, in km) and \
hours from closest approach.

In three to five plain sentences, under 110 words, describe what a sighted person sees: where the \
path comes in from and leaves toward (left, right, top, bottom, using the coordinates), which side \
of Earth it passes, how the path bends, and the closest distance compared with the Moon's distance \
and the geostationary satellite ring. Then say the time and distance at closest approach.

{RULES}"""


def _facts_message(facts):
    return [{"role": "user", "content": "FACTS (JSON from NASA/JPL):\n"
             + json.dumps(facts, sort_keys=True, default=str, ensure_ascii=False)}]


def _write(feature, system, facts, api=None):
    """One grounded text, or None. Uses the 'writer' daily limit."""
    if not ai.available() and api is None:
        return None
    try:
        r = ai.metered("writer", lambda: ai.create(
            feature, api=api, max_tokens=4000, system=system,
            output_config={"effort": "low"}, messages=_facts_message(facts)))
    except ai.AIError as e:
        ai.log.warning("ai %s: %s", feature, e)
        return None
    text = ai.text_of(r)
    bad = unsupported(text, facts)
    if not text or bad:
        ai.log.warning("ai %s: numbers not in the facts: %s", feature, bad)
        return None
    return text


def daily_summary(facts, api=None):
    return _write("summary", SUMMARY_SYSTEM, facts, api)


def explain(facts, level, api=None):
    return _write("level_" + level, LEVEL_SYSTEM.format(reader=LEVELS[level]), facts, api)


def describe_chart(facts, api=None):
    return _write("chart", CHART_SYSTEM, facts, api)
