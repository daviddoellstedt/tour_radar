# Global Tour Radar 2027

Interactive dark-mode world map and schedule tracker monitoring 2027 tour dates, club residencies, and festival appearances across tracked electronic and live artists.

**Live Site:** https://daviddoellstedt.github.io/tour_radar/

## Features

- **Interactive Global Map:** Dark-gray Esri basemap (with automatic OpenStreetMap fallback), custom color-coded artist pins, coordinate spiderfying for shared venues, and chronological tour route polylines when filtering by a single artist.
- **Multi-Dimensional Filtering:** Filter by artist, timeframe (`All Dates`, `Next 30 Days`, `Jan–Mar 2027`, `Apr–Jun 2027`, `Jul+ 2027`), festival crossovers (e.g., Coachella, Zamna Tulum, EDC Mexico, Palm Tree WPB), or free-text search across city, venue, and event name.
- **Automated Monthly & On-Push Updates:** A GitHub Actions workflow runs dedicated Google Search–grounded lookups per artist on the 1st of every month and whenever `artists.yml` is updated, geocoding new venues via OpenStreetMap Nominatim and archiving past dates into `events.json`.

## Repository Structure

| File | Purpose |
| :--- | :--- |
| `index.html` | Single-file Leaflet frontend that loads `events.json` live (with an embedded fallback snapshot). |
| `artists.yml` | Human-readable YAML list of tracked artists. |
| `update_tours.py` | Per-artist Gemini + Google Search scraper, Nominatim geocoder, and past-show archiver. |
| `events.json` | Live JSON data store read by `index.html` and updated automatically by GitHub Actions. |
| `.github/workflows/update-tours.yml` | Scheduled (`1st of every month`) and `push`-triggered GitHub Actions workflow. |

## Adding or Removing Artists

1. Open `artists.yml` in the repository root and add or remove an artist under `artists:`.
2. Commit the change to `main`.
3. GitHub Actions automatically triggers **Update Tour Radar Schedule**, searches for the updated artist list, writes the new schedule to `events.json`, and updates the live site at https://daviddoellstedt.github.io/tour_radar/.
