"""
FastAPI API Routes for RouteSure – Mangaluru City Bus Journey Planner.
Supports bus stops, Mangaluru landmarks, arbitrary map coordinates, and Nominatim geocoding.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import backend.firebase_init as firebase_init
from backend.astar_planner import plan_door_to_door_astar
from backend.transit_data import BASE_DIR, get_transit_network, parse_hhmm_to_min

router = APIRouter()
PLACES_JSON_PATH = os.path.join(BASE_DIR, "data", "mangaluru_places.json")


@lru_cache(maxsize=1)
def get_places_catalog() -> List[dict]:
    if not os.path.exists(PLACES_JSON_PATH):
        return []
    with open(PLACES_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f).get("places", [])


class JourneyPlanRequest(BaseModel):
    source: str = Field(..., min_length=1, description="Stop ID, stop name, landmark, or label")
    destination: str = Field(..., min_length=1, description="Stop ID, stop name, landmark, or label")
    required_arrival_time: str = Field(..., pattern=r"^\d{1,2}:\d{2}$")
    source_lat: Optional[float] = None
    source_lng: Optional[float] = None
    dest_lat: Optional[float] = None
    dest_lng: Optional[float] = None


def _geocode_mangaluru(query: str) -> Optional[dict]:
    """Fallback OpenStreetMap Nominatim lookup bounded to Mangaluru."""
    try:
        resp = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "q": f"{query}, Mangaluru, Karnataka, India",
                "format": "json",
                "limit": 1,
                "viewbox": "74.75,13.06,75.04,12.74",
                "bounded": 1,
            },
            headers={"User-Agent": "RouteSure-Mangaluru-Prototype/1.0"},
            timeout=3.5,
        )
        if resp.status_code == 200:
            items = resp.json()
            if items:
                top = items[0]
                return {
                    "stop_id": None,
                    "name": query.strip(),
                    "lat": float(top["lat"]),
                    "lng": float(top["lon"]),
                    "kind": "geocoded",
                }
    except Exception:
        pass
    return None


def _resolve_location(query: str, lat: Optional[float], lng: Optional[float]) -> Optional[dict]:
    """Resolve stop_id, stop name, Mangaluru landmark, map coordinates, or geocoded place."""
    network = get_transit_network()
    cleaned = query.strip()

    if lat is not None and lng is not None:
        return {
            "stop_id": None,
            "name": cleaned or f"Pinned Location ({lat:.4f}, {lng:.4f})",
            "lat": float(lat),
            "lng": float(lng),
            "kind": "map_pin",
        }

    # 1. Exact stop_id or stop name/alias
    if cleaned in network.stops_map:
        s = network.stops_map[cleaned]
        return {"stop_id": s.stop_id, "name": s.name, "lat": s.lat, "lng": s.lng, "kind": "stop"}

    lowered = cleaned.lower()
    if lowered in network.stop_name_index:
        s = network.stops_map[network.stop_name_index[lowered]]
        return {"stop_id": s.stop_id, "name": s.name, "lat": s.lat, "lng": s.lng, "kind": "stop"}

    # 2. Landmark catalog match
    places = get_places_catalog()
    for p in places:
        if p["place_id"] == cleaned or p["name"].lower() == lowered:
            return {"stop_id": None, "name": p["name"], "lat": p["lat"], "lng": p["lng"], "kind": "place"}
        if any(a.lower() == lowered for a in p.get("aliases", [])):
            return {"stop_id": None, "name": p["name"], "lat": p["lat"], "lng": p["lng"], "kind": "place"}

    for p in places:
        if lowered in p["name"].lower() or any(lowered in a.lower() for a in p.get("aliases", [])):
            return {"stop_id": None, "name": p["name"], "lat": p["lat"], "lng": p["lng"], "kind": "place"}

    # 3. Substring bus stop match
    for name_key, stop_id in network.stop_name_index.items():
        if lowered in name_key:
            s = network.stops_map[stop_id]
            return {"stop_id": s.stop_id, "name": s.name, "lat": s.lat, "lng": s.lng, "kind": "stop"}

    # 4. OpenStreetMap Nominatim geocoding within Mangaluru
    return _geocode_mangaluru(cleaned)


@router.get("/api/health")
def api_health():
    network = get_transit_network()
    return {
        "status": "ok",
        "service": "RouteSure Mangaluru City Bus Journey Planner",
        "stops_count": len(network.stops_map),
        "places_count": len(get_places_catalog()),
        "routes_count": len(network.routes_map),
        "firebase_enabled": firebase_init.firebase_enabled,
        "supabase_configured": bool(os.getenv("SUPABASE_URL") and (os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY"))),
    }


@router.get("/api/stops")
def api_list_stops():
    """Return all canonical Mangaluru stops AND popular landmarks for autocomplete."""
    network = get_transit_network()
    stops_list = [
        {
            "stop_id": s.stop_id,
            "name": s.name,
            "lat": s.lat,
            "lng": s.lng,
            "coord_quality": s.coord_quality,
            "routes_served": s.routes_served,
            "aliases": s.aliases,
            "is_hub": len(s.routes_served) >= 2,
            "kind": "stop",
        }
        for s in network.stops_map.values()
    ]
    stops_list.sort(key=lambda item: item["name"])

    places = [
        {
            "place_id": p["place_id"],
            "name": p["name"],
            "category": p["category"],
            "lat": p["lat"],
            "lng": p["lng"],
            "aliases": p.get("aliases", []),
            "kind": "place",
        }
        for p in get_places_catalog()
    ]

    return {
        "stops": stops_list,
        "places": places,
        "dataset_notice": "Demonstration stop & schedule dataset derived from SureRoute routes.json + Mangaluru landmarks.",
    }


@router.get("/api/routes")
def api_list_routes():
    network = get_transit_network()
    routes_list = [
        {
            "route_id": r["route_id"],
            "route_no": r["route_no"],
            "source": r["source"],
            "destination": r["destination"],
            "frequency_minutes": r["frequency_minutes"],
            "total_run_minutes": r["total_run_minutes"],
            "stops_count": len(r["stops"]),
            "stops": r["stops"],
        }
        for r in network.routes_map.values()
    ]
    return {"routes": routes_list}


@router.post("/api/plan-journey")
def api_plan_journey(req: JourneyPlanRequest):
    """Calculate door-to-door A* journeys (Walk / Auto + City Bus) between any two Mangaluru locations."""
    network = get_transit_network()

    src_meta = _resolve_location(req.source, req.source_lat, req.source_lng)
    dst_meta = _resolve_location(req.destination, req.dest_lat, req.dest_lng)

    if not src_meta:
        raise HTTPException(status_code=404, detail=f"Could not find starting location '{req.source}' in Mangaluru. Try a stop, landmark, or click on the map.")
    if not dst_meta:
        raise HTTPException(status_code=404, detail=f"Could not find destination '{req.destination}' in Mangaluru. Try a stop, landmark, or click on the map.")

    if abs(src_meta["lat"] - dst_meta["lat"]) < 0.0004 and abs(src_meta["lng"] - dst_meta["lng"]) < 0.0004:
        raise HTTPException(status_code=400, detail="Starting location and destination are at the same spot.")

    arr_min = parse_hhmm_to_min(req.required_arrival_time)
    if arr_min is None or arr_min < 0 or arr_min >= 24 * 60:
        raise HTTPException(status_code=400, detail="Invalid required_arrival_time. Use HH:MM.")

    return plan_door_to_door_astar(
        network=network,
        source_meta=src_meta,
        dest_meta=dst_meta,
        required_arrival_min=arr_min,
        max_options=5,
    )


@router.get("/api/supabase-config")
def api_supabase_public_config():
    """Return public-only Supabase URL & publishable key (never service_role)."""
    url = os.getenv("SUPABASE_URL", "https://kgvxdzvohunmykxenuvi.supabase.co").strip()
    key = (
        os.getenv("SUPABASE_PUBLISHABLE_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or "sb_publishable_LE0U0ImwSMmTh2CbWtvw4g_IlU35VsH"
    ).strip()
    return {
        "configured": bool(url and key),
        "supabase_url": url,
        "supabase_key": key,
    }


@router.get("/stops")
def get_stops():
    network = get_transit_network()
    stops_data = []
    for route in network.routes_map.values():
        for stop in route["stops"]:
            stops_data.append({
                "stop_id": stop["stop_id"],
                "name": stop["stop_name"],
                "latitude": stop["lat"],
                "longitude": stop["lng"],
                "route_no": route["route_no"],
            })
    return {"stops": stops_data}


@router.get("/routes")
def list_routes():
    routes = firebase_init.get_routes()
    return JSONResponse(content=[
        {"route_id": r["route_id"], "route_no": r["route_no"], "source": r.get("source"), "destination": r["destination"]}
        for r in routes
    ])


@router.get("/stops/{route_id}")
def list_stops(route_id: str):
    stops = firebase_init.get_stops_for_route(route_id)
    return JSONResponse(content=[{"stop_id": s["stop_id"], "stop_name": s["stop_name"]} for s in stops])
