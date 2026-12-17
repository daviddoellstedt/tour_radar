"""Playwright smoke tests protecting Global Tour Radar 2027 UI contracts."""

from __future__ import annotations

import json
import base64
from pathlib import Path
import sys
import pytest
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import update_tours  # noqa: E402

# 1x1 transparent PNG to avoid external tile rate-limits / network flake in CI
_EMPTY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _open_app(live_server_url: str, width: int = 1440, height: int = 900):
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": width, "height": height})

    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
    page.on(
        "console",
        lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
        if msg.type == "error"
        else None,
    )

    def _mock_tiles(route):
        route.fulfill(status=200, content_type="image/png", body=_EMPTY_PNG)

    page.route("**/*arcgisonline.com/**", _mock_tiles)
    page.route("**/*basemaps.cartocdn.com/**", _mock_tiles)
    page.route("**/*tile.openstreetmap.org/**", _mock_tiles)

    page.goto(f"{live_server_url}/index.html", wait_until="domcontentloaded")
    page.wait_for_function("document.querySelectorAll('#artistGrid .artist-pill').length > 1")
    page.wait_for_function("typeof map !== 'undefined' && typeof getCoverMinZoom === 'function'")
    return pw, browser, page, errors


def test_initial_load_no_errors_and_artists_fit_without_scrollbar(live_server_url):
    tracked_artists = update_tours.load_artists(str(ROOT_DIR / "artists.yml"))
    pw, browser, page, errors = _open_app(live_server_url)
    try:
        assert errors == [], f"Unexpected browser errors: {errors}"

        # All artists + 'All' pill rendered inside #artistGrid
        pill_count = page.locator("#artistGrid .artist-pill").count()
        assert pill_count == len(tracked_artists) + 1

        # Artist grid must not scroll vertically on desktop
        grid_overflow = page.evaluate(
            """() => {
                const el = document.getElementById('artistGrid');
                return { scrollHeight: el.scrollHeight, clientHeight: el.clientHeight };
            }"""
        )
        assert grid_overflow["scrollHeight"] <= grid_overflow["clientHeight"] + 1

        # Pinned SHOWS header exists immediately above #eventFeed
        header_info = page.evaluate(
            """() => {
                const header = document.querySelector('.shows-header');
                const feed = document.getElementById('eventFeed');
                if (!header || !feed) return null;
                const hRect = header.getBoundingClientRect();
                const fRect = feed.getBoundingClientRect();
                return {
                    text: header.innerText.toUpperCase(),
                    aboveFeed: hRect.bottom <= fRect.top + 1,
                    outsideFeed: !feed.contains(header),
                };
            }"""
        )
        assert header_info is not None
        assert "SHOWS" in header_info["text"]
        assert header_info["aboveFeed"] and header_info["outsideFeed"]

        # No TBA placeholder cards or TBA-status artists leak into #eventFeed
        assert page.locator("#eventFeed .tba-card, #eventFeed .event-card.tba").count() == 0

        events_data = json.loads((ROOT_DIR / "events.json").read_text(encoding="utf-8"))
        tba_artists = {
            name
            for name, meta in events_data.get("artists", {}).items()
            if meta.get("status") == "tba"
        }
        rendered_artists = {
            el.strip()
            for el in page.locator("#eventFeed .event-artist").all_inner_texts()
        }
        assert rendered_artists.isdisjoint(tba_artists), (
            f"TBA artists rendered in feed: {rendered_artists & tba_artists}"
        )
    finally:
        browser.close()
        pw.stop()


def test_toggles_disabled_on_all_and_crossover_enabled_on_artist(live_server_url):
    pw, browser, page, errors = _open_app(live_server_url)
    try:
        toggle_route = page.locator("#toggleRoute")
        toggle_dates = page.locator("#toggleDates")

        # Initial load (All): both disabled and off
        assert toggle_route.is_disabled()
        assert toggle_dates.is_disabled()
        assert toggle_route.get_attribute("aria-pressed") == "false"
        assert toggle_dates.get_attribute("aria-pressed") == "false"

        # Crossover active: both remain disabled
        crossover_chips = page.locator("#crossoverBar .chip")
        if crossover_chips.count() > 0:
            crossover_chips.first.click()
            assert toggle_route.is_disabled()
            assert toggle_dates.is_disabled()

        # Selecting an artist enables both; Show Lines auto-enables
        page.locator(".artist-pill[data-artist='RÜFÜS DU SOL']").click()
        assert toggle_route.is_enabled()
        assert toggle_dates.is_enabled()
        assert toggle_route.get_attribute("aria-pressed") == "true"

        # Returning to All locks and turns both off
        page.locator(".artist-pill[data-artist='ALL']").click()
        assert toggle_route.is_disabled()
        assert toggle_dates.is_disabled()
        assert toggle_route.get_attribute("aria-pressed") == "false"
        assert toggle_dates.get_attribute("aria-pressed") == "false"
        assert page.locator(".map-date-wrap").count() == 0
        assert errors == [], f"Unexpected browser errors: {errors}"
    finally:
        browser.close()
        pw.stop()


