```python
"""Pytest fixtures for Tour Radar UI tests."""

from __future__ import annotations

import base64
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import threading
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURE_EVENTS = Path(__file__).resolve().parent / "fixtures" / "events.json"
# "Today" as seen by the page, so past/upcoming styling never depends on the real date.
FROZEN_NOW = "2027-03-01T12:00:00Z"

# 1x1 transparent PNG to avoid external tile rate-limits / network flake in CI
_EMPTY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

# Shifts Date to FROZEN_NOW but lets it keep ticking, so Leaflet animations still finish.
_SHIFT_CLOCK_JS = """
(() => {
  const RealDate = Date;
  const offset = RealDate.parse("%s") - RealDate.now();
  class ShiftedDate extends RealDate {
    constructor(...args) { super(...(args.length ? args : [RealDate.now() + offset])); }
    static now() { return RealDate.now() + offset; }
  }
  window.Date = ShiftedDate;
})();
""" % FROZEN_NOW


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass


@pytest.fixture(scope="session")
def live_server_url():
    """Serve the repository root over localhost so fetch('./events.json') works."""
    handler = partial(_QuietHandler, directory=str(ROOT_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def open_app(live_server_url):
    """Return open(width, height, events_status) -> (page, errors) using fixture data and blank tiles."""
    from playwright.sync_api import sync_playwright  # Only the UI test job installs Playwright.

    pw = sync_playwright().start()
    browser = pw.chromium.launch()

    def _open(width: int = 1440, height: int = 900, events_status: int = 200):
        page = browser.new_page(
            viewport={"width": width, "height": height}, locale="en-US", timezone_id="UTC"
        )
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
        page.on(
            "console",
            lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None,
        )
        page.add_init_script(_SHIFT_CLOCK_JS)
        body = FIXTURE_EVENTS.read_text(encoding="utf-8") if events_status == 200 else ""
        page.route(
            re.compile(r".*/events\.json(\?.*)?$"),
            lambda route: route.fulfill(status=events_status, content_type="application/json", body=body),
        )
        for host in ("arcgisonline.com", "basemaps.cartocdn.com", "tile.openstreetmap.org"):
            page.route(
                f"**/*{host}/**",
                lambda route: route.fulfill(status=200, content_type="image/png", body=_EMPTY_PNG),
            )

        page.goto(f"{live_server_url}/index.html", wait_until="domcontentloaded")
        page.wait_for_function("typeof map !== 'undefined' && typeof getCoverMinZoom === 'function'")
        if events_status == 200:
            page.wait_for_function("document.querySelectorAll('#artistGrid .artist-pill').length > 1")
        return page, errors

    try:
        yield _open
    finally:
        browser.close()
        pw.stop()
