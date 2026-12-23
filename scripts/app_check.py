"""Open the live app in a real browser and check that it loads. If Streamlit Cloud has put
the app to sleep, press its wake-up button first, so a visit also keeps the app awake.

    python scripts/app_check.py [url]

Needs: pip install playwright && playwright install chromium. Exits 1 if the app fails.
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://neo-flyby-tracker.streamlit.app"
READY = "Next up"           # the home page's first line once data has loaded
# more pages, each with text that only shows once it has drawn without an error
PAGES = [("?v=safe", "How the risk is checked"), ("?v=object&obj=99942", "One pass up close")]


def _app(page):
    """On Streamlit Cloud the app runs inside an iframe; locally it is the page itself."""
    return ([f for f in page.frames if "/~/+/" in f.url] or [page.main_frame])[0]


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
