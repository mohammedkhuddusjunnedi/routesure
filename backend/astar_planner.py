"""
Door-to-Door Multimodal A* Journey Recommendation Engine for RouteSure.

Supports:
- Bus-stop-to-bus-stop journeys via A* Search (Priority Queue + Hash Maps)
- Arbitrary Mangaluru locations (Landmarks, Nominatim Geocoding, Map Clicks, GPS)
  with First-Mile & Last-Mile Walk (<= 650 m) or Auto-Rickshaw (> 650 m) legs
- Step-by-step plain-English journey narrative
"""

from __future__ import annotations

import bisect
import heapq
import math
from typing import Dict, List, Optional, Set, Tuple

from backend.reliability import score_journey_reliability
from backend.transit_data import (
    GraphEdge,
    TransitNetwork,
    format_min_to_hhmm,
    haversine_km,
)

MAX_BUS_SPEED_KM_PER_MIN = 0.75
MIN_CONNECTION_MINUTES = 2
WALK_ACCESS_MAX_METERS = 650.0
MIN_ACCESS_LEG_METERS = 120
WALK_SPEED_M_PER_MIN = 75.0
AUTO_SPEED_KM_PER_MIN = 0.42  # ~25 km/h city auto-rickshaw


def _astar_single_search(
    network: TransitNetwork,
    source_stop_id: str,
    dest_stop_id: str,
    *,
    transfer_penalty: float = 14.0,
    walk_weight: float = 1.6,
    route_penalties: Optional[Dict[str, float]] = None,
    hub_penalties: Optional[Dict[str, float]] = None,
    max_transfers: int = 3,
) -> Tuple[Optional[List[GraphEdge]], int]:
    """Execute A* search from `source_stop_id` to `dest_stop_id` using heapq."""
    route_penalties = route_penalties or {}
    hub_penalties = hub_penalties or {}
    dest_node = network.stops_map[dest_stop_id]

    def heuristic(stop_id: str) -> float:
        node = network.stops_map[stop_id]
        dist_km = haversine_km(node.lat, node.lng, dest_node.lat, dest_node.lng)
        return dist_km / MAX_BUS_SPEED_KM_PER_MIN

    best_g: Dict[Tuple[str, Optional[Tuple[str, str]], int], float] = {}
    came_from: Dict[
        Tuple[str, Optional[Tuple[str, str]], int],
        Tuple[Optional[Tuple[str, Optional[Tuple[str, str]], int]], Optional[GraphEdge]],
    ] = {}

    start_state = (source_stop_id, None, 0)
    best_g[start_state] = 0.0
    came_from[start_state] = (None, None)

    pq: List[Tuple[float, int, float, str, Optional[Tuple[str, str]], int, bool, frozenset]] = []
    counter = 0
    heapq.heappush(
        pq,
        (heuristic(source_stop_id), counter, 0.0, source_stop_id, None, 0, False, frozenset()),
    )

    nodes_explored = 0
    goal_state: Optional[Tuple[str, Optional[Tuple[str, str]], int]] = None

    while pq:
        _, _, g_curr, curr_stop, active_rd, transfers, last_walk, used_routes = heapq.heappop(pq)
        curr_state = (curr_stop, active_rd, transfers)

        if g_curr > best_g.get(curr_state, float("inf")) + 1e-9:
            continue

        nodes_explored += 1
        if curr_stop == dest_stop_id:
            goal_state = curr_state
            break

        for edge in network.graph_adj.get(curr_stop, []):
            next_stop = edge.to_stop_id

            if edge.edge_type == "walk":
                if last_walk:
                    continue
                step_cost = edge.travel_min * walk_weight + (edge.walk_distance_m / 300.0)
                next_rd = active_rd
                next_transfers = transfers
                next_last_walk = True
                next_used_routes = used_routes
            else:
                edge_rd = (edge.route_id, edge.direction)  # type: ignore[assignment]
                route_info = network.routes_map[edge.route_id]  # type: ignore[index]
                freq = float(route_info.get("frequency_minutes", 30))

                if active_rd is None:
                    est_wait = min(10.0, freq * 0.25)
                    step_cost = edge.travel_min + est_wait * 1.1 + route_penalties.get(edge.route_id or "", 0.0)
                    next_transfers = transfers
                    next_used_routes = used_routes | {edge.route_id}
                elif active_rd == edge_rd and not last_walk:
                    step_cost = edge.travel_min
                    next_transfers = transfers
                    next_used_routes = used_routes
                else:
                    if edge.route_id in used_routes:
                        continue
                    next_transfers = transfers + 1
                    if next_transfers > max_transfers:
                        continue
                    est_wait = min(15.0, freq * 0.35)
                    hub_cost = hub_penalties.get(curr_stop, 0.0)
                    r_cost = route_penalties.get(edge.route_id or "", 0.0)
                    step_cost = edge.travel_min + transfer_penalty + (est_wait * 1.3) + hub_cost + r_cost
                    next_used_routes = used_routes | {edge.route_id}

                next_rd = edge_rd
                next_last_walk = False

            new_g = g_curr + step_cost
            next_state = (next_stop, next_rd, next_transfers)
            if new_g + 1e-9 < best_g.get(next_state, float("inf")):
                best_g[next_state] = new_g
                came_from[next_state] = (curr_state, edge)
                counter += 1
                new_f = new_g + heuristic(next_stop)
                heapq.heappush(
                    pq,
                    (new_f, counter, new_g, next_stop, next_rd, next_transfers, next_last_walk, next_used_routes),
                )

    if goal_state is None:
        return None, nodes_explored

    edges: List[GraphEdge] = []
    trace: Optional[Tuple[str, Optional[Tuple[str, str]], int]] = goal_state
    while trace is not None:
        prev_state, edge = came_from[trace]
        if edge is not None:
            edges.append(edge)
        trace = prev_state
    edges.reverse()
    return edges, nodes_explored


