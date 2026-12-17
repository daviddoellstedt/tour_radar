# Global Tour Radar

Interactive dark-mode world map and schedule tracker monitoring tour dates, club residencies, and festival appearances for a target year (`TARGET_YEAR` in `update_tours.py`, currently 2027) across tracked electronic and live artists.

**Live Site:** https://daviddoellstedt.github.io/tour_radar/

## Features

- **Interactive Global Map:** Dark-gray Esri basemap (with automatic CARTO Dark Matter fallback), custom color-coded artist pins, coordinate spiderfying for shared venues, a San Francisco home base pin, and toggleable overlays for chronological tour routes (with directional arrows) and collision-aware date labels when filtering by one or more artists.
- **Multi-Dimensional Filtering:** Filter by single or multiple artists, custom `From`/`To` date ranges (with one-click reset), festival crossovers (e.g., X Tulum, EDC Mexico, Time Warp, Coachella), or free-text search across city, venue, and event name.
- **Event Feed & Calendar Sync:** Pinned `SHOWS` header with live count, click-to-fly event cards, dimmed past events, and one-click **+ Google Calendar** links in both the feed and map popups.
- **Automated Monthly & On-Push Updates:** A GitHub Actions workflow runs dedicated Google Search–grounded lookups per artist on the 1st of every month and whenever `artists.yml` is updated, geocoding new venues via OpenStreetMap Nominatim and archiving past dates into `events.json`.

## Repository Structure

| File | Purpose |
| :--- | :--- |
| `index.html` | Single-file Leaflet frontend that loads `events.json` live. |
| `artists.yml` | Human-readable YAML list of tracked artists. |
| `update_tours.py` | Per-artist Gemini + Google Search scraper, Nominatim geocoder, and past-show archiver. |
| `events.json` | Live JSON data store read by `index.html` and updated automatically by GitHub Actions. |
| `.github/workflows/update-tours.yml` | Scheduled (`1st of every month`) and `push`-triggered GitHub Actions workflow. |

## Adding or Removing Artists

1. Open `artists.yml` in the repository root and add or remove an artist under `artists:`.
2. Commit the change to `main`.
3. GitHub Actions automatically triggers **Update Tour Radar Schedule**, searches only the newly added artists (removed artists are dropped without a search; everyone is refreshed on the monthly run), writes the new schedule to `events.json`, and updates the live site at https://daviddoellstedt.github.io/tour_radar/.
