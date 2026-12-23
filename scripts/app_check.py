"""Open the live app in a real browser and check that it loads. If Streamlit Cloud has put
the app to sleep, press its wake-up button first, so a visit also keeps the app awake.

    python scripts/app_check.py [url] [--expect COMMIT]

With --expect, it first waits up to 10 minutes for the footer to show that commit, so a check
after a push tests the new code, not the old copy still running.

Needs: pip install playwright && playwright install chromium. Exits 1 if the app fails.
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
URL = ARGS[0] if ARGS and "://" in ARGS[0] else "https://neo-flyby-tracker.streamlit.app"
EXPECT = sys.argv[sys.argv.index("--expect") + 1][:7] if "--expect" in sys.argv else None
READY = "Next up"           # the home page's first line once data has loaded
# more pages, each with text that only shows once it has drawn without an error
PAGES = [("?v=safe", "How the risk is checked"), ("?v=object&obj=99942", "One pass up close")]


def _app(page):
    """On Streamlit Cloud the app runs inside an iframe; locally it is the page itself."""
    return ([f for f in page.frames if "/~/+/" in f.url] or [page.main_frame])[0]


def wait_for_version(page, want, minutes=10):
    """Reload until the footer shows the expected commit. True when it does, or when the app
    shows no version at all (then there's nothing to wait for)."""
    deadline = time.time() + minutes * 60
    seen = ""
    while time.time() < deadline:
        page.goto(URL, wait_until="domcontentloaded", timeout=120_000)
        for _ in range(30):
            page.wait_for_timeout(2000)
            text = _app(page).locator("body").inner_text()
            if "Version " in text:
                seen = text.split("Version ", 1)[1][:7]
                break
            if "Sources are JPL" in text:       # the footer is up but has no version
                print("note: the app shows no version, so this checks whatever is running.")
                return True
        if seen == want:
            print(f"ok: the live app runs {want}.")
            return True
        page.wait_for_timeout(20_000)
    print(f"FAIL: after {minutes} minutes the app still runs {seen or 'an unknown version'}, not {want}.")
    return False


def check_page(page, query, ready):
    page.goto(URL.rstrip("/") + "/" + query, wait_until="domcontentloaded", timeout=120_000)
    deadline = time.time() + 120
    while time.time() < deadline:
        app = _app(page)
        if app.locator('[data-testid="stException"]').count():
            print(f"FAIL: {query} shows an error:", app.locator('[data-testid="stException"]').first.inner_text()[:500])
            return False
        if app.get_by_text(ready).count():
            print(f"ok: {query} loaded.")
            return True
        page.wait_for_timeout(2000)
    print(f"FAIL: '{ready}' did not appear on {query} within 2 minutes.")
    return False


def main():
    t0 = time.time()
    with sync_playwright() as p:
        path = os.environ.get("CHROMIUM_PATH")     # optional, to use a browser already installed
        browser = p.chromium.launch(executable_path=path) if path else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        if EXPECT and not wait_for_version(page, EXPECT):
            page.screenshot(path="app_check_failure.png")
            browser.close()
            return 1
        page.goto(URL, wait_until="domcontentloaded", timeout=120_000)
        woke = False
        deadline = time.time() + 300
        while time.time() < deadline:
            wake = page.get_by_role("button", name="Yes, get this app back up!")
            if wake.count():
                wake.click()
                woke = True
                print("The app was asleep. Pressed the wake-up button.")
            app = _app(page)
            if app.locator('[data-testid="stException"]').count():
                print("FAIL: the app shows an error:", app.locator('[data-testid="stException"]').first.inner_text()[:500])
                return 1
            if app.get_by_text(READY).count():
                print(f"ok: the app loaded in {time.time() - t0:.0f} s" + (" after waking up." if woke else "."))
                good = all([check_page(page, q, r) for q, r in PAGES])
                if not good:
                    page.screenshot(path="app_check_failure.png")
                browser.close()
                return 0 if good else 1
            page.wait_for_timeout(2000)
        print(f"FAIL: '{READY}' did not appear within 5 minutes.")
        page.screenshot(path="app_check_failure.png")
        browser.close()
        return 1


if __name__ == "__main__":
    sys.exit(main())
