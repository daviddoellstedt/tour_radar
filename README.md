# Global Tour Radar 2026–2027

An interactive, self-updating world map and tour schedule tracker for following live electronic and festival tour dates across the globe.

## Overview

Global Tour Radar visualizes upcoming tour stops, residencies, and festival appearances on a dark-mode interactive map paired with a searchable, filterable event feed. Rather than manually checking individual artist websites and ticketing platforms, the dashboard consolidates scheduled shows into a single view and keeps itself up to date automatically.

## Key Features

* **Interactive Global Map:** Plots every scheduled show with color-coded artist pins, spiderfied markers for overlapping venues, and dotted tour-route lines when filtering by a single artist.
* **Smart Filtering & Search:** Filter events by artist, date window, or multi-artist festival crossovers, or search instantly by city, venue, or event name.
* **Automated Schedule Updates:** Uses a scheduled GitHub Actions workflow and AI-powered web search to check for newly announced tour dates, geocode new venues, and refresh the live site automatically.
* **Zero-Backend Hosting:** Runs completely as a static site powered by GitHub Pages and a structured `events.json` data feed.

## Repository Structure

* `index.html` — The interactive frontend dashboard, map visualization, and filtering UI.
* `events.json` — The structured dataset containing artist metadata, coordinates, and scheduled tour dates.
* `update_tours.py` — Automated script that checks for new tour announcements, geocodes venues, and updates `events.json`.
* `.github/workflows/update-tours.yml` — Scheduled automation workflow that runs the update script and commits changes to the repository.

## Updating the Roster

To track a new artist or remove an existing one, update the artist list in `update_tours.py` (and optionally assign a custom pin color in `events.json`), then trigger the **Update Tour Radar Schedule** workflow in the **Actions** tab or wait for the next scheduled run.