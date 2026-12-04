"""
Optional Firebase Firestore initialization with local JSON dataset fallback.

If `FIREBASE_KEY_JSON` is configured in the environment and `firebase_admin`
is installed, Firestore is initialized. Otherwise, RouteSure runs seamlessly
against the local Mangaluru demonstration dataset (`routes.json` +
`data/stop_coordinates.json`) without requiring external credentials.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

from backend.transit_data import get_transit_network

db = None
firebase_enabled = False

firebase_json = os.getenv("FIREBASE_KEY_JSON")
if firebase_json:
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore

        cred_dict = json.loads(firebase_json)
        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
        db = firestore.client()
        firebase_enabled = True
        print("Firebase Firestore connected.")
    except Exception as exc:
        print(f"Firebase unavailable ({exc}); using local JSON dataset fallback.")
        db = None
        firebase_enabled = False
else:
    print("FIREBASE_KEY_JSON not set; running RouteSure in local JSON dataset mode.")


def get_routes() -> List[dict]:
    """Fetch all routes from Firestore if connected, else from local dataset."""
    if firebase_enabled and db is not None:
        try:
            docs = db.collection("mangaluru_buses").stream()
            routes = []
            for doc in docs:
                data = doc.to_dict() or {}
                routes.append({
                    "route_id": doc.id,
                    "route_no": data.get("route_no"),
                    "destination": data.get("destination"),
                    "source": data.get("source"),
                })
            if routes:
                return routes
        except Exception as exc:
            print(f"Firestore get_routes fallback: {exc}")

    network = get_transit_network()
    return [
        {
            "route_id": r["route_id"],
            "route_no": r["route_no"],
            "source": r["source"],
            "destination": r["destination"],
            "frequency_minutes": r["frequency_minutes"],
        }
        for r in network.routes_map.values()
    ]


def get_stops_for_route(route_id: str) -> List[dict]:
    """Fetch stops under a specific route from Firestore or local dataset."""
    if firebase_enabled and db is not None:
        try:
            stops_ref = db.collection("mangaluru_buses").document(route_id).collection("stops")
            docs = stops_ref.stream()
            stops = []
            for doc in docs:
                data = doc.to_dict() or {}
                stops.append({
                    "stop_id": data.get("id") or doc.id,
                    "stop_name": data.get("name"),
                    "arrival": data.get("arrival"),
                    "departure": data.get("departure"),
                })
            if stops:
                return stops
        except Exception as exc:
            print(f"Firestore get_stops_for_route fallback: {exc}")

    network = get_transit_network()
    route = network.routes_map.get(route_id)
    if not route:
        return []
    return [
        {
            "stop_id": s["stop_id"],
            "stop_name": s["stop_name"],
            "lat": s["lat"],
            "lng": s["lng"],
            "arrival": s["base_arrival"],
        }
        for s in route["stops"]
    ]


def get_stop_across_routes_by_name(stop_name: str) -> List[dict]:
    """Find occurrences of a stop across routes by name."""
    network = get_transit_network()
    target_id: Optional[str] = network.stop_name_index.get(stop_name.strip().lower())
    matches = []
    for route_id, route in network.routes_map.items():
        for stop in route["stops"]:
            if stop["stop_id"] == target_id or stop["stop_name"].lower() == stop_name.strip().lower():
                matches.append({
                    "route_id": route_id,
                    "route_no": route["route_no"],
                    "stop_id": stop["stop_id"],
                    "stop_name": stop["stop_name"],
                    "arrival": stop["base_arrival"],
                })
    return matches
