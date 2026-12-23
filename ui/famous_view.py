"""Famous flybys: a few well known flybys, one click each."""
import re

import streamlit as st

from ui.core import approx_dist, imperial, m_text, open_object

# Distances are JPL's, from the close approach database, rounded. Each was checked against
# JPL on 2026-12-19. The object page shows JPL's exact, current numbers.
FAMOUS = [
    dict(des="99942", name="Apophis", day="2029-04-13", km=38_000, frm="from Earth's center",
         story="The closest pass known in advance by an asteroid this big, about {340 m} wide. It will "
               "go by inside the ring of geostationary satellites, and should be visible to the "
               "naked eye from much of the Eastern Hemisphere."),
    dict(des="2024 YR4", name="2024 YR4", day="2032-12-22", km=278_000, frm="from Earth's center",
         story="In early 2025 it briefly had about a 3% chance of hitting Earth on this date, the "
               "highest ever recorded for an asteroid of its size. New observations ruled that out "
               "within weeks. Its path still passes close to the Moon."),
    dict(des="2020 VT4", name="2020 VT4", day="2020-11-13", km=380, frm="above the surface",
         story="The closest known pass by an asteroid that didn't hit, about the height of the "
               "International Space Station. It was small, a few meters across, and nobody saw it "
               "until about 15 hours after it went by."),
    dict(des="367943", name="Duende (2012 DA14)", day="2013-02-15", km=27_700, frm="above the surface",
         story="Passed inside the geostationary satellite ring on the same day a separate, unrelated "
               "asteroid exploded over Chelyabinsk, Russia. Duende was about {40 m} across."),
    dict(des="2019 OK", name="2019 OK", day="2019-07-25", km=71_000, frm="from Earth's center",
         story="Roughly {100 m} wide, it passed at about a fifth of the Moon's distance and was "
               "spotted only about a day before."),
    dict(des="2020 QG", name="2020 QG", day="2020-08-16", km=2_950, frm="above the surface",
         story="A car-sized asteroid that passed over the Indian Ocean and wasn't found until about "
               "six hours afterward."),
    dict(des="4179", name="Toutatis", day="2004-09-29", km=1_500_000, frm="from Earth's center, four times the Moon's distance",
         story="A peanut-shaped asteroid about {4500 m} long, one of the largest to pass this close in "
               "recent decades."),
]


def _sizes(text):
    """'{340 m}' in a story becomes 340 m, or 1,115 ft for readers who picked miles."""
    return re.sub(r"\{(\d+) m\}", lambda m: _size(float(m.group(1))), text)


def _size(m):
    return f"{m / 1000:.1f} km" if m >= 1000 and not imperial() else (
        f"{m / 1609.344:.1f} miles" if m >= 1000 else m_text(round(m, -1) if m > 100 else m))


def famous_view():
    st.subheader("Famous flybys")
    st.caption("Open one to see its path past Earth, its orbit and whether it could be seen.")
    for i, f in enumerate(FAMOUS):
        with st.container(border=True):
            a, b = st.columns([4, 1], vertical_alignment="center")
            a.markdown(f"**{f['name']}** · {f['day']} · about {approx_dist(f['km'])} {f['frm']}  \n"
                       f"{_sizes(f['story'])}")
            b.button("See this pass", key=f"famous_{i}", on_click=open_object,
                     args=(f["des"], f["day"]), width="stretch")
