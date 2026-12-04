"""
Transit Network Data Loader & Graph Builder for RouteSure (Mangaluru).

Reuses the existing SureRoute `routes.json` dataset and enriches it with:
- Canonical stop normalization & alias lookup hash map
- Approximate Mangaluru anchor coordinates + corridor interpolation
- Outbound & return demonstration schedules derived from `frequency_minutes`
- Directed transit & walking-transfer graph stored in hash-map adjacency lists

IMPORTANT: Schedule expansions, reverse trips, and interpolated stop coordinates
are clearly tagged as demonstration prototype data, not verified live schedules.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, List, Optional, Tuple


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTES_JSON_PATH = os.path.join(BASE_DIR, "routes.json")
COORDS_JSON_PATH = os.path.join(BASE_DIR, "data", "stop_coordinates.json")

WALK_TRANSFER_MAX_METERS = 750.0
WALK_SPEED_METERS_PER_MIN = 75.0  # ~4.5 km/h city walk
DWELL_MINUTES = 1


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def slugify_stop(name: str) -> str:
    """Convert canonical stop name into a stable stop_id."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return f"stop_{slug}"


def parse_hhmm_to_min(time_str: Optional[str], route_no: str = "") -> Optional[int]:
    """Parse HH:MM string to minutes past midnight, fixing known 12h quirk on Route 45."""
    if not time_str:
        return None
    parts = time_str.strip().split(":")
    if len(parts) < 2:
        return None
    hours = int(parts[0])
    minutes = int(parts[1])
    if route_no == "45" and 1 <= hours <= 4:
        hours += 12
    return hours * 60 + minutes


def format_min_to_hhmm(total_minutes: int) -> str:
    """Format minutes past midnight as HH:MM (24-hour)."""
    wrapped = int(round(total_minutes)) % (24 * 60)
    h, m = divmod(wrapped, 60)
    return f"{h:02d}:{m:02d}"


@dataclass
class StopNode:
    stop_id: str
    name: str
    lat: float
    lng: float
    coord_quality: str  # "anchor" | "interpolated"
    routes_served: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)


@dataclass
class GraphEdge:
    from_stop_id: str
    to_stop_id: str
    edge_type: str  # "bus" | "walk"
    route_id: Optional[str] = None
    route_no: Optional[str] = None
    direction: Optional[str] = None  # "outbound" | "inbound"
    travel_min: int = 0
    distance_km: float = 0.0
    walk_distance_m: int = 0


@dataclass
class TransitNetwork:
    stops_map: Dict[str, StopNode]
    stop_name_index: Dict[str, str]
    routes_map: Dict[str, dict]
    graph_adj: Dict[str, List[GraphEdge]]
    departures_index: Dict[Tuple[str, str, str], List[Tuple[int, str]]]
    trip_stop_times: Dict[str, Dict[str, Tuple[int, int]]]
    trips_meta: Dict[str, dict]


def _interpolate_route_coordinates(
    canonical_stops: List[str],
    anchors: Dict[str, List[float]],
) -> Dict[str, Tuple[float, float, str]]:
    """Fill coordinates for stops using anchors and linear interpolation between anchors."""
    coords: Dict[str, Tuple[float, float, str]] = {}
    anchor_indices = [i for i, name in enumerate(canonical_stops) if name in anchors]

    if not anchor_indices:
        for name in canonical_stops:
            coords[name] = (12.8700, 74.8450, "interpolated")
        return coords

    for i in anchor_indices:
        lat, lng = anchors[canonical_stops[i]]
        coords[canonical_stops[i]] = (float(lat), float(lng), "anchor")

    first_idx = anchor_indices[0]
    for i in range(0, first_idx):
        lat, lng = anchors[canonical_stops[first_idx]]
        coords[canonical_stops[i]] = (float(lat), float(lng), "interpolated")

    last_idx = anchor_indices[-1]
    for i in range(last_idx + 1, len(canonical_stops)):
        lat, lng = anchors[canonical_stops[last_idx]]
        coords[canonical_stops[i]] = (float(lat), float(lng), "interpolated")

    for idx_pos in range(len(anchor_indices) - 1):
        left = anchor_indices[idx_pos]
        right = anchor_indices[idx_pos + 1]
        span = right - left
        if span <= 1:
            continue
        lat1, lng1 = anchors[canonical_stops[left]]
        lat2, lng2 = anchors[canonical_stops[right]]
        for k in range(1, span):
            ratio = k / span
            stop_name = canonical_stops[left + k]
            if stop_name not in coords:
                coords[stop_name] = (
                    round(lat1 + (lat2 - lat1) * ratio, 6),
                    round(lng1 + (lng2 - lng1) * ratio, 6),
                    "interpolated",
                )

    return coords


