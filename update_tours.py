import argparse
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import yaml

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

ARTIST_CANDIDATE_PATHS = ("artists.yml", "artists.yaml")
EVENTS_PATH = "events.json"
# Bump once a year; index.html reads it from events.json.
TARGET_YEAR = 2027
TARGET_YEAR_START = f"{TARGET_YEAR}-01-01"
TARGET_YEAR_END = f"{TARGET_YEAR}-12-31"
GEOCODE_CACHE = {}
PER_ARTIST_DELAY_SEC = 1.5
# Drop an event once successful searches have omitted it this many runs in a row.
MAX_MISSED_RUNS = 2

DEFAULT_COLORS = [
    "#38BDF8",
    "#A855F7",
    "#F59E0B",
    "#EC4899",
    "#10B981",
    "#6366F1",
    "#F97316",
    "#EF4444",
    "#14B8A6",
    "#8B5CF6",
    "#FACC15",
    "#FB7185",
    "#A3E635",
    "#22D3EE",
    "#E879F9",
]


def resolve_artists_path(path=None):
    """Return path to artists.yml or artists.yaml."""
    if path:
        if os.path.exists(path):
            return path
        raise FileNotFoundError(f"Artists config file not found: {path}")
    for candidate in ARTIST_CANDIDATE_PATHS:
        if os.path.exists(candidate):
            return candidate
    raise FileNotFoundError(
        "Artists config file not found (expected artists.yml or artists.yaml)."
    )


def load_artists(path=None):
    """Load tracked artist names from artists.yml or artists.yaml."""
    resolved = resolve_artists_path(path)
    with open(resolved, "r", encoding="utf-8") as f:
        raw_text = f.read()

    config = yaml.safe_load(raw_text) or {}
    if isinstance(config, list):
        raw_list = config
    elif isinstance(config, dict):
        raw_list = config.get("artists") or []
    else:
        raise ValueError(f"Invalid structure in {resolved}: expected a mapping or list.")

    artists = []
    seen = set()
    for item in raw_list:
        name = str(item).strip()
        if name and name not in seen:
            artists.append(name)
            seen.add(name)

    if not artists:
        raise ValueError(f"No artists found in {resolved}.")
    return artists