def _compress_edges_to_legs(edges: List[GraphEdge]) -> List[dict]:
    legs: List[dict] = []
    for edge in edges:
        if edge.edge_type == "walk":
            legs.append({
                "type": "walk",
                "from_stop_id": edge.from_stop_id,
                "to_stop_id": edge.to_stop_id,
                "travel_min": edge.travel_min,
                "walk_distance_m": edge.walk_distance_m,
                "stop_ids": [edge.from_stop_id, edge.to_stop_id],
            })
        else:
            if (
                legs
                and legs[-1]["type"] == "bus"
                and legs[-1]["route_id"] == edge.route_id
                and legs[-1]["direction"] == edge.direction
            ):
                legs[-1]["to_stop_id"] = edge.to_stop_id
                legs[-1]["stop_ids"].append(edge.to_stop_id)
                legs[-1]["est_travel_min"] += edge.travel_min
                legs[-1]["distance_km"] = round(legs[-1]["distance_km"] + edge.distance_km, 3)
            else:
                legs.append({
                    "type": "bus",
                    "route_id": edge.route_id,
                    "route_no": edge.route_no,
                    "direction": edge.direction,
                    "from_stop_id": edge.from_stop_id,
                    "to_stop_id": edge.to_stop_id,
                    "stop_ids": [edge.from_stop_id, edge.to_stop_id],
                    "est_travel_min": edge.travel_min,
                    "distance_km": edge.distance_km,
                })
    return legs


def _path_signature(legs: List[dict]) -> Tuple:
    return tuple(
        (leg["type"], leg.get("route_id"), leg.get("direction"), leg["from_stop_id"], leg["to_stop_id"])
        for leg in legs
    )


