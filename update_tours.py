import json
import os
import time
from datetime import datetime, timezone
import requests
from google import genai
from google.genai import types

ARTISTS = [
    "RÜFÜS DU SOL",
    "Adriatique",
    "Monolink",
    "Bedouin",
    "WhoMadeWho",
    "ODESZA",
    "Franky Rizardo",
    "FISHER",
    "Fred again..",
    "Adam Ten",
    "PAWSA",
    "Elderbrook",
]

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "GlobalTourRadar/1.0 (github-actions-updater)"


def geocode_venue(venue: str, city: str, country: str, cache: dict) -> tuple[float, float] | None:
    key = f"{city}|{country}".lower().strip()
    if key in cache:
        return cache[key]

    for query in [f"{venue}, {city}, {country}", f"{city}, {country}"]:
        try:
            resp = requests.get(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                coords = (float(data[0]["lat"]), float(data[0]["lon"]))
                cache[key] = coords
                time.sleep(1.1)
                return coords
        except Exception as exc:
            print(f"Geocode warning for '{query}': {exc}")
        time.sleep(1.1)
    return None


def fetch_latest_events(existing_data: dict) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    client = genai.Client(api_key=api_key)
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    prompt = f"""
Today's date is {today_str}.
Search for all officially announced upcoming concert and festival tour dates over the next 12 months
for these 12 artists: {", ".join(ARTISTS)}.

Return ONLY valid JSON (no markdown fences) matching this exact structure:
{{
  "artists": {{
    "<Artist Name>": {{
      "status": "active" or "tba",
      "note": "Brief 1-sentence tour status summary"
    }}
  }},
  "events": [
    {{
      "artist": "<Exact artist name from list>",
      "date": "YYYY-MM-DD",
      "display_date": "MMM D, YYYY",
      "city": "City, State/Region",
      "country": "Country",
      "venue": "Venue Name",
      "event_name": "Tour or Festival Name",
      "crossover": "Shared festival name if multiple artists from list play there, else empty string"
    }}
  ]
}}
Only include upcoming events on or after {today_str}.
"""

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.1,
        ),
    )

    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    parsed = json.loads(raw)

    coord_cache = {}
    for ev in existing_data.get("events", []):
        k = f"{ev['city']}|{ev['country']}".lower().strip()
        coord_cache[k] = (ev["lat"], ev["lng"])

    artists_meta = existing_data.get("artists", {})
    for name, info in parsed.get("artists", {}).items():
        if name in artists_meta:
            artists_meta[name]["status"] = info.get("status", artists_meta[name]["status"])
            artists_meta[name]["note"] = info.get("note", artists_meta[name]["note"])

    enriched_events = []
    for idx, ev in enumerate(parsed.get("events", [])):
        coords = geocode_venue(ev.get("venue", ""), ev.get("city", ""), ev.get("country", ""), coord_cache)
        if not coords:
            continue
        slug = ev["artist"][:3].lower().replace(" ", "")
        enriched_events.append({
            "id": f"{slug}-{ev['date']}-{idx}",
            "artist": ev["artist"],
            "date": ev["date"],
            "display_date": ev.get("display_date", ev["date"]),
            "city": ev["city"],
            "country": ev["country"],
            "venue": ev.get("venue", "TBA"),
            "event_name": ev.get("event_name", ev["artist"]),
            "lat": round(coords[0], 4),
            "lng": round(coords[1], 4),
            "crossover": ev.get("crossover", ""),
        })

    enriched_events.sort(key=lambda x: (x["date"], x["artist"]))

    return {
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "artists": artists_meta,
        "events": enriched_events if enriched_events else existing_data.get("events", []),
    }


if __name__ == "__main__":
    with open("events.json", "r", encoding="utf-8") as f:
        current = json.load(f)

    updated = fetch_latest_events(current)
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
    print(f"Updated events.json with {len(updated['events'])} events.")
