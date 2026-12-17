"""UI contract tests: lock text, styles, layout, and behavior (run against tests/fixtures/events.json).

A failure here means the UI changed. If the change is intended, update the expected values.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

MUTED = "rgb(148, 163, 184)"
TEXT = "rgb(241, 245, 249)"
ACCENT = "rgb(56, 189, 248)"
FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif'
ARTIST_RGB = {
    "Alpha Artist": "rgb(56, 189, 248)",
    "Beta Band": "rgb(168, 85, 247)",
    "Café Noir": "rgb(245, 158, 11)",
    "Delta Duo": "rgb(236, 72, 153)",
}

_STYLE_JS = """([el, props]) => {
    const s = getComputedStyle(el);
    return Object.fromEntries(props.map(p => [p, s.getPropertyValue(p)]));
}"""


def assert_css(page, selector, expected):
    el = page.locator(selector).first.element_handle()
    assert page.evaluate(_STYLE_JS, [el, list(expected)]) == expected, selector


def pin_css(page, event_id, props):
    el = page.evaluate_handle("id => markerIndex.get(id).getElement().firstElementChild", event_id)
    return page.evaluate(_STYLE_JS, [el, props])


def rect(page, selector):
    return page.locator(selector).first.evaluate(
        "el => { const r = el.getBoundingClientRect();"
        " return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width}; }"
    )


def card(page, artist, title):
    return page.locator(".event-card").filter(has_text=artist).filter(has_text=title)


def popup_lines(page, contains):
    page.wait_for_function(
        "text => document.querySelector('.leaflet-popup-content')?.innerText.includes(text)", arg=contains
    )
    return [line.strip() for line in page.inner_text(".leaflet-popup-content").splitlines() if line.strip()]


def shown(page):
    return page.text_content("#visibleCount"), page.locator("#eventFeed .event-card").count()


def test_text_and_labels(open_app):
    page, errors = open_app()
    assert page.title() == "Global Tour Radar 2027"
    assert page.text_content("#appTitle") == "Global Tour Radar 2027"
    assert page.text_content("#statusBadge") == "Live events.json • Updated 2/15/2027"
    assert page.get_attribute("#searchInput", "placeholder") == "Search city, venue, artist…"
    assert page.text_content(".crossover-label") == "Crossovers:"
    assert page.locator("#crossoverBar .chip").all_text_contents() == ["Coachella"]
    assert page.locator(".sidebar .section-title > span:first-child").all_text_contents() == [
        "Artists (4)",
        "Date Range",
        "Shows",
    ]
    assert page.text_content("#visibleCount") == "8 shows"
    assert page.locator(".map-toggles .chip").all_text_contents() == ["Show Lines", "Show Dates"]
    assert page.get_attribute("#toggleRoute", "title") == "Select one or more artists to enable tour route lines"
    assert page.get_attribute("#toggleDates", "title") == "Select one or more artists to enable date labels"
    assert page.locator(".date-field label").all_text_contents() == ["From", "To"]
    assert (page.input_value("#dateFrom"), page.input_value("#dateTo")) == ("2027-01-01", "2027-12-31")
    assert page.text_content("#resetDatesBtn") == "Reset"
    assert page.get_attribute("#resetDatesBtn", "title") == "Reset to Jan 1, 2027 – Dec 31, 2027"
    assert page.text_content("#mobileToggle") == "Toggle Tour List"
    assert errors == [], f"Unexpected browser errors: {errors}"


def test_artist_pills(open_app):
    page, _ = open_app()
    pills = page.locator("#artistGrid .artist-pill").evaluate_all(
        """els => els.map(b => ({
            key: b.dataset.artist,
            label: b.children[1].textContent,
            tag: b.children[2].textContent,
            dot: getComputedStyle(b.children[0]).backgroundColor,
            active: b.classList.contains('active'),
        }))"""
    )
    assert pills == [
        {"key": "ALL", "label": "All", "tag": "8", "dot": ACCENT, "active": True},
        {"key": "Alpha Artist", "label": "Alpha Artist", "tag": "4", "dot": ARTIST_RGB["Alpha Artist"], "active": False},
        {"key": "Beta Band", "label": "Beta Band", "tag": "2", "dot": ARTIST_RGB["Beta Band"], "active": False},
        {"key": "Café Noir", "label": "Café Noir", "tag": "2", "dot": ARTIST_RGB["Café Noir"], "active": False},
        {"key": "Delta Duo", "label": "Delta Duo", "tag": "TBA", "dot": ARTIST_RGB["Delta Duo"], "active": False},
    ]
    assert_css(page, ".artist-pill.active", {
        "background-color": "rgba(255, 255, 255, 0.14)",
        "border-top-color": ACCENT,
        "border-top-left-radius": "8px",
        "font-size": "11.5px",
    })
    assert_css(page, ".artist-pill:not(.active)", {"background-color": "rgba(255, 255, 255, 0.04)", "color": TEXT})
    assert_css(page, ".artist-pill .dot", {"width": "8px", "height": "8px", "border-top-left-radius": "50%"})
    assert_css(page, ".count-tag", {"font-size": "10px", "color": MUTED, "background-color": "rgba(0, 0, 0, 0.35)"})


def test_feed_cards(open_app):
    page, _ = open_app()
    cards = page.locator("#eventFeed .event-card").evaluate_all(
        """els => els.map(c => [
            ...['.event-artist', '.event-date', '.event-title', '.event-loc', '.cal-btn']
                .map(s => c.querySelector(s).textContent.trim()),
            c.classList.contains('past-event'),
        ])"""
    )
    assert cards == [
        ["Alpha Artist", "Feb 10, 2027", "Alpha Club Night", "Berghain — Berlin, Germany", "+ Cal", True],
        ["Beta Band", "Apr 9–11, 2027", "Coachella 2027", "Empire Polo Club — Indio, CA, United States", "+ Cal", False],
        ["Alpha Artist", "Apr 9–11, 2027", "Coachella 2027", "Empire Polo Club — Indio, CA, United States", "+ Cal", False],
        ["Alpha Artist", "May 1, 2027", "Alpha All Day Long", "Fulham Palace — London, United Kingdom", "+ Cal", False],
        ["Café Noir", "Jun 12, 2027", "Café Noir Live", "Brooklyn Mirage — New York, United States", "+ Cal", False],
        ["Beta Band", "Aug 14, 2027", "Beta Residency", "Hï Ibiza — Ibiza, Spain", "+ Cal", False],
        ["Alpha Artist", "Sep 5, 2027", "Alpha in Tokyo", "Zepp Shinjuku — Tokyo, Japan", "+ Cal", False],
        ["Café Noir", "Nov 20, 2027", "Café Noir at Zamna", "Zamna — Tulum, Mexico", "+ Cal", False],
    ]
    beta = ".event-card:nth-child(2)"
    assert_css(page, beta, {
        "background-color": "rgba(15, 23, 42, 0.78)",
        "border-left-width": "3px",
        "border-left-color": ARTIST_RGB["Beta Band"],
        "border-top-left-radius": "9px",
        "padding-top": "10px",
        "padding-left": "12px",
        "opacity": "1",
    })
    assert_css(page, ".event-card.past-event", {"opacity": "0.52"})
    assert_css(page, f"{beta} .event-top", {"font-size": "11px"})
    assert_css(page, f"{beta} .event-artist", {"font-weight": "700", "color": ARTIST_RGB["Beta Band"]})
    assert_css(page, f"{beta} .event-date", {"color": MUTED})
    assert_css(page, f"{beta} .event-title", {"font-size": "13px", "font-weight": "600", "color": "rgb(248, 250, 252)"})
    assert_css(page, f"{beta} .event-loc", {"font-size": "12px", "color": MUTED})
    assert_css(page, f"{beta} .cal-btn", {
        "font-size": "10px",
        "font-weight": "600",
        "color": "rgb(186, 230, 253)",
        "background-color": "rgba(56, 189, 248, 0.12)",
        "border-top-left-radius": "5px",
    })


def test_global_styles(open_app):
    page, _ = open_app()
    assert_css(page, "body", {"background-color": "rgb(8, 12, 20)", "color": TEXT, "font-family": FONT})
    assert_css(page, "header", {
        "background-color": "rgba(13, 19, 32, 0.88)",
        "border-bottom-width": "1px",
        "border-bottom-color": "rgba(148, 163, 184, 0.16)",
        "padding-top": "10px",
        "padding-left": "16px",
    })
    assert_css(page, "h1", {"font-size": "16px", "font-weight": "700"})
    assert_css(page, ".pulse-dot", {"width": "10px", "background-color": ACCENT, "animation-name": "pulse"})
    assert_css(page, "#statusBadge", {"font-size": "11px", "color": MUTED, "border-top-left-radius": "999px"})
    assert_css(page, "#searchInput", {
        "width": "220px",
        "font-size": "13px",
        "background-color": "rgba(15, 23, 42, 0.9)",
        "border-top-left-radius": "8px",
    })
    assert_css(page, "#crossoverBar .chip", {
        "background-color": "rgba(56, 189, 248, 0.1)",
        "color": "rgb(186, 230, 253)",
        "font-size": "11px",
        "border-top-left-radius": "999px",
    })
    assert_css(page, "#toggleRoute", {"opacity": "0.38", "color": MUTED})
    assert_css(page, "#sidebar", {"width": "400px", "background-color": "rgba(13, 19, 32, 0.88)", "border-right-width": "1px"})
    assert_css(page, ".section-title", {
        "font-size": "11px",
        "text-transform": "uppercase",
        "letter-spacing": "0.7px",
        "color": MUTED,
    })
    assert_css(page, ".date-input", {
        "font-size": "12px",
        "background-color": "rgba(15, 23, 42, 0.92)",
        "border-top-left-radius": "7px",
    })
    assert_css(page, "#eventFeed", {"overflow-y": "auto"})
    assert_css(page, "#map", {"background-color": "rgb(8, 12, 20)"})


def test_desktop_layout(open_app):
    page, _ = open_app(width=1440, height=900)
    header, sidebar, map_ = rect(page, "header"), rect(page, "#sidebar"), rect(page, "#map")
    assert (header["left"], header["top"], header["width"]) == pytest.approx((0, 0, 1440), abs=1)
    assert (sidebar["left"], sidebar["width"], sidebar["bottom"]) == pytest.approx((0, 400, 900), abs=1)
    assert sidebar["top"] == pytest.approx(header["bottom"], abs=1)
    assert (map_["left"], map_["right"], map_["bottom"]) == pytest.approx((400, 1440, 900), abs=1)
    assert map_["top"] == pytest.approx(header["bottom"], abs=1)
    assert_css(page, "#mobileToggle", {"display": "none"})
    assert page.locator(".leaflet-top.leaflet-right .leaflet-control-zoom").count() == 1


def test_mobile_layout_and_sidebar_toggle(open_app):
    page, errors = open_app(width=390, height=844)
    assert_css(page, "#sidebar", {"position": "absolute"})
    assert rect(page, "#sidebar")["right"] <= 1, "Sidebar should start hidden off-screen"
    assert rect(page, "#map")["width"] == pytest.approx(390, abs=1)
    assert_css(page, "#mobileToggle", {"display": "block"})
    toggle = rect(page, "#mobileToggle")
    assert (toggle["left"] + toggle["right"]) / 2 == pytest.approx(195, abs=1)
    assert toggle["bottom"] == pytest.approx(844 - 18, abs=1)
    assert_css(page, "#searchInput", {"width": "160px"})

    page.click("#mobileToggle")
    page.wait_for_function("document.getElementById('sidebar').getBoundingClientRect().left > -1")
    assert rect(page, "#sidebar")["width"] == pytest.approx(390 * 0.92, abs=1)

    # Tapping a card closes the sidebar and opens the pin's popup.
    card(page, "Alpha Artist", "Alpha All Day Long").click()
    page.wait_for_function("document.getElementById('sidebar').getBoundingClientRect().right <= 1")
    assert popup_lines(page, "Alpha All Day Long")[1] == "Alpha All Day Long"
    assert errors == [], f"Unexpected browser errors: {errors}"


def test_map_pins(open_app):
    page, _ = open_app()
    assert page.locator(".custom-pin").count() == 8
    assert page.locator(".home-pin").count() == 1
    props = ["width", "height", "border-top-left-radius", "background-color", "opacity",
             "border-top-width", "border-top-color", "box-shadow"]
    assert pin_css(page, "a-london", props) == {
        "width": "14px",
        "height": "14px",
        "border-top-left-radius": "50%",
        "background-color": ARTIST_RGB["Alpha Artist"],
        "opacity": "1",
        "border-top-width": "2px",
        "border-top-color": "rgb(8, 12, 20)",
        "box-shadow": f"{ARTIST_RGB['Alpha Artist']} 0px 0px 12px 0px",
    }
    assert pin_css(page, "a-berlin", ["opacity"]) == {"opacity": "0.45"}

    # Two shows at the same venue get separate, nearby pins.
    spread = page.evaluate(
        "() => ['a-coachella', 'b-coachella'].map(id => { const ll = markerIndex.get(id).getLatLng(); return [ll.lat, ll.lng]; })"
    )
    assert spread[0] != spread[1]
    for lat, lng in spread:
        assert abs(lat - 33.676) <= 0.04 and abs(lng + 116.2372) <= 0.04


def test_popup_and_calendar_link(open_app):
    page, errors = open_app()
    beta = card(page, "Beta Band", "Coachella 2027")
    beta.click()
    assert popup_lines(page, "Beta Band") == [
        "Beta Band",
        "Coachella 2027",
        "Apr 9–11, 2027",
        "Empire Polo Club • Indio, CA, United States",
        "★ Coachella",
        "+ Google Calendar",
    ]
    page.wait_for_function("map.getZoom() === 7")
    assert_css(page, ".leaflet-popup-content-wrapper", {"background-color": "rgb(15, 23, 42)", "color": TEXT})
    assert_css(page, ".leaflet-popup-content", {"font-size": "12px"})

    link = beta.locator(".cal-btn").get_attribute("href")
    assert page.get_attribute(".leaflet-popup-content a", "href") == link
    assert page.get_attribute(".leaflet-popup-content a", "target") == "_blank"
    url = urlparse(link)
    assert (url.netloc, url.path) == ("calendar.google.com", "/calendar/render")
    assert {k: v[0] for k, v in parse_qs(url.query).items()} == {
        "action": "TEMPLATE",
        "text": "Beta Band — Coachella 2027",
        "dates": "20270409/20270412",
        "location": "Empire Polo Club, Indio, CA, United States",
        "details": "Global Tour Radar (Apr 9–11, 2027)",
    }

    card(page, "Alpha Artist", "Alpha Club Night").click()
    assert popup_lines(page, "Alpha Club Night")[2] == "Feb 10, 2027 (Past)"
    assert errors == [], f"Unexpected browser errors: {errors}"


def test_search_crossover_and_artist_filters(open_app):
    page, errors = open_app()
    for query, expected in [
        ("london", ("1 show", 1)),
        ("coachella", ("2 shows", 2)),
        ("united states", ("3 shows", 3)),
        ("zzz", ("0 shows", 0)),
    ]:
        page.fill("#searchInput", query)
        assert shown(page) == expected, query
    assert page.text_content(".empty-state") == "No tour dates match the selected artists or date range."
    assert_css(page, ".empty-state", {"font-size": "12px", "color": MUTED, "border-top-style": "dashed"})
    page.fill("#searchInput", "")
    assert shown(page) == ("8 shows", 8)

    chip = page.locator("#crossoverBar .chip")
    chip.click()
    assert shown(page) == ("2 shows", 2)
    assert "active" in chip.get_attribute("class")
    chip.click()
    assert shown(page) == ("8 shows", 8)

    def pill(name):
        return page.locator(f".artist-pill[data-artist='{name}']")

    pill("Alpha Artist").click()
    assert shown(page) == ("4 shows", 4)
    pill("Beta Band").click()
    assert shown(page) == ("6 shows", 6)
    active = page.locator(".artist-pill.active").evaluate_all("els => els.map(e => e.dataset.artist)")
    assert active == ["Alpha Artist", "Beta Band"]
    pill("Alpha Artist").click()
    assert shown(page) == ("2 shows", 2)
    pill("ALL").click()
    assert shown(page) == ("8 shows", 8)
    pill("Delta Duo").click()
    assert shown(page) == ("0 shows", 0)
    assert errors == [], f"Unexpected browser errors: {errors}"


def test_route_lines_and_date_labels(open_app):
    page, errors = open_app()
    page.locator(".artist-pill[data-artist='Alpha Artist']").click()
    routes = page.evaluate(
        """() => routeLayer.getLayers().map(l => ({
            color: l.options.color, dash: l.options.dashArray, weight: l.options.weight,
            opacity: l.options.opacity, points: l.getLatLngs().length,
        }))"""
    )
    assert routes == [{"color": "#38BDF8", "dash": "6, 6", "weight": 2.35, "opacity": 0.85, "points": 4}]
    assert page.evaluate("arrowLayer.getLayers().length") > 0
    assert page.get_attribute("#toggleRoute", "title") == "Toggle tour route lines and directional arrows"
    page.click("#toggleRoute")
    assert page.evaluate("routeLayer.getLayers().length + arrowLayer.getLayers().length") == 0

    page.click("#toggleDates")
    page.wait_for_selector(".map-date-pill")
    labels = page.locator(".map-date-pill").evaluate_all(
        """els => els.map(p => ({
            text: p.textContent, past: p.classList.contains('past'), border: getComputedStyle(p).borderTopColor,
        }))"""
    )
    assert {"text": "Feb 10", "past": True, "border": "rgba(148, 163, 184, 0.3)"} in labels
    upcoming = [label for label in labels if not label["past"]]
    assert upcoming and all(label["border"] == ACCENT for label in upcoming)
    assert {label["text"] for label in upcoming} <= {"Apr 9", "May 1", "Sep 5"}
    assert_css(page, ".map-date-pill", {
        "font-size": "10px",
        "font-weight": "600",
        "background-color": "rgba(8, 12, 20, 0.92)",
        "border-top-left-radius": "5px",
    })
    assert errors == [], f"Unexpected browser errors: {errors}"


def test_load_failure_message(open_app):
    page, _ = open_app(events_status=404)
    page.wait_for_function("document.getElementById('statusBadge').textContent === 'Could not load events.json'")
    assert page.title() == "Global Tour Radar"
    assert page.locator("#artistGrid .artist-pill").count() == 0
    assert page.text_content("#visibleCount") == "0 shows"