def _schedule_candidate_itineraries(
    network: TransitNetwork,
    legs: List[dict],
    required_arrival_min: int,
    first_mile: Optional[dict] = None,
    last_mile: Optional[dict] = None,
) -> List[dict]:
    """Realize a structural leg sequence against the scheduled timetable + access legs."""
    bus_leg_indices = [idx for idx, leg in enumerate(legs) if leg["type"] == "bus"]
    if not bus_leg_indices:
        return []

    first_bus_idx = bus_leg_indices[0]
    first_bus = legs[first_bus_idx]
    dep_key = (first_bus["from_stop_id"], first_bus["route_id"], first_bus["direction"])
    candidate_deps = network.departures_index.get(dep_key, [])
    if not candidate_deps:
        return []

    first_mile_min = int(first_mile["duration_minutes"]) if first_mile else 0
    last_mile_min = int(last_mile["duration_minutes"]) if last_mile else 0

    feasible_itineraries: List[dict] = []
    late_fallback: Optional[dict] = None
    initial_walk_min = legs[0]["travel_min"] if legs[0]["type"] == "walk" else 0

    for first_dep_min, first_trip_id in candidate_deps:
        curr_time = first_dep_min - initial_walk_min
        scheduled_legs: List[dict] = []
        waiting_minutes = 0
        transfer_waits: List[int] = []
        walking_distance_m = 0
        bus_legs_count = 0
        valid = True

        if first_mile:
            access_start = curr_time - first_mile_min
            scheduled_legs.append({
                **first_mile,
                "departure_min": access_start,
                "arrival_min": curr_time,
            })
            if first_mile["type"] == "walk":
                walking_distance_m += first_mile["walk_distance_m"]

        for idx, leg in enumerate(legs):
            if leg["type"] == "walk":
                w_min = leg["travel_min"]
                walking_distance_m += leg["walk_distance_m"]
                scheduled_legs.append({
                    **leg,
                    "departure_min": curr_time,
                    "arrival_min": curr_time + w_min,
                })
                curr_time += w_min
            else:
                if idx == first_bus_idx:
                    trip_id = first_trip_id
                    board_dep = first_dep_min
                else:
                    min_board = curr_time + MIN_CONNECTION_MINUTES
                    l_key = (leg["from_stop_id"], leg["route_id"], leg["direction"])
                    l_deps = network.departures_index.get(l_key, [])
                    pos = bisect.bisect_left(l_deps, (min_board, ""))
                    if pos >= len(l_deps):
                        valid = False
                        break
                    board_dep, trip_id = l_deps[pos]
                    wait_here = board_dep - curr_time
                    waiting_minutes += wait_here
                    transfer_waits.append(wait_here)

                trip_times = network.trip_stop_times.get(trip_id, {})
                alight_info = trip_times.get(leg["to_stop_id"])
                if not alight_info:
                    valid = False
                    break
                alight_arr = alight_info[0]
                if alight_arr <= board_dep:
                    valid = False
                    break

                bus_legs_count += 1
                scheduled_legs.append({
                    **leg,
                    "trip_id": trip_id,
                    "direction_label": network.trips_meta[trip_id]["direction_label"],
                    "departure_min": board_dep,
                    "arrival_min": alight_arr,
                    "travel_min": alight_arr - board_dep,
                    "stops_count": len(leg["stop_ids"]),
                })
                curr_time = alight_arr

        if not valid:
            continue

        if last_mile:
            # Avoid redundant double-walk at the end when A* already ended on a walk leg
            if scheduled_legs and scheduled_legs[-1]["type"] == "walk" and last_mile["type"] == "walk":
                prev_walk = scheduled_legs[-1]
                prev_dur = prev_walk["arrival_min"] - prev_walk["departure_min"]
                combined_m = prev_walk["walk_distance_m"] + last_mile["walk_distance_m"]
                if combined_m > 900:
                    valid = False
                    continue
                prev_walk["to_stop_id"] = None
                prev_walk["to_name"] = last_mile["to_name"]
                prev_walk["arrival_min"] = curr_time + last_mile_min
                prev_walk["walk_distance_m"] = combined_m
                prev_walk["stop_ids"] = [prev_walk["from_stop_id"], last_mile["path_stops"][-1]]
                prev_walk["merged_last_mile"] = last_mile["path_stops"]
                walking_distance_m += last_mile["walk_distance_m"]
                curr_time += last_mile_min
            else:
                scheduled_legs.append({
                    **last_mile,
                    "departure_min": curr_time,
                    "arrival_min": curr_time + last_mile_min,
                })
                if last_mile["type"] == "walk":
                    walking_distance_m += last_mile["walk_distance_m"]
                curr_time += last_mile_min

        scheduled_arrival_min = curr_time
        transfers_count = max(0, bus_legs_count - 1)
        min_transfer_wait = min(transfer_waits) if transfer_waits else None

        payload = _build_journey_payload(
            network=network,
            scheduled_legs=scheduled_legs,
            required_arrival_min=required_arrival_min,
            waiting_minutes=waiting_minutes,
            min_transfer_wait_min=min_transfer_wait,
            walking_distance_m=walking_distance_m,
            transfers_count=transfers_count,
        )

        if scheduled_arrival_min <= required_arrival_min:
            feasible_itineraries.append(payload)
        elif late_fallback is None:
            late_fallback = payload

    if not feasible_itineraries:
        return [late_fallback] if late_fallback else []

    best_on_time = feasible_itineraries[-1]
    selected = [best_on_time]

    if len(feasible_itineraries) >= 2:
        for earlier in reversed(feasible_itineraries[:-1]):
            if earlier["arrival_buffer_minutes"] >= 12 and (
                best_on_time["arrival_buffer_minutes"] < 12
                or earlier["reliability"]["heuristic_score"] > best_on_time["reliability"]["heuristic_score"] + 5
            ):
                selected.append(earlier)
                break

    return selected


