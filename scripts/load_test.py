"""Rough load test: open N browser tabs on the app at once and time how long each takes to
show the home page. Run it against a local copy, not the live app.

    streamlit run app.py --server.headless true --server.port 8599 &
    python scripts/load_test.py http://localhost:8599 10 25 50

Each tab is a real Streamlit session, so this measures what the server does per visitor:
running the script, reading the shared caches and sending the page. It doesn't measure
JPL's speed, because the first warm-up visit fills the caches.
"""
import asyncio
import os
import statistics
import sys
import time

from playwright.async_api import async_playwright

READY = "Next up"


async def visit(browser, url, out):
    ctx = await browser.new_context(viewport={"width": 1280, "height": 900})
    page = await ctx.new_page()
    t0 = time.time()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=180_000)
        await page.get_by_text(READY).first.wait_for(timeout=180_000)
        out.append(time.time() - t0)
    except Exception:
        out.append(None)
    finally:
        await ctx.close()


async def wave(browser, url, n):
    times = []
    t0 = time.time()
    await asyncio.gather(*(visit(browser, url, times) for _ in range(n)))
    ok = sorted(t for t in times if t is not None)
    failed = len(times) - len(ok)
    if ok:
        p95 = ok[min(len(ok) - 1, int(0.95 * len(ok)))]
        print(f"{n:>4} at once: median {statistics.median(ok):5.1f} s, 95% within {p95:5.1f} s, "
              f"slowest {ok[-1]:5.1f} s, failed {failed}, wave took {time.time() - t0:5.1f} s")
    else:
        print(f"{n:>4} at once: all {failed} failed")


async def main(url, sizes):
    async with async_playwright() as p:
        path = os.environ.get("CHROMIUM_PATH")
        browser = await (p.chromium.launch(executable_path=path) if path else p.chromium.launch())
        await wave(browser, url, 1)          # warm-up: fills the shared data caches
        for n in sizes:
            await wave(browser, url, n)
        await browser.close()


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8599"
    sizes = [int(x) for x in sys.argv[2:]] or [10, 25, 50]
    asyncio.run(main(url, sizes))
