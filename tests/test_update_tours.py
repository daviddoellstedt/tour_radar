"""Unit tests for update_tours.py helpers and validate_data.py."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys

try:
    import pytest
except ImportError:  # Allows running pure-Python fallback outside pytest
    pytest = None

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import update_tours  # noqa: E402
from tests import validate_data  # noqa: E402


def _make_event(**overrides):
    base = {
        "id": "artist-2027-05-01",
        "artist": "Adriatique",
        "date": "2027-05-01",
        "end_date": "2027-05-01",
        "display_date": "May 1, 2027",
        "city": "London",
        "country": "United Kingdom",
        "venue": "Fulham Palace",
        "event_name": "Adriatique All Day Long",
        "lat": 51.4704,
        "lng": -0.2154,
        "crossover": "",
    }
    base.update(overrides)
    return base


def test_load_artists_deduplicates_and_validates(tmp_path):
    cfg = tmp_path / "artists.yml"
    cfg.write_text("artists:\n  - Monolink\n  - Monolink\n  - Bedouin\n", encoding="utf-8")
    assert update_tours.load_artists(str(cfg)) == ["Monolink", "Bedouin"]

    empty_cfg = tmp_path / "empty.yml"
    empty_cfg.write_text("artists:\n", encoding="utf-8")
    if pytest is not None:
        with pytest.raises(ValueError):
            update_tours.load_artists(str(empty_cfg))
        with pytest.raises(FileNotFoundError):
            update_tours.load_artists(str(tmp_path / "missing.yml"))


def test_get_effective_end_date():
    assert update_tours.get_effective_end_date({"date": "2027-03-17", "end_date": "2027-03-21"}) == "2027-03-21"
    assert update_tours.get_effective_end_date({"date": "2027-03-17", "end_date": "invalid"}) == "2027-03-17"
    assert update_tours.get_effective_end_date({"date": "2027-03-17"}) == "2027-03-17"


def test_deduplicate_events_collapses_same_show_different_ids():
    ev1 = _make_event(
        id="who-2027-01-08-2",
        artist="WhoMadeWho",
        date="2027-01-08",
        city="Tulum",
        country="Mexico",
        venue="Zamna Tulum",
        event_name="Adriatique present X Tulum",
        crossover="X Tulum",
    )
    ev2 = _make_event(
        id="who-2027-01-08",
        artist="WhoMadeWho",
        date="2027-01-08",
        city="Tulum",
        country="Mexico",
        venue="Zamna Tulum",
        event_name="Adriatique present X Tulum",
        crossover="",
    )
    deduped = update_tours.deduplicate_events([ev1, ev2])
    assert len(deduped) == 1
    assert deduped[0]["crossover"] == "X Tulum"


def test_deduplicate_events_normalizes_state_suffix_and_accents():
    aspen_1 = _make_event(
        id="who-2027-02-13-9",
        artist="WhoMadeWho",
        date="2027-02-13",
        city="Aspen, CO",
        country="United States",
        venue="The Snow Lodge",
        event_name="WhoMadeWho Live",
    )
    aspen_2 = _make_event(
        id="who-2027-02-13",
        artist="WhoMadeWho",
        date="2027-02-13",
        city="Aspen",
        country="United States",
        venue="The Snow Lodge",
        event_name="WhoMadeWho Live",
    )
    accent_1 = _make_event(
        id="mon-1",
        artist="Monolink",
        date="2027-01-02",
        city="Florianópolis",
        country="Brazil",
        venue="P12 Beach Club",
    )
    accent_2 = _make_event(
        id="mon-2",
        artist="Monolink",
        date="2027-01-02",
        city="Florianopolis",
        country="Brazil",
        venue="P12 Beach Club",
    )
    deduped = update_tours.deduplicate_events([aspen_1, aspen_2, accent_1, accent_2])
    assert len(deduped) == 2


def test_deduplicate_events_collapses_duplicate_coachella_weekends():
    w1_a = _make_event(
        id="paw-2027-04-09-20",
        artist="PAWSA",
        date="2027-04-09",
        end_date="2027-04-11",
        display_date="Apr 9–11, 2027",
        city="Indio, CA",
        country="United States",
        venue="Empire Polo Club",
        event_name="Coachella Valley Music and Arts Festival",
        crossover="Coachella",
    )
    w1_b = _make_event(**{**w1_a, "id": "paw-2027-04-09-21"})
    w2_a = _make_event(
        **{
            **w1_a,
            "id": "paw-2027-04-16-21",
            "date": "2027-04-16",
            "end_date": "2027-04-18",
            "display_date": "Apr 16–18, 2027",
        }
    )
    w2_b = _make_event(**{**w2_a, "id": "paw-2027-04-16-22"})

    deduped = update_tours.deduplicate_events([w1_a, w1_b, w2_a, w2_b])
    assert [e["date"] for e in deduped] == ["2027-04-09", "2027-04-16"]


def test_deduplicate_events_ignores_weekend_suffix_in_event_name():
    w1 = _make_event(id="w1", date="2027-04-09", end_date="2027-04-11", event_name="Coachella (Weekend 1)")
    w1_day = _make_event(id="w1-day", date="2027-04-11", end_date="2027-04-11", event_name="Coachella 2027")
    w2 = _make_event(id="w2", date="2027-04-16", end_date="2027-04-18", event_name="Coachella Weekend 2")
    deduped = update_tours.deduplicate_events([w1, w1_day, w2])
    assert [e["id"] for e in deduped] == ["w1", "w2"]


def test_deduplicate_events_collapses_contained_multiday_overlap():
    two_day = _make_event(
        id="adr-2027-06-11-1",
        artist="Adriatique",
        date="2027-06-11",
        end_date="2027-06-12",
        display_date="Jun 11–12, 2027",
        city="Toronto",
        country="Canada",
        venue="Port Lands",
        event_name="Adriatique presents X Forever: Toronto",
    )
    single_day = _make_event(
        id="adr-2027-06-12-1",
        artist="Adriatique",
        date="2027-06-12",
        end_date="2027-06-12",
        display_date="Jun 12, 2027",
        city="Toronto",
        country="Canada",
        venue="Port Lands",
        event_name="Adriatique presents X Forever: Toronto",
        crossover="X Forever",
    )
    # Feed single-day first to prove wider span still wins and absorbs crossover
    deduped = update_tours.deduplicate_events([single_day, two_day])
    assert len(deduped) == 1
    assert deduped[0]["id"] == "adr-2027-06-11-1"
    assert deduped[0]["date"] == "2027-06-11"
    assert deduped[0]["end_date"] == "2027-06-12"
    assert deduped[0]["crossover"] == "X Forever"


def test_deduplicate_events_preserves_distinct_cities_and_consecutive_nights():
    bob_floripa = _make_event(
        id="bob-2027-01-09-a",
        artist="Bob Moses",
        date="2027-01-09",
        end_date="2027-01-09",
        city="Florianópolis",
        country="Brazil",
        venue="Infnty Festival",
    )
    bob_rio = _make_event(
        id="bob-2027-01-09-b",
        artist="Bob Moses",
        date="2027-01-09",
        end_date="2027-01-09",
        city="Rio de Janeiro",
        country="Brazil",
        venue="Templo",
    )
    eld_n1 = _make_event(
        id="eld-2027-03-19-24",
        artist="Elderbrook",
        date="2027-03-19",
        end_date="2027-03-19",
        city="Montreal, QC",
        country="Canada",
        venue="MTELUS",
        event_name="Heart on a Wire Tour",
    )
    eld_n2 = _make_event(
        **{
            **eld_n1,
            "id": "eld-2027-03-20-24",
            "date": "2027-03-20",
            "end_date": "2027-03-20",
        }
    )

    deduped = update_tours.deduplicate_events([bob_floripa, bob_rio, eld_n1, eld_n2])
    assert len(deduped) == 4


def test_merge_event_records_prefers_valid_coords_and_preserves_crossover():
    existing = _make_event(id="stable-id", lat=0.0, lng=0.0, crossover="Coachella")
    incoming = _make_event(id="new-slug", lat=33.676, lng=-116.2372, crossover="")
    merged = update_tours.merge_event_records(existing, incoming)
    assert merged["id"] == "stable-id"
    assert merged["lat"] == 33.676
    assert merged["lng"] == -116.2372
    assert merged["crossover"] == "Coachella"


def test_fetch_latest_events_drops_omitted_events_after_grace_period(monkeypatch):
    kept = _make_event(id="kept", date="2027-06-01", end_date="2027-06-01", source_url="https://a")
    gone = _make_event(id="gone", date="2027-07-01", end_date="2027-07-01", venue="Elsewhere")
    responses = {"ok": True}

    def fake_fetch(**kwargs):
        if not responses["ok"]:
            return "", [], False
        return "note", [_make_event(id="new-slug", date="2027-06-01", end_date="2027-06-01", source_url="https://a")], True

    monkeypatch.setattr(update_tours, "genai", type("G", (), {"Client": lambda api_key: None}))
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(update_tours, "fetch_artist_events", fake_fetch)
    monkeypatch.setattr(update_tours.time, "sleep", lambda s: None)

    data = {"artists": {}, "events": [kept, gone], "past_events": []}
    data = update_tours.fetch_latest_events(data, artists=["Adriatique"])
    by_id = {e["id"]: e for e in data["events"]}
    assert "missed_runs" not in by_id["kept"]
    assert by_id["gone"]["missed_runs"] == 1

    # A failed fetch must not count as a miss.
    responses["ok"] = False
    data = update_tours.fetch_latest_events(data, artists=["Adriatique"])
    assert {e["id"]: e.get("missed_runs") for e in data["events"]} == {"kept": None, "gone": 1}

    responses["ok"] = True
    data = update_tours.fetch_latest_events(data, artists=["Adriatique"])
    assert [e["id"] for e in data["events"]] == ["kept"]


def test_fetch_latest_events_only_new_skips_known_artists(monkeypatch):
    searched = []

    def fake_fetch(**kwargs):
        searched.append(kwargs["artist_name"])
        return "note", [_make_event(id="mono", artist="Monolink", date="2027-08-01", source_url="https://a")], True

    monkeypatch.setattr(update_tours, "genai", type("G", (), {"Client": lambda api_key: None}))
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(update_tours, "fetch_artist_events", fake_fetch)
    monkeypatch.setattr(update_tours.time, "sleep", lambda s: None)

    known = _make_event(id="known", date="2027-06-01")
    data = {"artists": {"Adriatique": {"color": "#A855F7", "note": "n"}}, "events": [known], "past_events": []}
    data = update_tours.fetch_latest_events(data, artists=["Adriatique", "Monolink"], only_new=True)
    assert searched == ["Monolink"]
    assert [e["id"] for e in data["events"]] == ["known", "mono"]
    assert "missed_runs" not in data["events"][0]


def test_fetch_latest_events_fresh_event_with_same_id_replaces_old_copy(monkeypatch):
    old = _make_event(id="bob-moses-2027-02-06", date="2027-02-06", venue="Various Venues")
    fresh = _make_event(id="bob-moses-2027-02-06", date="2027-02-06", venue="Meyer Amphitheatre", source_url="https://a")

    monkeypatch.setattr(update_tours, "genai", type("G", (), {"Client": lambda api_key: None}))
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(update_tours, "fetch_artist_events", lambda **kw: ("note", [dict(fresh)], True))
    monkeypatch.setattr(update_tours.time, "sleep", lambda s: None)

    data = {"artists": {}, "events": [old], "past_events": []}
    data = update_tours.fetch_latest_events(data, artists=["Adriatique"])
    assert [(e["id"], e["venue"]) for e in data["events"]] == [("bob-moses-2027-02-06", "Meyer Amphitheatre")]
    assert "missed_runs" not in data["events"][0]


def test_ensure_unique_ids_suffixes_collisions():
    past = [_make_event(id="a")]
    upcoming = [_make_event(id="a"), _make_event(id="b"), _make_event(id="b")]
    update_tours.ensure_unique_ids(past, upcoming)
    assert [e["id"] for e in past + upcoming] == ["a", "a-2", "b", "b-2"]


def test_archive_past_events_year_bounds_and_multiday_cutoff():
    events = [
        _make_event(id="pre-2027", date="2026-12-30", end_date="2026-12-30"),
        _make_event(id="post-2027", date="2028-01-02", end_date="2028-01-02"),
        _make_event(id="ended", date="2027-01-05", end_date="2027-01-06"),
        _make_event(id="ongoing-fest", date="2027-01-08", end_date="2027-01-12"),
        _make_event(id="future", date="2027-03-01", end_date="2027-03-01"),
    ]
    existing_past = [
        _make_event(id="ended-dup-id", date="2027-01-05", end_date="2027-01-06"),
    ]
    upcoming, past = update_tours.archive_past_events(events, existing_past, today_str="2027-01-10")
    assert [e["id"] for e in upcoming] == ["ongoing-fest", "future"]
    # Existing past + newly ended show with different ID collapse to 1 archived entry
    assert len(past) == 1
    assert past[0]["date"] == "2027-01-05"


def test_validate_data_catches_errors():
    artists = ["Adriatique", "ODESZA"]
    good_payload = {
        "year": update_tours.TARGET_YEAR,
        "artists": {
            "Adriatique": {"color": "#A855F7", "status": "active", "note": "Touring in 2027."},
            "ODESZA": {"color": "#6366F1", "status": "tba", "note": "No dates announced."},
        },
        "events": [_make_event()],
        "past_events": [],
    }
    errors, _ = validate_data.validate_data(artists, good_payload)
    assert errors == []

    # Out-of-2027 + bad coords + duplicate semantic event + bad status
    bad_payload = deepcopy(good_payload)
    bad_payload["artists"]["ODESZA"]["status"] = "active"
    bad_payload["events"].append(_make_event(id="dup-id-diff"))
    bad_payload["events"].append(_make_event(id="bad-year", date="2026-12-31", end_date="2026-12-31", lat=95.0))
    errors, _ = validate_data.validate_data(artists, bad_payload)
    assert any("duplicate event" in e for e in errors)
    assert any("outside target window" in e for e in errors)
    assert any("out of range" in e for e in errors)
    assert any("expects 'tba'" in e for e in errors)


def test_repo_artists_and_events_validate_cleanly():
    errors, _ = validate_data.validate_files(
        ROOT_DIR / "artists.yml",
        ROOT_DIR / "events.json",
    )
    assert errors == [], f"Repository data validation failed: {errors}"