def _build_journey_payload(
    *,
    network: TransitNetwork,
    scheduled_legs: List[dict],
    required_arrival_min: int,
    waiting_minutes: int,
    min_transfer_wait_min: Optional[int],
    walking_distance_m: int,
    transfers_count: int,
) -> dict:
    departure_min = scheduled_legs[0]["departure_min"]
    scheduled_arrival_min = scheduled_legs[-1]["arrival_min"]
    onboard_minutes = sum(
        leg["arrival_min"] - leg["departure_min"]
        for leg in scheduled_legs
        if leg["type"] == "bus"
    )

    reliability = score_journey_reliability(
        required_arrival_min=required_arrival_min,
        scheduled_arrival_min=scheduled_arrival_min,
        departure_min=departure_min,
        onboard_minutes=onboard_minutes,
        waiting_minutes=waiting_minutes,
        min_transfer_wait_min=min_transfer_wait_min,
        transfers_count=transfers_count,
        walking_distance_m=walking_distance_m,
    )

    expected_arrival_min = int(reliability["expected_arrival_min"])
    total_duration_minutes = expected_arrival_min - departure_min

    bus_legs = [leg for leg in scheduled_legs if leg["type"] == "bus"]
    boarding_stop_id = bus_legs[0]["from_stop_id"]
    boarding_point = network.stops_map[boarding_stop_id].name

    transfer_locations: List[dict] = []
    for idx in range(len(bus_legs) - 1):
        alight_sid = bus_legs[idx]["to_stop_id"]
        next_board_sid = bus_legs[idx + 1]["from_stop_id"]
        wait_gap = bus_legs[idx + 1]["departure_min"] - bus_legs[idx]["arrival_min"]
        alight_node = network.stops_map[alight_sid]
        board_node = network.stops_map[next_board_sid]
        transfer_locations.append({
            "stop_id": alight_sid,
            "stop_name": alight_node.name if alight_sid == next_board_sid else f"{alight_node.name} → {board_node.name}",
            "lat": alight_node.lat,
            "lng": alight_node.lng,
            "from_route": bus_legs[idx]["route_no"],
            "to_route": bus_legs[idx + 1]["route_no"],
            "wait_minutes": max(0, wait_gap),
        })

    segments_out: List[dict] = []
    narrative_steps: List[str] = []

    for leg in scheduled_legs:
        if leg.get("is_access_leg"):
            seg = {
                "type": leg["type"],
                "is_access_leg": True,
                "from_stop": leg["from_name"],
                "to_stop": leg["to_name"],
                "departure_time": format_min_to_hhmm(leg["departure_min"]),
                "arrival_time": format_min_to_hhmm(leg["arrival_min"]),
                "duration_minutes": leg["arrival_min"] - leg["departure_min"],
                "walk_distance_m": leg.get("walk_distance_m", 0),
                "distance_km": leg.get("distance_km", 0.0),
                "path_stops": leg["path_stops"],
            }
            segments_out.append(seg)
            if leg["type"] == "walk":
                narrative_steps.append(
                    f"Walk {seg['walk_distance_m']} m (~{seg['duration_minutes']} min) from {seg['from_stop']} to {seg['to_stop']}."
                )
            else:
                narrative_steps.append(
                    f"Take an Auto-Rickshaw {seg['distance_km']} km (~{seg['duration_minutes']} min) from {seg['from_stop']} to {seg['to_stop']}."
                )
            continue

        if leg.get("merged_last_mile"):
            from_name = network.stops_map[leg["from_stop_id"]].name
            to_name = leg["to_name"]
            walk_dur = leg["arrival_min"] - leg["departure_min"]
            coords_path = [
                {
                    "stop_id": leg["from_stop_id"],
                    "name": from_name,
                    "lat": network.stops_map[leg["from_stop_id"]].lat,
                    "lng": network.stops_map[leg["from_stop_id"]].lng,
                },
                leg["merged_last_mile"][-1],
            ]
            segments_out.append({
                "type": "walk",
                "from_stop": from_name,
                "to_stop": to_name,
                "departure_time": format_min_to_hhmm(leg["departure_min"]),
                "arrival_time": format_min_to_hhmm(leg["arrival_min"]),
                "duration_minutes": walk_dur,
                "walk_distance_m": leg["walk_distance_m"],
                "path_stops": coords_path,
            })
            narrative_steps.append(
                f"Walk {leg['walk_distance_m']} m (~{walk_dur} min) from {from_name} to {to_name}."
            )
            continue

        coords_path = [
            {
                "stop_id": sid,
                "name": network.stops_map[sid].name,
                "lat": network.stops_map[sid].lat,
                "lng": network.stops_map[sid].lng,
                "coord_quality": network.stops_map[sid].coord_quality,
            }
            for sid in leg["stop_ids"]
        ]
        from_name = network.stops_map[leg["from_stop_id"]].name
        to_name = network.stops_map[leg["to_stop_id"]].name
        if leg["type"] == "bus":
            dep_str = format_min_to_hhmm(leg["departure_min"])
            arr_str = format_min_to_hhmm(leg["arrival_min"])
            segments_out.append({
                "type": "bus",
                "route_id": leg["route_id"],
                "route_no": leg["route_no"],
                "trip_id": leg["trip_id"],
                "direction_label": leg["direction_label"],
                "from_stop": from_name,
                "to_stop": to_name,
                "from_stop_id": leg["from_stop_id"],
                "to_stop_id": leg["to_stop_id"],
                "departure_time": dep_str,
                "arrival_time": arr_str,
                "duration_minutes": leg["arrival_min"] - leg["departure_min"],
                "stops_count": leg["stops_count"],
                "distance_km": leg["distance_km"],
                "path_stops": coords_path,
            })
            narrative_steps.append(
                f"Take Bus {leg['route_no']} from {from_name} ({dep_str}) to {to_name} ({arr_str})."
            )
        else:
            walk_dur = leg["arrival_min"] - leg["departure_min"]
            is_first_leg = (leg is scheduled_legs[0])
            is_last_leg = (leg is scheduled_legs[-1])
            segments_out.append({
                "type": "walk",
                "from_stop": from_name,
                "to_stop": to_name,
                "from_stop_id": leg["from_stop_id"],
                "to_stop_id": leg["to_stop_id"],
                "departure_time": format_min_to_hhmm(leg["departure_min"]),
                "arrival_time": format_min_to_hhmm(leg["arrival_min"]),
                "duration_minutes": walk_dur,
                "walk_distance_m": leg["walk_distance_m"],
                "path_stops": coords_path,
            })
            if is_last_leg:
                narrative_steps.append(
                    f"Walk {leg['walk_distance_m']} m (~{walk_dur} min) from {from_name} to {to_name}."
                )
            elif is_first_leg:
                narrative_steps.append(
                    f"Walk {leg['walk_distance_m']} m (~{walk_dur} min) from {from_name} to {to_name} to board."
                )
            else:
                narrative_steps.append(
                    f"Walk {leg['walk_distance_m']} m (~{walk_dur} min) from {from_name} to {to_name} to transfer."
                )

    routes_used = [leg["route_no"] for leg in bus_legs]

    return {
        "departure_time": format_min_to_hhmm(departure_min),
        "scheduled_arrival_time": format_min_to_hhmm(scheduled_arrival_min),
        "expected_arrival_time": format_min_to_hhmm(expected_arrival_min),
        "required_arrival_time": format_min_to_hhmm(required_arrival_min),
        "departure_min": departure_min,
        "expected_arrival_min": expected_arrival_min,
        "arrival_buffer_minutes": reliability["arrival_buffer_minutes"],
        "total_duration_minutes": total_duration_minutes,
        "onboard_minutes": onboard_minutes,
        "waiting_time_minutes": waiting_minutes,
        "walking_distance_m": walking_distance_m,
        "transfers_count": transfers_count,
        "boarding_point": boarding_point,
        "transfer_locations": transfer_locations,
        "routes_used": routes_used,
        "reliability": reliability,
        "segments": segments_out,
        "narrative_steps": narrative_steps,
        "is_recommended": False,
        "recommendation_reason": "",
    }