def load_current_data():
    if not os.path.exists(EVENTS_PATH):
        return {
            "last_checked": "",
            "last_updated": "",
            "artists": {},
            "events": [],
            "past_events": [],
        }
    with open(EVENTS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("artists", {})
    data.setdefault("events", [])
    data.setdefault("past_events", [])
    for ev in data["events"]:
        if ev.get("lat") is not None and ev.get("lng") is not None:
            key = f"{ev.get('venue', '')}|{ev.get('city', '')}|{ev.get('country', '')}".lower()
            GEOCODE_CACHE[key] = (float(ev["lat"]), float(ev["lng"]))
    return data


def geocode_location(venue, city, country):
    key = f"{venue}|{city}|{country}".lower()
    if key in GEOCODE_CACHE:
        return GEOCODE_CACHE[key]

    queries = [
        f"{venue}, {city}, {country}",
        f"{city}, {country}",
    ]
    for q in queries:
        if not q.strip(", "):
            continue
        url = (
            "https://nominatim.openstreetmap.org/search?format=json&limit=1&q="
            + urllib.parse.quote(q)
        )
        req = urllib.request.Request(
            url, headers={"User-Agent": "tour-radar-updater/1.3"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                results = json.loads(resp.read().decode("utf-8"))
                if results:
                    lat = round(float(results[0]["lat"]), 4)
                    lng = round(float(results[0]["lon"]), 4)
                    GEOCODE_CACHE[key] = (lat, lng)
                    time.sleep(1.1)
                    return lat, lng
        except Exception:
            pass
        time.sleep(1.1)

    return None, None


def get_effective_end_date(ev):
    """Return YYYY-MM-DD end date for multi-day festivals if present, else start date."""
    start_str = str(ev.get("date", "")).strip()
    end_str = str(ev.get("end_date", "")).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", end_str):
        return end_str
    return start_str


def normalize_text(value):
    """Fold Unicode accents, lowercase, and collapse punctuation for semantic keys."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def normalize_city(value):
    """Normalize city names, stripping trailing 2-letter state/province codes (e.g. ', CO')."""
    raw = str(value or "").strip()
    raw = re.sub(r",\s*[A-Za-z]{2}\s*$", "", raw)
    return normalize_text(raw)


def event_dedup_key(ev):
    """Semantic key identifying a show independently of scraper-generated ID slugs."""
    return (
        normalize_text(ev.get("artist", "")),
        str(ev.get("date", "")).strip(),
        normalize_city(ev.get("city", "")),
        normalize_text(ev.get("venue", "")),
    )


def event_group_key(ev):
    """Key for overlap checks; ignores '(Weekend 1)'-style suffixes and years in event names."""
    name = re.sub(r"\([^)]*\)|\bweekend\s*\d+\b|\b20\d\d\b", " ", str(ev.get("event_name", "")), flags=re.I)
    return (
        normalize_text(ev.get("artist", "")),
        normalize_city(ev.get("city", "")),
        normalize_text(ev.get("venue", "")),
        normalize_text(name),
    )


def _date_span_days(ev):
    start_str = str(ev.get("date", "")).strip()
    end_str = get_effective_end_date(ev)
    try:
        start_dt = datetime.strptime(start_str, "%Y-%m-%d")
        end_dt = datetime.strptime(end_str, "%Y-%m-%d")
        return max(0, (end_dt - start_dt).days)
    except ValueError:
        return 0


def _has_valid_coords(ev):
    try:
        lat = float(ev.get("lat"))
        lng = float(ev.get("lng"))
    except (TypeError, ValueError):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0 and not (lat == 0.0 and lng == 0.0)


def merge_event_records(existing, incoming):
    """Merge two duplicate records while preserving richer metadata and stable IDs."""
    merged = dict(existing)

    # Prefer incoming text fields when present and non-empty, except keep existing ID
    # so IDs remain stable across monthly runs.
    for field in ("artist", "country", "venue", "event_name", "source_url"):
        inc_val = incoming.get(field)
        if inc_val not in (None, "") and not merged.get(field):
            merged[field] = inc_val

    # Preserve non-empty crossover if either record has one.
    if not merged.get("crossover") and incoming.get("crossover"):
        merged["crossover"] = incoming["crossover"]

    # Prefer the record covering a wider valid date span (e.g. multi-day festival).
    if _date_span_days(incoming) > _date_span_days(merged):
        merged["date"] = incoming["date"]
        if incoming.get("end_date"):
            merged["end_date"] = incoming["end_date"]
        if incoming.get("display_date"):
            merged["display_date"] = incoming["display_date"]
    elif not merged.get("end_date") and incoming.get("end_date"):
        merged["end_date"] = incoming["end_date"]

    if not merged.get("display_date") and incoming.get("display_date"):
        merged["display_date"] = incoming["display_date"]

    # Keep valid non-zero coordinates.
    if not _has_valid_coords(merged) and _has_valid_coords(incoming):
        merged["lat"] = incoming["lat"]
        merged["lng"] = incoming["lng"]

    # Keep existing city if already set; populate if missing.
    if not merged.get("city") and incoming.get("city"):
        merged["city"] = incoming["city"]

    # Keep existing id unless missing.
    if not merged.get("id") and incoming.get("id"):
        merged["id"] = incoming["id"]

    # Seen by either record this run means not missed.
    if not incoming.get("missed_runs"):
        merged.pop("missed_runs", None)

    return merged


def deduplicate_events(events):
    """Deduplicate events by normalized (artist, date, city, venue) and collapse
    single-day or narrower duplicates wholly contained inside a multi-day entry
    with the same artist, city, venue, and event_name.
    """
    # Pass 1: exact normalized (artist, date, city, venue) match
    by_key = {}
    for ev in events:
        key = event_dedup_key(ev)
        if key in by_key:
            by_key[key] = merge_event_records(by_key[key], ev)
        else:
            by_key[key] = dict(ev)

    # Pass 2: collapse strictly contained overlapping duplicates of the same event_name
    grouped = {}
    for ev in by_key.values():
        grouped.setdefault(event_group_key(ev), []).append(ev)

    result = []
    for items in grouped.values():
        if len(items) == 1:
            result.extend(items)
            continue
        # Process wider spans first so multi-day festival entries absorb single-day dupes.
        ordered = sorted(
            items,
            key=lambda e: (-_date_span_days(e), str(e.get("date", "")), str(e.get("id", ""))),
        )
        kept = []
        for ev in ordered:
            start = str(ev.get("date", "")).strip()
            end = get_effective_end_date(ev)
            contained_idx = None
            for idx, existing in enumerate(kept):
                ex_start = str(existing.get("date", "")).strip()
                ex_end = get_effective_end_date(existing)
                if start and end and ex_start and ex_end and ex_start <= start and end <= ex_end:
                    contained_idx = idx
                    break
            if contained_idx is not None:
                kept[contained_idx] = merge_event_records(kept[contained_idx], ev)
            else:
                kept.append(ev)
        result.extend(kept)

    result.sort(key=lambda e: (str(e.get("date", "")), str(e.get("artist", "")), str(e.get("id", ""))))
    return result


def archive_past_events(upcoming_events, existing_past_events, today_str):
    """Keep target-year upcoming events (date >= max(today, year start) and <= year end); archive past shows."""
    cutoff_start = max(today_str, TARGET_YEAR_START)
    still_upcoming = []
    newly_past = []

    for ev in upcoming_events:
        start_str = str(ev.get("date", "")).strip()
        effective_end = get_effective_end_date(ev)
        if not start_str or start_str < TARGET_YEAR_START or start_str > TARGET_YEAR_END:
            continue
        if effective_end and effective_end < cutoff_start:
            newly_past.append(ev)
        else:
            still_upcoming.append(ev)

    still_upcoming = deduplicate_events(still_upcoming)
    past_sorted = sorted(
        deduplicate_events(list(existing_past_events) + newly_past),
        key=lambda e: (e.get("date", ""), e.get("artist", "")),
        reverse=True,
    )
    return still_upcoming, past_sorted


def fetch_artist_events(client, artist_name, existing_meta, existing_artist_events, today_str, cutoff_start):
    """Run a dedicated Google Search grounded query for a single artist."""
    if types is None:
        raise RuntimeError("google-genai is required to fetch artist events.")

    prompt = f"""
Today's date is {today_str}. This radar tracks strictly {TARGET_YEAR} tour dates ({cutoff_start} through {TARGET_YEAR_END}).
Search the web thoroughly (official website, Resident Advisor, Songkick, Bandsintown, Ticketmaster, and festival lineups) for ALL currently announced upcoming {TARGET_YEAR} tour dates, club shows, residencies, and festival appearances between {cutoff_start} and {TARGET_YEAR_END} for the electronic/live music artist: "{artist_name}".

Here are the events currently listed for "{artist_name}" (they may be outdated or wrong):
{json.dumps({"meta": existing_meta, "events": existing_artist_events}, ensure_ascii=False)}

Instructions:
1. Include ONLY {TARGET_YEAR} events for "{artist_name}" with dates between "{cutoff_start}" and "{TARGET_YEAR_END}". Exclude all {TARGET_YEAR - 1} dates and any dates earlier than "{cutoff_start}".
2. Re-verify each listed event and include it only if you find it currently announced; add every newly announced {TARGET_YEAR} show or festival appearance found.
2a. Every event MUST include "source_url": the URL of a page confirming that specific show. Omit any event you cannot source.
3. Provide a concise "note" summarizing "{artist_name}"'s {TARGET_YEAR} tour status (e.g., headline tour, residencies, key festivals, or monitoring if none announced yet).
4. For multi-day festival appearances, include "end_date" in "YYYY-MM-DD" format alongside "date" (start date in "YYYY-MM-DD") and human-readable "display_date" (e.g., "Mar 17–21, {TARGET_YEAR}").
5. Return ONLY valid JSON (no markdown fences, no commentary) matching this exact schema:
{{
  "note": "Summary of {TARGET_YEAR} tour status",
  "events": [
    {{
      "id": "slug-yyyy-mm-dd",
      "artist": "{artist_name}",
      "date": "YYYY-MM-DD",
      "end_date": "YYYY-MM-DD",
      "display_date": "Mon D, YYYY",
      "city": "City",
      "country": "Country",
      "venue": "Venue Name",
      "event_name": "Event or Tour Name",
      "lat": 0.0,
      "lng": 0.0,
      "crossover": "",
      "source_url": "https://..."
    }}
  ]
}}
"""

    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.1,
                ),
            )
            raw_text = (response.text or "").strip()
            match = re.search(r"\{[\s\S]*\}", raw_text)
            if not match:
                raise ValueError(f"Non-JSON response for {artist_name}: {raw_text[:200]}")
            parsed = json.loads(match.group(0))
            events = [
                ev for ev in parsed.get("events", [])
                if str(ev.get("source_url", "")).startswith(("http://", "https://"))
            ]
            for ev in events:
                ev["artist"] = artist_name
                ev.pop("missed_runs", None)
            return parsed.get("note", ""), events, True
        except Exception as exc:
            err_str = str(exc)
            is_rate_limit = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str
            if attempt < max_attempts:
                backoff = (4 * attempt) if is_rate_limit else (2 * attempt)
                print(f"[{artist_name}] Attempt {attempt} failed ({err_str[:120]}); retrying in {backoff}s...")
                time.sleep(backoff)
            else:
                print(f"[{artist_name}] Warning: keeping existing events after {max_attempts} attempts ({err_str[:120]}).")
                return existing_meta.get("note", ""), [], False


def ensure_unique_ids(*event_lists):
    """Suffix colliding IDs with -2, -3, ...; earlier lists keep their IDs."""
    seen = set()
    for events in event_lists:
        for ev in events:
            base = new_id = str(ev.get("id", ""))
            n = 2
            while new_id in seen:
                new_id = f"{base}-{n}"
                n += 1
            ev["id"] = new_id
            seen.add(new_id)


def fetch_latest_events(current_data, artists=None, only_new=False):
    """Search each artist and return the updated events.json payload.

    With only_new, search only artists missing from current_data and keep the rest unchanged.
    """
    if genai is None:
        raise RuntimeError("google-genai is required to fetch latest events.")

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    artists = artists if artists is not None else load_artists()
    tracked_set = set(artists)

    client = genai.Client(api_key=api_key)
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    cutoff_start = max(today_str, TARGET_YEAR_START)

    existing_artists = {
        k: v for k, v in current_data.get("artists", {}).items() if k in tracked_set
    }
    existing_events = [
        ev for ev in current_data.get("events", []) if ev.get("artist") in tracked_set
    ]

    raw_events = []
    parsed_notes = {}
    carried_events = []

    for idx, artist_name in enumerate(artists):
        artist_existing_events = [
            ev for ev in existing_events if ev.get("artist") == artist_name
        ]
        artist_existing_meta = existing_artists.get(artist_name, {})
        if only_new and artist_name in existing_artists:
            carried_events.extend(artist_existing_events)
            continue
        note, found_events, ok = fetch_artist_events(
            client=client,
            artist_name=artist_name,
            existing_meta=artist_existing_meta,
            existing_artist_events=artist_existing_events,
            today_str=today_str,
            cutoff_start=cutoff_start,
        )
        parsed_notes[artist_name] = note
        raw_events.extend(found_events)
        # Count a miss on every existing event; merging with a fresh match clears it.
        for ev in artist_existing_events:
            ev = dict(ev)
            if ok:
                ev["missed_runs"] = ev.get("missed_runs", 0) + 1
            carried_events.append(ev)
        print(f"Searched {artist_name}: {len(found_events)} event(s) returned.")
        if idx < len(artists) - 1:
            time.sleep(PER_ARTIST_DELAY_SEC)

    # Populate missing coordinates via Nominatim for tracked artists
    hydrated_events = []
    for ev in raw_events:
        if ev.get("artist") not in tracked_set:
            continue
        lat = ev.get("lat")
        lng = ev.get("lng")
        if lat in (None, 0, 0.0) or lng in (None, 0, 0.0):
            g_lat, g_lng = geocode_location(
                ev.get("venue", ""), ev.get("city", ""), ev.get("country", "")
            )
            if g_lat is not None and g_lng is not None:
                ev["lat"] = g_lat
                ev["lng"] = g_lng
        if ev.get("lat") is not None and ev.get("lng") is not None:
            hydrated_events.append(ev)

    # A fresh event reusing an existing ID is the model's update of that show; it replaces the old copy.
    fresh_keys = {(ev.get("artist"), ev.get("id")) for ev in hydrated_events}
    carried_events = [ev for ev in carried_events if (ev.get("artist"), ev.get("id")) not in fresh_keys]

    # Merge existing + newly fetched events using semantic deduplication, then archive past shows
    combined_for_check = [
        ev for ev in deduplicate_events(carried_events + hydrated_events)
        if ev.get("missed_runs", 0) < MAX_MISSED_RUNS
    ]
    upcoming_events, past_events = archive_past_events(
        combined_for_check,
        current_data.get("past_events", []),
        today_str,
    )

    upcoming_events.sort(key=lambda e: (e.get("date", ""), e.get("artist", "")))
    ensure_unique_ids(past_events, upcoming_events)

    # Build ordered artists metadata synced with artists.yml
    active_artists = {ev.get("artist") for ev in upcoming_events}
    artists_meta = {}
    for idx, artist_name in enumerate(artists):
        prev = existing_artists.get(artist_name, {})
        color = prev.get("color") or DEFAULT_COLORS[idx % len(DEFAULT_COLORS)]
        note = (
            parsed_notes.get(artist_name)
            or prev.get("note")
            or f"Monitoring for {TARGET_YEAR} tour announcements"
        )
        artists_meta[artist_name] = {
            "color": color,
            "status": "active" if artist_name in active_artists else "tba",
            "note": note,
        }

    now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    old_events_json = json.dumps(current_data.get("events", []), sort_keys=True)
    new_events_json = json.dumps(upcoming_events, sort_keys=True)
    events_changed = old_events_json != new_events_json

    return {
        "year": TARGET_YEAR,
        "last_checked": now_iso,
        "last_updated": now_iso if events_changed else (current_data.get("last_updated") or now_iso),
        "artists": artists_meta,
        "events": upcoming_events,
        "past_events": past_events,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only-new", action="store_true", help="Only search artists not yet in events.json.")
    args = parser.parse_args()
    current = load_current_data()
    updated = fetch_latest_events(current, only_new=args.only_new)
    with open(EVENTS_PATH, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(
        f"Checked at {updated['last_checked']}: "
        f"{len(updated['events'])} upcoming, {len(updated['past_events'])} archived."
    )