def test_date_label_boxes_are_not_clipped_when_show_dates_enabled(live_server_url):
    pw, browser, page, errors = _open_app(live_server_url)
    try:
        page.locator(".artist-pill[data-artist='RÜFÜS DU SOL']").click()
        page.locator("#toggleDates").click()
        page.wait_for_function("document.querySelectorAll('.map-date-wrap').length >= 1")

        metrics = page.evaluate(
            """() => {
                const wraps = [...document.querySelectorAll('.map-date-wrap')];
                return wraps.map(wrap => {
                    const box = wrap.querySelector('.map-date-pill, div');
                    if (!box) return { missing: true };
                    const boxRect = box.getBoundingClientRect();
                    const range = document.createRange();
                    range.selectNodeContents(box);
                    const textRect = range.getBoundingClientRect();
                    return {
                        missing: false,
                        text: box.textContent.trim(),
                        boxWidth: boxRect.width,
                        boxHeight: boxRect.height,
                        scrollWidth: box.scrollWidth,
                        clientWidth: box.clientWidth,
                        textFitsHorizontally: textRect.right <= boxRect.right + 1.5 && textRect.left >= boxRect.left - 1.5,
                    };
                });
            }"""
        )
        assert len(metrics) >= 1
        for m in metrics:
            assert not m["missing"]
            assert m["boxWidth"] >= 30, f"Date box too narrow / collapsed: {m}"
            assert m["boxHeight"] >= 12, f"Date box too short: {m}"
            assert m["scrollWidth"] <= m["clientWidth"] + 1, f"Date text overflows box: {m}"
            assert m["textFitsHorizontally"], f"Date text clipped horizontally: {m}"
        assert errors == [], f"Unexpected browser errors: {errors}"
    finally:
        browser.close()
        pw.stop()


def test_custom_date_range_filtering_clamping_and_reset(live_server_url):
    pw, browser, page, errors = _open_app(live_server_url)
    try:
        initial_count = page.locator("#eventFeed .event-card").count()
        assert initial_count > 0
        reset_btn = page.locator("#resetDatesBtn")
        assert "hidden" in (reset_btn.get_attribute("class") or "")

        # Narrow range reveals Reset and shrinks visible show count
        page.fill("#dateFrom", "2027-06-01")
        page.locator("#dateFrom").dispatch_event("change")
        filtered_count = page.locator("#eventFeed .event-card").count()
        assert 0 < filtered_count < initial_count
        assert "hidden" not in (reset_btn.get_attribute("class") or "")

        # Inverted range: setting From > To clamps To up to match From
        page.fill("#dateTo", "2027-06-15")
        page.locator("#dateTo").dispatch_event("change")
        page.fill("#dateFrom", "2027-09-01")
        page.locator("#dateFrom").dispatch_event("change")
        assert page.input_value("#dateTo") == "2027-09-01"

        # Reset restores defaults and full count
        reset_btn.click()
        assert page.input_value("#dateFrom") == "2027-01-01"
        assert page.input_value("#dateTo") == "2027-12-31"
        assert "hidden" in (reset_btn.get_attribute("class") or "")
        assert page.locator("#eventFeed .event-card").count() == initial_count
        assert errors == [], f"Unexpected browser errors: {errors}"
    finally:
        browser.close()
        pw.stop()


def test_map_zoom_clamps_to_cover_viewport(live_server_url):
    pw, browser, page, errors = _open_app(live_server_url, width=1440, height=900)
    try:
        info = page.evaluate(
            """() => {
                const minZ = getCoverMinZoom();
                map.setZoom(0, { animate: false });
                return {
                    minZoom: minZ,
                    actualZoom: map.getZoom(),
                    configuredMinZoom: map.getMinZoom(),
                };
            }"""
        )
        assert info["configuredMinZoom"] >= info["minZoom"] - 0.01
        assert info["actualZoom"] >= info["minZoom"] - 0.01
        assert errors == [], f"Unexpected browser errors: {errors}"
    finally:
        browser.close()
        pw.stop()
