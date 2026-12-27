"""Open built pages in a headless browser and report what is broken.

    python .claude/skills/verify-site/check_pages.py site / /teams/ --shots shots

Serves the folder, opens each address at desktop and phone width, and says
which pages scroll sideways, log an error, or lose their written section.
Exits 1 if any do. Needs `pip install playwright`, and a browser: its own
(`playwright install chromium`) or an installed one (`--channel msedge`).
"""

import argparse
import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTHS = {"desktop": (1280, 900), "phone": (390, 844)}
# The widest things that stick out past the page, for the report.
WIDE = """() => {
  const w = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth <= w) return [];
  return [...document.querySelectorAll('body *')]
    .filter(e => e.getBoundingClientRect().right > w + 1)
    .slice(0, 5).map(e => e.tagName.toLowerCase() + '.' + (e.getAttribute('class') || ''));
}"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("site", type=Path)
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--shots", type=Path, help="a folder for screenshots")
    ap.add_argument("--channel", help="an installed browser: chrome or msedge")
    ap.add_argument("--dark", action="store_true")
    a = ap.parse_args()
    if not (a.site / "index.html").exists():
        ap.error(f"{a.site} holds no index.html; build it first")
    if a.shots:
        a.shots.mkdir(parents=True, exist_ok=True)

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(a.site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    bad = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel)
        for name, (w, h) in WIDTHS.items():
            for path in a.pages:
                # A fresh context each time, or the front page brings back the
                # last team opened.
                ctx = browser.new_context(
                    viewport={"width": w, "height": h}, is_mobile=name == "phone",
                    color_scheme="dark" if a.dark else "light")
                page = ctx.new_page()
                found = []
                page.on("pageerror", lambda e, f=found: f.append(f"error: {e}"))
                page.on("response", lambda r, f=found: f.append(f"{r.status} {r.url}")
                        if r.status >= 400 and r.url.startswith(base) else None)
                answer = page.goto(base + path, wait_until="load")
                page.wait_for_timeout(1500)      # the script draws after the load
                if answer is None or answer.status >= 400:
                    found.append("the page did not open")
                wide = page.evaluate(WIDE)
                if wide:
                    found.append("scrolls sideways: " + ", ".join(wide))
                if "/team/" in path and not page.locator("#writeup:visible, .writeup:visible").count():
                    found.append("the written section is gone")
                if a.shots:
                    slug = path.strip("/").replace("/", "-") or "home"
                    page.screenshot(path=str(a.shots / f"{slug}-{name}.png"))
                print(f"{'BAD' if found else 'ok ':3} {name:7} {path}")
                for f in found:
                    print(f"      {f}")
                bad += bool(found)
                ctx.close()
        browser.close()
    server.shutdown()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