def find_nearest_stops(network: TransitNetwork, lat: float, lng: float, limit: int = 2) -> List[Tuple[str, float]]:
    """Return nearest bus stops [(stop_id, distance_km), ...] sorted by Haversine distance."""
    dists = []
    for sid, node in network.stops_map.items():
        d_km = haversine_km(lat, lng, node.lat, node.lng)
        dists.append((sid, d_km))
    dists.sort(key=lambda item: item[1])
    return dists[:limit]


def _make_access_leg(
    *,
    place_name: str,
    place_lat: float,
    place_lng: float,
    stop_node,
    dist_km: float,
    is_origin: bool,
) -> Optional[dict]:
    """Create a Walk (<= 650 m) or Auto-Rickshaw (> 650 m) access leg if distance >= 70 m."""
    dist_m = int(round(dist_km * 1000.0))
    if dist_m < MIN_ACCESS_LEG_METERS:
        return None

    if dist_m <= WALK_ACCESS_MAX_METERS:
        mode = "walk"
        duration_min = max(2, int(math.ceil(dist_m / WALK_SPEED_M_PER_MIN)))
    else:
        mode = "auto"
        duration_min = max(4, int(math.ceil(dist_km / AUTO_SPEED_KM_PER_MIN)) + 2)

    place_pt = {"name": place_name, "lat": place_lat, "lng": place_lng}
    stop_pt = {"stop_id": stop_node.stop_id, "name": stop_node.name, "lat": stop_node.lat, "lng": stop_node.lng}

    return {
        "type": mode,
        "is_access_leg": True,
        "from_name": place_name if is_origin else stop_node.name,
        "to_name": stop_node.name if is_origin else place_name,
        "duration_minutes": duration_min,
        "walk_distance_m": dist_m if mode == "walk" else 0,
        "distance_km": round(dist_km, 2),
        "path_stops": [place_pt, stop_pt] if is_origin else [stop_pt, place_pt],
    }


