# RouteSure – Mangaluru City Bus Journey Planner

**RouteSure** is a reliability-aware Mangaluru city bus journey planner built on the [SureRoute](https://github.com/Manaswini-M24/SureRoute) foundation (FastAPI, Python, HTML/CSS/JS, Leaflet.js + OpenStreetMap, and Mangaluru route data).

> **Scope & Demo Data Notice:** RouteSure focuses strictly on **pre-journey reliability planning** (dynamic rerouting after departure is intentionally out of scope). Bus stops, route corridors, schedules, and coordinates are demonstration prototype data derived from SureRoute's `routes.json` and are not verified live operator schedules.

---

## Core Features

- **Journey Search:** Search starting stop, destination stop (with autocomplete & quick swap), and required arrival time.
- **A* Search Engine (`backend/astar_planner.py`):**
  - Graph representation (`TransitNetwork.graph_adj` adjacency lists) for bus segments and short walking-transfer links (`<= 750 m`).
  - Hash maps (`dict`) for O(1) stop, alias, route, and timetable lookups.
  - Priority queue (`heapq`) expanding states by travel time, waiting time, transfer penalties, walking distance, and Haversine travel-time heuristic.
  - Generates multiple diverse journey options (direct, 1-transfer, multi-transfer, and earlier departure options).
- **Explainable Reliability Scoring (`backend/reliability.py`):**
  - Evaluates arrival-time buffer, number of transfers, layover cushion, waiting time, walking distance, and transparent peak-hour delay assumptions.
  - Displays **High Reliability**, **Medium Reliability**, or **Low Reliability** with a plain-English explanation (no unverified statistical percentage claims).
- **Interactive Map (`static/map.js`):**
  - Reuses Leaflet.js + OpenStreetMap centered on Mangaluru.
  - Plots source, destination, bus stops, transfer hubs, schematic bus legs, and dashed walking links.
- **Local JSON Fallback (`backend/firebase_init.py`):**
  - Runs out-of-the-box without Firebase credentials or external API keys; optionally connects to Firestore if `FIREBASE_KEY_JSON` is configured on the server.

---

## Run Locally (Windows PowerShell / Mac / Linux)

From the project root (`SureRoute-main/`):

### 1. Create & activate a virtual environment (or use existing `.venv`)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(On macOS/Linux: `source .venv/bin/activate`)*

### 2. Start the FastAPI server
```powershell
uvicorn main:app --reload --port 8000
```

### 3. Open in your browser
Visit **[http://localhost:8000](http://localhost:8000)** (or **[http://127.0.0.1:8000](http://127.0.0.1:8000)**).

---

## Project Structure

- `main.py` — FastAPI application entry point & template serving
- `backend/transit_data.py` — Loads `routes.json` + `data/stop_coordinates.json`, builds graph & hash maps
- `backend/astar_planner.py` — A* Search journey recommendation engine (`heapq` + `dict`)
- `backend/reliability.py` — Explainable reliability scoring rubric
- `backend/routes_api.py` — `/api/stops`, `/api/routes`, `/api/plan-journey`, `/api/health`
- `backend/firebase_init.py` — Optional Firestore connector with local JSON fallback
- `templates/index.html` — RouteSure landing page, planner, results, map, How It Works, and About sections
- `static/style.css` — Light lemon/cream (`#FFF3C2`) + orange (`#FFAA00`, `#FF6B00`) theme with Montserrat & Inter fonts
- `static/script.js` — Search autocomplete, API integration, and expandable journey cards
- `static/map.js` — Leaflet + OpenStreetMap interactive schematic map
