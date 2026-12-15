import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from google import genai
from google.genai import types

try:
    import yaml
except ImportError:
    yaml = None

ARTISTS_PATH = "artists.yml"
EVENTS_PATH = "events.json"
GEOCODE_CACHE = {}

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


def _parse_simple_yaml_artists(text):
    """Parse a YAML artists list without requiring third-party PyYAML."""
    artists = []
    in_artists_block = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if re.match(r"^artists\s*:", line):
            in_artists_block = True
            inline = line.split(":", 1)[1].strip()
            if inline.startswith("[") and inline.endswith("]"):
                for part in inline[1:-1].split(","):
                    cleaned = part.strip().strip("\"'")
                    if cleaned:
                        artists.append(cleaned)
            continue
        if line.startswith("- "):
            if in_artists_block or not artists:
                item = line[2:].strip()
                if item and item[0] in ("\"", "'") and item[-1] == item[0]:
                    item = item[1:-1]
                elif " #" in item:
                    item = item.split(" #", 1)[0].strip()
                if item:
                    artists.append(item)
        elif in_artists_block and ":" in line:
            break
    return artists


def load_artists(path=ARTISTS_PATH):
    """Load tracked artist names from artists.yml."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Artists config file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        raw_text = f.read()

    if yaml is not None:
        config = yaml.safe_load(raw_text) or {}
        if isinstance(config, list):
            raw_list = config
        elif isinstance(config, dict):
            raw_list = config.get("artists", [])
        else:
            raise ValueError(f"Invalid structure in {path}: expected a mapping or list.")
    else:
        raw_list = _parse_simple_yaml_artists(raw_text)

    artists = []
    seen = set()
    for item in raw_list:
        name = str(item).strip()
        if name and name not in seen:
            artists.append(name)
            seen.add(name)

    if not artists:
        raise ValueError(f"No artists found in {path}.")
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
            url, headers={"User-Agent": "tour-radar-updater/1.2"}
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


TARGET_YEAR_START = "2027-01-01"
TARGET_YEAR_END = "2027-12-31"


def archive_past_events(upcoming_events, existing_past_events, today_str):
    """Keep strictly 2027 upcoming events (date >= max(today, 2027-01-01) and <= 2027-12-31); archive past/pre-2027 shows."""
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

    archived_map = {}
    for ev in existing_past_events + newly_past:
        dedup_key = ev.get("id") or (
            f"{ev.get('artist', '').lower()}|{ev.get('date', '')}|{ev.get('city', '').lower()}"
        )
        archived_map[dedup_key] = ev

    past_sorted = sorted(
        archived_map.values(),
        key=lambda e: (e.get("date", ""), e.get("artist", "")),
        reverse=True,
    )
    return still_upcoming, past_sorted


def fetch_latest_events(current_data, artists=None):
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

    prompt = f"""
Today's date is {today_str}. This radar tracks strictly 2027 tour dates ({cutoff_start} through {TARGET_YEAR_END}).
Search the web for all currently announced upcoming 2027 tour dates, club shows, residencies, and festival appearances (between {cutoff_start} and {TARGET_YEAR_END}) for these artists:
{json.dumps(artists, ensure_ascii=False)}

Here is the existing JSON state:
{json.dumps({"artists": existing_artists, "events": existing_events}, ensure_ascii=False)}

Instructions:
1. Include ONLY 2027 events for artists in the list above with dates between "{cutoff_start}" and "{TARGET_YEAR_END}". Exclude all 2026 dates and any dates earlier than "{cutoff_start}".
2. Update each artist's "status" ("active" if they have upcoming 2027 dates between "{cutoff_start}" and "{TARGET_YEAR_END}", otherwise "tba") and concise "note" summarizing their 2027 tour status. Preserve each artist's existing hex "color" (or assign a distinct vibrant hex color if new).
3. For multi-day festival appearances, include "end_date" in "YYYY-MM-DD" format alongside "date" (start date in "YYYY-MM-DD") and human-readable "display_date" (e.g., "Mar 17–21, 2027").
4. Return ONLY valid JSON (no markdown fences, no commentary) matching this exact schema:
{{
  "artists": {{
    "Artist Name": {{"color": "#HEX", "status": "active", "note": "Summary"}}
  }},
  "events": [
    {{
      "id": "slug-yyyy-mm-dd",
      "artist": "Artist Name",
      "date": "YYYY-MM-DD",
      "end_date": "YYYY-MM-DD",
      "display_date": "Mon D, YYYY",
      "city": "City",
      "country": "Country",
      "venue": "Venue Name",
      "event_name": "Event or Tour Name",
      "lat": 0.0,
      "lng": 0.0,
      "crossover": ""
    }}
  ]
}}
"""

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
        raise ValueError(f"Model response did not contain valid JSON: {raw_text[:300]}")

    parsed = json.loads(match.group(0))
    raw_events = parsed.get("events", [])
    parsed_artists = parsed.get("artists", {})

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

    # Archive any events whose date/end_date has passed prior to today_str
    combined_for_check = existing_events + hydrated_events
    dedup_upcoming = {}
    for ev in combined_for_check:
        k = ev.get("id") or (
            f"{ev.get('artist', '').lower()}|{ev.get('date', '')}|{ev.get('city', '').lower()}"
        )
        dedup_upcoming[k] = ev

    upcoming_events, past_events = archive_past_events(
        list(dedup_upcoming.values()),
        current_data.get("past_events", []),
        today_str,
    )

    upcoming_events.sort(key=lambda e: (e.get("date", ""), e.get("artist", "")))

    # Build ordered artists metadata synced with artists.yml
    active_artists = {ev.get("artist") for ev in upcoming_events}
    artists_meta = {}
    for idx, artist_name in enumerate(artists):
        prev = existing_artists.get(artist_name, {})
        updated_entry = parsed_artists.get(artist_name, {})
        color = (
            prev.get("color")
            or updated_entry.get("color")
            or DEFAULT_COLORS[idx % len(DEFAULT_COLORS)]
        )
        note = (
            updated_entry.get("note")
            or prev.get("note")
            or "Monitoring for 2027 tour announcements"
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
        "last_checked": now_iso,
        "last_updated": now_iso if events_changed else (current_data.get("last_updated") or now_iso),
        "artists": artists_meta,
        "events": upcoming_events,
        "past_events": past_events,
    }


if __name__ == "__main__":
    current = load_current_data()
    updated = fetch_latest_events(current)
    with open(EVENTS_PATH, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(
        f"Checked at {updated['last_checked']}: "
        f"{len(updated['events'])} upcoming, {len(updated['past_events'])} archived."
    )