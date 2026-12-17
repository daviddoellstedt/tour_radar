"""Playwright smoke tests protecting Global Tour Radar UI contracts (run against tests/fixtures/events.json)."""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "events.json").read_text(encoding="utf-8"))


def test_initial_load_no_errors_and_artists_fit_without_scrollbar(open_app):
    page, errors = open_app()
    assert errors == [], f"Unexpected browser errors: {errors}"

    # All artists + 'All' pill rendered inside #artistGrid
    pill_count = page.locator("#artistGrid .artist-pill").count()
    assert pill_count == len(FIXTURE["artists"]) + 1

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
    tba_artists = {name for name, meta in FIXTURE["artists"].items() if meta["status"] == "tba"}
    rendered_artists = {el.strip() for el in page.locator("#eventFeed .event-artist").all_inner_texts()}
    assert rendered_artists.isdisjoint(tba_artists), f"TBA artists rendered in feed: {rendered_artists & tba_artists}"


def test_toggles_disabled_on_all_and_crossover_enabled_on_artist(open_app):
    page, errors = open_app()
    toggle_route = page.locator("#toggleRoute")
    toggle_dates = page.locator("#toggleDates")

    # Initial load (All): both disabled and off
    assert toggle_route.is_disabled()
    assert toggle_dates.is_disabled()
    assert toggle_route.get_attribute("aria-pressed") == "false"
    assert toggle_dates.get_attribute("aria-pressed") == "false"

    # Crossover active: both remain disabled
    page.locator("#crossoverBar .chip").first.click()
    assert toggle_route.is_disabled()
    assert toggle_dates.is_disabled()

    # Selecting an artist enables both; Show Lines auto-enables
    page.locator(".artist-pill[data-artist='Alpha Artist']").click()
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


def test_date_label_boxes_are_not_clipped_when_show_dates_enabled(open_app):
    page, errors = open_app()
    page.locator(".artist-pill[data-artist='Alpha Artist']").click()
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


def test_custom_date_range_filtering_clamping_and_reset(open_app):
    page, errors = open_app()
    initial_count = page.locator("#eventFeed .event-card").count()
    assert initial_count == len(FIXTURE["events"])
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


def test_map_zoom_clamps_to_cover_viewport(open_app):
    page, errors = open_app(width=1440, height=900)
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