def _extract_segment_durations(raw_stops: List[dict], route_no: str) -> List[int]:
    """Extract clean positive segment travel durations (in minutes) from raw route stops."""
    arrivals: List[int] = []
    for stop in raw_stops:
        parsed = parse_hhmm_to_min(stop.get("arrival"), route_no)
        if parsed is None:
            parsed = (arrivals[-1] + 4) if arrivals else 420
        if arrivals and parsed <= arrivals[-1]:
            parsed = arrivals[-1] + 4
        arrivals.append(parsed)

    durations: List[int] = []
    for idx in range(len(arrivals) - 1):
        durations.append(max(2, arrivals[idx + 1] - arrivals[idx]))
    return durations


@lru_cache(maxsize=1)
def get_transit_network() -> TransitNetwork:
    """Load routes.json + stop_coordinates.json and build the full A* graph & hash maps."""
    with open(ROUTES_JSON_PATH, "r", encoding="utf-8") as f:
        raw_routes = json.load(f)

    with open(COORDS_JSON_PATH, "r", encoding="utf-8") as f:
        coords_data = json.load(f)

    aliases: Dict[str, str] = coords_data.get("aliases", {})
    anchors: Dict[str, List[float]] = coords_data.get("anchors", {})

    stops_map: Dict[str, StopNode] = {}
    stop_name_index: Dict[str, str] = {}
    routes_map: Dict[str, dict] = {}
    graph_adj: Dict[str, List[GraphEdge]] = {}
    departures_index: Dict[Tuple[str, str, str], List[Tuple[int, str]]] = {}
    trip_stop_times: Dict[str, Dict[str, Tuple[int, int]]] = {}
    trips_meta: Dict[str, dict] = {}

    for raw_route in raw_routes:
        route_no = str(raw_route["route_no"]).strip()
        route_id = f"route_{route_no}"
        frequency = int(raw_route.get("frequency_minutes", 30))
        raw_stops = raw_route.get("stops", [])
        if len(raw_stops) < 2:
            continue

        canonical_names = [aliases.get(s["name"].strip(), s["name"].strip()) for s in raw_stops]
        route_coords = _interpolate_route_coordinates(canonical_names, anchors)
        seg_durations = _extract_segment_durations(raw_stops, route_no)

        route_stop_ids: List[str] = []
        for idx, raw_stop in enumerate(raw_stops):
            raw_name = raw_stop["name"].strip()
            canon_name = canonical_names[idx]
            stop_id = slugify_stop(canon_name)
            lat, lng, quality = route_coords[canon_name]

            if stop_id not in stops_map:
                stops_map[stop_id] = StopNode(
                    stop_id=stop_id,
                    name=canon_name,
                    lat=lat,
                    lng=lng,
                    coord_quality=quality,
                    routes_served=[route_no],
                    aliases=[canon_name],
                )
                graph_adj[stop_id] = []
            else:
                node = stops_map[stop_id]
                if route_no not in node.routes_served:
                    node.routes_served.append(route_no)
                if quality == "anchor" and node.coord_quality != "anchor":
                    node.lat, node.lng, node.coord_quality = lat, lng, "anchor"
                if raw_name not in node.aliases:
                    node.aliases.append(raw_name)

            stop_name_index[canon_name.lower()] = stop_id
            stop_name_index[raw_name.lower()] = stop_id
            stop_name_index[stop_id] = stop_id
            route_stop_ids.append(stop_id)

        routes_map[route_id] = {
            "route_id": route_id,
            "route_no": route_no,
            "bus_id": raw_route.get("bus_id", f"BUS_{route_no}"),
            "source": canonical_names[0],
            "destination": canonical_names[-1],
            "source_stop_id": route_stop_ids[0],
            "destination_stop_id": route_stop_ids[-1],
            "frequency_minutes": frequency,
            "stops": [
                {
                    "stop_id": sid,
                    "stop_name": stops_map[sid].name,
                    "lat": stops_map[sid].lat,
                    "lng": stops_map[sid].lng,
                    "raw_id": raw_stops[i].get("id"),
                    "base_arrival": raw_stops[i].get("arrival"),
                }
                for i, sid in enumerate(route_stop_ids)
            ],
            "total_run_minutes": sum(seg_durations),
        }

        directions = [
            ("outbound", route_stop_ids, seg_durations, f"{canonical_names[0]} → {canonical_names[-1]}"),
            ("inbound", list(reversed(route_stop_ids)), list(reversed(seg_durations)), f"{canonical_names[-1]} → {canonical_names[0]}"),
        ]

        for direction, seq_stops, seq_durations, dir_label in directions:
            for idx in range(len(seq_stops) - 1):
                u = seq_stops[idx]
                v = seq_stops[idx + 1]
                if u == v:
                    continue
                dist_km = haversine_km(stops_map[u].lat, stops_map[u].lng, stops_map[v].lat, stops_map[v].lng)
                graph_adj[u].append(
                    GraphEdge(
                        from_stop_id=u,
                        to_stop_id=v,
                        edge_type="bus",
                        route_id=route_id,
                        route_no=route_no,
                        direction=direction,
                        travel_min=seq_durations[idx],
                        distance_km=round(dist_km, 3),
                    )
                )

            start_min = 360 if direction == "outbound" else 360 + (frequency // 2)
            end_min = 1290
            trip_num = 1
            for origin_dep in range(start_min, end_min + 1, frequency):
                trip_id = f"{route_no}_{direction[:3].upper()}_{trip_num:03d}"
                trip_num += 1
                trips_meta[trip_id] = {
                    "trip_id": trip_id,
                    "route_id": route_id,
                    "route_no": route_no,
                    "direction": direction,
                    "direction_label": dir_label,
                    "frequency_minutes": frequency,
                    "origin_departure": format_min_to_hhmm(origin_dep),
                }
                trip_times: Dict[str, Tuple[int, int]] = {}
                cur_t = origin_dep
                for s_idx, sid in enumerate(seq_stops):
                    arr_t = cur_t
                    dep_t = cur_t + (DWELL_MINUTES if 0 < s_idx < len(seq_stops) - 1 else 0)
                    trip_times[sid] = (arr_t, dep_t)
                    key = (sid, route_id, direction)
                    if key not in departures_index:
                        departures_index[key] = []
                    if s_idx < len(seq_stops) - 1:
                        departures_index[key].append((dep_t, trip_id))
                        cur_t = dep_t + seq_durations[s_idx]
                trip_stop_times[trip_id] = trip_times

    for key in departures_index:
        departures_index[key].sort(key=lambda item: item[0])

    stop_ids = list(stops_map.keys())
    for i in range(len(stop_ids)):
        u = stop_ids[i]
        su = stops_map[u]
        for j in range(i + 1, len(stop_ids)):
            v = stop_ids[j]
            sv = stops_map[v]
            dist_m = haversine_km(su.lat, su.lng, sv.lat, sv.lng) * 1000.0
            if 10.0 <= dist_m <= WALK_TRANSFER_MAX_METERS:
                walk_min = max(2, int(math.ceil(dist_m / WALK_SPEED_METERS_PER_MIN)))
                walk_m = int(round(dist_m))
                graph_adj[u].append(
                    GraphEdge(
                        from_stop_id=u,
                        to_stop_id=v,
                        edge_type="walk",
                        travel_min=walk_min,
                        distance_km=round(dist_m / 1000.0, 3),
                        walk_distance_m=walk_m,
                    )
                )
                graph_adj[v].append(
                    GraphEdge(
                        from_stop_id=v,
                        to_stop_id=u,
                        edge_type="walk",
                        travel_min=walk_min,
                        distance_km=round(dist_m / 1000.0, 3),
                        walk_distance_m=walk_m,
                    )
                )

    return TransitNetwork(
        stops_map=stops_map,
        stop_name_index=stop_name_index,
        routes_map=routes_map,
        graph_adj=graph_adj,
        departures_index=departures_index,
        trip_stop_times=trip_stop_times,
        trips_meta=trips_meta,
    )