def _run_astar_diversified(
    network: TransitNetwork,
    src_stop_id: str,
    dst_stop_id: str,
) -> Tuple[List[List[dict]], int]:
    """Run diversified A* searches between two bus stops."""
    search_profiles = [
        {"transfer_penalty": 16.0, "walk_weight": 3.5},  # Strongly prefer bus-only / no-walk transfers
        {"transfer_penalty": 35.0, "walk_weight": 4.0},  # Direct bus routes first
        {"transfer_penalty": 10.0, "walk_weight": 2.2},  # Allow walk transfer only when faster
    ]

    candidate_leg_sets: List[List[dict]] = []
    seen_signatures: Set[Tuple] = set()
    total_nodes_explored = 0
    route_penalties: Dict[str, float] = {}
    hub_penalties: Dict[str, float] = {}

    for profile in search_profiles:
        edges, explored = _astar_single_search(
            network,
            src_stop_id,
            dst_stop_id,
            transfer_penalty=profile["transfer_penalty"],
            walk_weight=profile["walk_weight"],
        )
        total_nodes_explored += explored
        if edges:
            legs = _compress_edges_to_legs(edges)
            sig = _path_signature(legs)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                candidate_leg_sets.append(legs)

    for idx in range(3):
        if idx < len(candidate_leg_sets):
            for leg in candidate_leg_sets[idx]:
                if leg["type"] == "bus" and leg["route_id"]:
                    route_penalties[leg["route_id"]] = route_penalties.get(leg["route_id"], 0.0) + 18.0
                if leg["from_stop_id"] != src_stop_id:
                    hub_penalties[leg["from_stop_id"]] = hub_penalties.get(leg["from_stop_id"], 0.0) + 12.0

        edges, explored = _astar_single_search(
            network,
            src_stop_id,
            dst_stop_id,
            transfer_penalty=14.0,
            walk_weight=1.5,
            route_penalties=route_penalties,
            hub_penalties=hub_penalties,
        )
        total_nodes_explored += explored
        if edges:
            legs = _compress_edges_to_legs(edges)
            sig = _path_signature(legs)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                candidate_leg_sets.append(legs)

    return candidate_leg_sets, total_nodes_explored


