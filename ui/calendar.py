"""Add one pass to the reader's calendar: a Google Calendar link, a .ics file that Apple
Calendar and Outlook open, and the subscription that adds close passes on its own."""
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import streamlit as st

from ui.core import APP_URL, km_text, moon_times, size_words

SITE = "robg587.github.io/neo-flyby-tracker"
FEED = f"webcal://{SITE}/passes.ics"
RSS = f"https://{SITE}/passes.xml"
GOOGLE_SUBSCRIBE = "https://calendar.google.com/calendar/r?" + urlencode({"cid": f"webcal://{SITE}/passes.ics"})


def _esc(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line):
    """RFC 5545: lines over 75 octets continue on the next line after a space."""
    out, raw = [], line.encode()
    while len(raw) > 75:
        cut = 75
        while (raw[cut] & 0xC0) == 0x80:      # don't split a UTF-8 character
            cut -= 1
        out.append(raw[:cut].decode())
        raw = b" " + raw[cut:]
    out.append(raw.decode())
    return "\r\n".join(out)


def event_text(row):
    """Title, description and page link for one pass."""
    name = row.get("name", row["des"])
    dist = moon_times(row["miss_ld"])
    url = f"{APP_URL}/?v=object&obj={quote(str(row['des']))}&pass={row['approach_time']:%Y-%m-%d}"
    size = size_words(row)
    desc = (f"Closest approach {km_text(row['miss_km'])} from Earth's center, {dist}. "
            + (f"{size[0].upper() + size[1:]}. " if size else "")
            + "Time and distance are NASA JPL's prediction, which can shift a little as new "
            f"observations come in. Path and details: {url}")
    return f"{name} passes Earth, {dist}", desc, url


def ics(row):
    title, desc, url = event_text(row)
    start = row["approach_utc"].to_pydatetime()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NEO Flyby Tracker//one pass//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "BEGIN:VEVENT",
             f"UID:{str(row['des']).replace(' ', '')}-{row['approach_time']:%Y%m%d}@neo-flyby-tracker",
             f"DTSTAMP:{stamp}", f"DTSTART:{start:%Y%m%dT%H%M00Z}",
             f"DTEND:{start + timedelta(minutes=15):%Y%m%dT%H%M00Z}",
             f"SUMMARY:{_esc(title)}", f"DESCRIPTION:{_esc(desc)}", f"URL:{url}",
             "TRANSP:TRANSPARENT", "END:VEVENT", "END:VCALENDAR"]
    return ("\r\n".join(_fold(ln) for ln in lines) + "\r\n").encode()


def google_link(row):
    title, desc, _ = event_text(row)
    start = row["approach_utc"].to_pydatetime()
    when = f"{start:%Y%m%dT%H%M00Z}/{start + timedelta(minutes=15):%Y%m%dT%H%M00Z}"
    return "https://calendar.google.com/calendar/render?" + urlencode(
        {"action": "TEMPLATE", "text": title, "dates": when, "details": desc})


def calendar_buttons(row, key):
    """One "Add to calendar" button. Past passes get none."""
    if row["approach_utc"].to_pydatetime() < datetime.now(timezone.utc):
        return
    with st.popover("Add to calendar", icon=":material/calendar_add_on:", width="stretch"):
        st.caption("Puts this flyby in your calendar at the time of closest approach, with the "
                   "distance and a link back here.")
        st.link_button("Google Calendar", google_link(row), width="stretch")
        st.download_button("Apple Calendar or Outlook (.ics file)", ics(row), width="stretch",
                           file_name=f"{str(row['des']).replace(' ', '_')}_{row['approach_time']:%Y-%m-%d}.ics",
                           mime="text/calendar", key=f"{key}_ics")
        st.caption(f"Want every close pass added for you? [Subscribe to the calendar]({FEED}). It "
                   "adds passes closer than the Moon, and big ones within 10 times its distance, "
                   "and updates once a day.")


def alerts_button(key):
    """Ways to hear about close passes without coming back to check."""
    with st.popover("Get alerts", icon=":material/notifications:", width="stretch"):
        st.markdown("**Hear about close passes without checking back.**")
        st.caption("You get each pass closer than the Moon, and each asteroid 100 m or wider passing "
                   "within 10 times the Moon's distance, over the next 60 days. When one gets bright "
                   "enough to see with a backyard telescope or better, you get the days to look. Passes "
                   "found late are added the day JPL lists them. Updated once a day. Nothing in it is a threat.")
        st.link_button("Apple Calendar or Outlook", FEED, icon=":material/calendar_month:", width="stretch")
        st.link_button("Google Calendar", GOOGLE_SUBSCRIBE, icon=":material/event:", width="stretch")
        st.link_button("RSS feed reader", RSS, icon=":material/rss_feed:", width="stretch")
        st.caption("Calendars add each pass as an event. To get a reminder, turn on alerts for this "
                   "calendar in your calendar app's settings. Feed readers show each new pass as a new item.")
