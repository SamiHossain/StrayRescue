# StrayRescue

StrayRescue is a map-based app for reporting and rescuing stray cats in Dhaka. Anyone can drop a
pin where they spotted a cat that needs help, with a short description, photos or videos and an
urgency level. Reported cats appear as round photo pins on a dark map; tapping one opens a story
card with the media, the condition and how long ago it was reported, plus directions to the spot.
Rescuers mark a cat as "in progress" or "rescued", and every open map sees the change instantly.

## Features

- Dark map of Dhaka with a photo pin per reported cat, ring colour by status
  (red: needs help, yellow: in progress, green: rescued) and a faster pulse for high urgency,
  explained by a collapsible map legend
- Story card with a swipeable photo/video carousel, status and urgency badges and live "5m ago" timestamps
- Report form: use your current location or pick a spot on the map, describe the cat, set urgency,
  add media URLs or upload photos and videos (up to 50 MB each). Large photos are resized in the
  browser to at most 1600 px on the long side (JPEG, quality 0.82) before upload
- Start Rescue / Mark as Rescued buttons, and Navigate to Rescue (opens Google Maps directions)
- Live updates over WebSocket: new reports and status changes appear without refreshing
- Search bar: jump to a Dhaka area (Banani, Dhanmondi, Mohammadpur, ...) or filter pins by description
- Pins reload automatically as you pan and zoom the map
- Report as fake / resolved: a button on every story card, with a confirmation step. Once enough
  different people flag a report (3 by default) it disappears from every open map instantly, and
  each browser remembers which reports it has already flagged
- Abuse protection: per-client rate limits on reports, uploads and flags; when a limit is reached
  the app shows how long to wait

## Tech stack

- **Backend:** Python, FastAPI, Uvicorn, SQLAlchemy 2, Pydantic 2
- **Database:** SQLite
- **Frontend:** a single `index.html` with vanilla JavaScript and Leaflet
- **Map tiles:** Esri World Dark Gray Canvas (base map plus a separate label layer).
  Attribution: Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors.
  If the Esri tiles fail to load, the map switches automatically to OpenStreetMap tiles
  (&copy; OpenStreetMap contributors) with a dark filter

## Setup

Run these commands from the `stray_animal_rescue/` folder.

```bash
cd stray_animal_rescue

# 1. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS / Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Upgrade an existing database (safe to run anytime; does nothing on a fresh install)
python migrate_phase1.py

# 4. Start the API on http://127.0.0.1:8080
uvicorn main:app --reload --port 8080
```

In a second terminal, from the same folder, serve the frontend:

```bash
python -m http.server 3000
```

Then open **http://127.0.0.1:3000** in your browser.

Optional: with the API running, load five demo cats with `python demo_seeder.py`.

### Docker

A `Dockerfile` and `docker-compose.yml` for the API are included, but they are untested.

## Configuration

All settings are optional environment variables read by the API:

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./stray_cats.db` | Database location |
| `RATE_LIMIT_REPORTS` | `5/600` | Reports allowed per client per window (count/seconds) |
| `RATE_LIMIT_UPLOADS` | `40/600` | File uploads allowed per client per window |
| `RATE_LIMIT_FLAGS` | `20/600` | Flags allowed per client per window |
| `FLAG_HIDE_THRESHOLD` | `3` | Distinct people who must flag a report before it is hidden |
| `FLAG_SALT` | random per start | Secret used to hash reporter addresses; set it to keep flags tied to people across restarts |

## API overview

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/cats/nearby?lat=&lon=&radius_km=` | Cats within a radius, nearest first |
| `POST` | `/cats/report` | Report a new cat |
| `PATCH` | `/cats/{id}/status` | Change status (`needs_help`, `in_progress`, `rescued`) |
| `POST` | `/cats/{id}/flag` | Flag a report as `fake` or `resolved` |
| `GET` | `/cats/report/allowance` | Whether this client may post another report right now |
| `POST` | `/upload` | Upload a photo or video, returns its URL |
| `GET` | `/health` | Health check |
| `WS` | `/ws/live` | Live feed of new, updated and removed reports |

Interactive API docs are at http://127.0.0.1:8080/docs while the server is running.