def plan_door_to_door_astar(
    network: TransitNetwork,
    *,
    source_meta: dict,
    dest_meta: dict,
    required_arrival_min: int,
    max_options: int = 5,
) -> dict:
    """
    Plan door-to-door journeys between any two Mangaluru locations (stops, landmarks,
    or arbitrary map coordinates) using A* + Walk/Auto first/last-mile links.
    """
    if source_meta.get("stop_id") and source_meta["stop_id"] in network.stops_map:
        src_candidates = [(source_meta["stop_id"], 0.0)]
    else:
        src_candidates = find_nearest_stops(network, source_meta["lat"], source_meta["lng"], limit=3)

    if dest_meta.get("stop_id") and dest_meta["stop_id"] in network.stops_map:
        dst_candidates = [(dest_meta["stop_id"], 0.0)]
    else:
        dst_candidates = find_nearest_stops(network, dest_meta["lat"], dest_meta["lng"], limit=3)

    all_journeys: List[dict] = []
    seen_timed_keys: Set[Tuple] = set()
    total_nodes_explored = 0
    total_candidate_paths = 0

    for src_sid, src_dist_km in src_candidates:
        for dst_sid, dst_dist_km in dst_candidates:
            if src_sid == dst_sid:
                continue
            first_mile = _make_access_leg(
                place_name=source_meta["name"],
                place_lat=source_meta["lat"],
                place_lng=source_meta["lng"],
                stop_node=network.stops_map[src_sid],
                dist_km=src_dist_km,
                is_origin=True,
            )
            last_mile = _make_access_leg(
                place_name=dest_meta["name"],
                place_lat=dest_meta["lat"],
                place_lng=dest_meta["lng"],
                stop_node=network.stops_map[dst_sid],
                dist_km=dst_dist_km,
                is_origin=False,
            )

            candidate_leg_sets, explored = _run_astar_diversified(network, src_sid, dst_sid)
            total_nodes_explored += explored
            total_candidate_paths += len(candidate_leg_sets)

            for legs in candidate_leg_sets:
                scheduled_list = _schedule_candidate_itineraries(
                    network,
                    legs,
                    required_arrival_min,
                    first_mile=first_mile,
                    last_mile=last_mile,
                )
                for journey in scheduled_list:
                    t_key = (
                        tuple(journey["routes_used"]),
                        journey["boarding_point"],
                        journey["departure_time"],
                    )
                    if t_key not in seen_timed_keys:
                        seen_timed_keys.add(t_key)
                        all_journeys.append(journey)

    def rank_key(j: dict) -> Tuple:
        on_time = 1 if j["arrival_buffer_minutes"] >= 0 else 0
        tier_rank = {"high": 3, "medium": 2, "low": 1}.get(j["reliability"]["tier"], 0)
        low_walk_bucket = j["walking_distance_m"] // 350
        return (
            -on_time,
            -tier_rank,
            j["transfers_count"],
            low_walk_bucket,
            -j["reliability"]["heuristic_score"],
            j["total_duration_minutes"],
            -j["departure_min"],
        )

    all_journeys.sort(key=rank_key)
    top_journeys = all_journeys[:max_options]

    for idx, j in enumerate(top_journeys):
        j["option_id"] = idx + 1
        if idx == 0:
            j["is_recommended"] = True
            if j["transfers_count"] == 0 and j["reliability"]["tier"] == "high":
                j["recommendation_reason"] = "Recommended: Direct bus corridor with high schedule reliability and strong arrival buffer."
            elif j["arrival_buffer_minutes"] >= 0:
                j["recommendation_reason"] = "Recommended: Best balance of arrival reliability, transfer safety, and door-to-door time."
            else:
                j["recommendation_reason"] = "Closest available option to your requested arrival time."

    return {
        "source": source_meta,
        "destination": dest_meta,
        "required_arrival_time": format_min_to_hhmm(required_arrival_min),
        "journeys": top_journeys,
        "search_metadata": {
            "algorithm": "A* Search (Priority Queue via heapq + Hash Map Lookup + First/Last-Mile Access)",
            "nodes_explored": total_nodes_explored,
            "candidate_paths_evaluated": total_candidate_paths,
            "graph_stops_count": len(network.stops_map),
            "graph_edges_count": sum(len(v) for v in network.graph_adj.values()),
            "dataset_mode": "Demonstration Dataset (built from SureRoute routes.json + Mangaluru landmarks)",
            "dynamic_rerouting_supported": False,
        },
    }
