#!/usr/bin/env python3
"""Schema and data-integrity validator for artists.yml and events.json."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import update_tours  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
REQUIRED_EVENT_FIELDS = (
    "id",
    "artist",
    "date",
    "display_date",
    "city",
    "country",
    "venue",
    "event_name",
    "lat",
    "lng",
)
VALID_STATUSES = {"active", "tba"}


def _is_valid_iso_date(value: str) -> bool:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _validate_event_list(
    events: object,
    label: str,
    tracked_artists: set[str],
    seen_ids: dict[str, str],
    errors: list[str],
    enforce_2027: bool = True,
) -> None:
    if not isinstance(events, list):
        errors.append(f"{label} must be a list.")
        return

    seen_semantic: dict[tuple[str, str, str, str], str] = {}
    range_groups: dict[tuple[str, str, str, str], list[tuple[str, str, str]]] = {}

    for idx, ev in enumerate(events):
        prefix = f"{label}[{idx}]"
        if not isinstance(ev, dict):
            errors.append(f"{prefix}: expected object, got {type(ev).__name__}.")
            continue

        ev_id = str(ev.get("id") or "<missing-id>")
        prefix = f"{label}[{idx}] ({ev_id})"

        for field in REQUIRED_EVENT_FIELDS:
            val = ev.get(field)
            if val is None or (isinstance(val, str) and not val.strip()):
                errors.append(f"{prefix}: missing or empty required field '{field}'.")

        raw_id = ev.get("id")
        if isinstance(raw_id, str) and raw_id.strip():
            if raw_id in seen_ids:
                errors.append(f"{prefix}: duplicate id '{raw_id}' (already used in {seen_ids[raw_id]}).")
            else:
                seen_ids[raw_id] = prefix

        artist = ev.get("artist")
        if isinstance(artist, str) and artist.strip() and tracked_artists and artist not in tracked_artists:
            errors.append(f"{prefix}: artist '{artist}' is not listed in artists.yml.")

        source_url = ev.get("source_url")
        if source_url not in (None, "") and not str(source_url).startswith(("http://", "https://")):
            errors.append(f"{prefix}: source_url '{source_url}' is not an http(s) URL.")

        date_val = ev.get("date")
        if not _is_valid_iso_date(date_val):
            errors.append(f"{prefix}: invalid date '{date_val}' (expected YYYY-MM-DD).")
        elif enforce_2027 and not (update_tours.TARGET_YEAR_START <= date_val <= update_tours.TARGET_YEAR_END):
            errors.append(
                f"{prefix}: date '{date_val}' is outside target window "
                f"{update_tours.TARGET_YEAR_START}..{update_tours.TARGET_YEAR_END}."
            )

        end_date_val = ev.get("end_date")
        effective_end = date_val if _is_valid_iso_date(date_val) else ""
        if end_date_val not in (None, ""):
            if not _is_valid_iso_date(end_date_val):
                errors.append(f"{prefix}: invalid end_date '{end_date_val}' (expected YYYY-MM-DD).")
            else:
                if _is_valid_iso_date(date_val) and end_date_val < date_val:
                    errors.append(f"{prefix}: end_date '{end_date_val}' precedes date '{date_val}'.")
                effective_end = end_date_val

        try:
            lat = float(ev.get("lat"))
            lng = float(ev.get("lng"))
            if not (-90.0 <= lat <= 90.0):
                errors.append(f"{prefix}: lat {lat} out of range [-90, 90].")
            if not (-180.0 <= lng <= 180.0):
                errors.append(f"{prefix}: lng {lng} out of range [-180, 180].")
            if lat == 0.0 and lng == 0.0:
                errors.append(f"{prefix}: coordinates (0, 0) look ungeocoded.")
        except (TypeError, ValueError):
            errors.append(f"{prefix}: non-numeric lat/lng ({ev.get('lat')!r}, {ev.get('lng')!r}).")

        if isinstance(artist, str) and _is_valid_iso_date(date_val):
            sem_key = update_tours.event_dedup_key(ev)
            if sem_key in seen_semantic:
                errors.append(
                    f"{prefix}: duplicate event matching {seen_semantic[sem_key]} "
                    f"on key {sem_key}."
                )
            else:
                seen_semantic[sem_key] = ev_id

            if effective_end:
                g_key = (
                    update_tours.normalize_text(ev.get("artist", "")),
                    update_tours.normalize_city(ev.get("city", "")),
                    update_tours.normalize_text(ev.get("venue", "")),
                    update_tours.normalize_text(ev.get("event_name", "")),
                )
                range_groups.setdefault(g_key, []).append((ev_id, date_val, effective_end))

    # Flag overlapping entries wholly contained inside another entry of the exact same event_name
    for g_key, items in range_groups.items():
        if len(items) < 2:
            continue
        for i, (id_a, start_a, end_a) in enumerate(items):
            for j, (id_b, start_b, end_b) in enumerate(items):
                if i == j:
                    continue
                if start_a <= start_b and end_b <= end_a and (start_a < start_b or end_b < end_a):
                    errors.append(
                        f"{label}: event '{id_b}' ({start_b}..{end_b}) is wholly contained "
                        f"inside '{id_a}' ({start_a}..{end_a}) for {g_key}."
                    )


def validate_data(
    artists_data: list[str],
    events_payload: dict,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for parsed artists list and events.json payload."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(artists_data, list) or not artists_data:
        errors.append("artists.yml must define a non-empty list of artists.")
        return errors, warnings

    if len(artists_data) != len(set(artists_data)):
        dups = [name for name, count in Counter(artists_data).items() if count > 1]
        errors.append(f"artists.yml contains duplicate artist names: {dups}.")

    tracked_set = set(artists_data)

    if not isinstance(events_payload, dict):
        errors.append("events.json root must be a JSON object.")
        return errors, warnings

    for key in ("artists", "events"):
        if key not in events_payload:
            errors.append(f"events.json missing top-level key '{key}'.")

    meta_map = events_payload.get("artists", {})
    if not isinstance(meta_map, dict):
        errors.append("events.json 'artists' must be an object mapping artist names to metadata.")
        meta_map = {}
    else:
        missing_in_json = tracked_set - set(meta_map.keys())
        extra_in_json = set(meta_map.keys()) - tracked_set
        if missing_in_json:
            errors.append(f"Artists in artists.yml missing from events.json['artists']: {sorted(missing_in_json)}.")
        if extra_in_json:
            errors.append(f"Artists in events.json['artists'] missing from artists.yml: {sorted(extra_in_json)}.")

        for name, meta in meta_map.items():
            if not isinstance(meta, dict):
                errors.append(f"artists['{name}']: metadata must be an object.")
                continue
            color = meta.get("color", "")
            if not isinstance(color, str) or not HEX_COLOR_RE.match(color):
                errors.append(f"artists['{name}']: invalid hex color '{color}'.")
            status = meta.get("status", "")
            if status not in VALID_STATUSES:
                errors.append(f"artists['{name}']: invalid status '{status}' (expected 'active' or 'tba').")
            note = meta.get("note", "")
            if not isinstance(note, str) or not note.strip():
                errors.append(f"artists['{name}']: note must be a non-empty string.")

    seen_ids: dict[str, str] = {}
    _validate_event_list(
        events_payload.get("events"),
        "events",
        tracked_set,
        seen_ids,
        errors,
        enforce_2027=True,
    )

    if "past_events" in events_payload:
        _validate_event_list(
            events_payload.get("past_events"),
            "past_events",
            tracked_set,
            seen_ids,
            errors,
            enforce_2027=False,
        )

    # Check artist active/tba status consistency against upcoming events
    events_list = events_payload.get("events", [])
    if isinstance(events_list, list) and isinstance(meta_map, dict):
        active_from_events = {
            ev.get("artist") for ev in events_list if isinstance(ev, dict) and ev.get("artist")
        }
        for name, meta in meta_map.items():
            if not isinstance(meta, dict):
                continue
            expected_status = "active" if name in active_from_events else "tba"
            if meta.get("status") != expected_status:
                errors.append(
                    f"artists['{name}']: status is '{meta.get('status')}' "
                    f"but upcoming event presence expects '{expected_status}'."
                )

        unsourced = sum(1 for ev in events_list if isinstance(ev, dict) and not ev.get("source_url"))
        if unsourced:
            warnings.append(f"{unsourced} upcoming event(s) have no source_url.")

        # Non-fatal warning for singleton crossover tags (often co-billing rather than a festival)
        cx_counts = Counter(
            ev.get("crossover")
            for ev in events_list
            if isinstance(ev, dict) and ev.get("crossover")
        )
        for cx, count in sorted(cx_counts.items()):
            if count == 1:
                warnings.append(
                    f"Crossover tag '{cx}' appears on only 1 event; verify if intended as a crossover chip."
                )

    return errors, warnings


def validate_files(
    artists_path: Path | str = ROOT_DIR / "artists.yml",
    events_path: Path | str = ROOT_DIR / "events.json",
) -> tuple[list[str], list[str]]:
    artists_list = update_tours.load_artists(str(artists_path))
    with open(events_path, "r", encoding="utf-8") as f:
        events_payload = json.load(f)
    return validate_data(artists_list, events_payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate artists.yml and events.json.")
    parser.add_argument("--artists", default=str(ROOT_DIR / "artists.yml"), help="Path to artists.yml")
    parser.add_argument("--events", default=str(ROOT_DIR / "events.json"), help="Path to events.json")
    args = parser.parse_args()

    try:
        errors, warnings = validate_files(args.artists, args.events)
    except Exception as exc:
        print(f"ERROR: Failed to load input files: {exc}", file=sys.stderr)
        return 1

    for warn in warnings:
        print(f"WARN: {warn}")

    if errors:
        print(f"FAILED: {len(errors)} validation error(s) found:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    with open(args.events, "r", encoding="utf-8") as f:
        payload = json.load(f)
    print(
        f"OK: {len(payload.get('artists', {}))} artists, "
        f"{len(payload.get('events', []))} upcoming events, "
        f"{len(payload.get('past_events', []))} past events validated."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
