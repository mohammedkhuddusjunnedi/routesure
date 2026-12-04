"""
Explainable Reliability Scoring Engine for RouteSure.

Evaluates candidate bus journeys using transparent, rule-based heuristics:
- Arrival-time buffer relative to the user's required arrival time
- Number of transfers and transfer connection cushion
- Total waiting time and walking distance
- Transparent peak-hour delay assumption (explicitly labelled as demo assumption,
  not statistically validated historical data)
"""

from __future__ import annotations

from typing import Dict, List


def estimate_delay_risk_minutes(
    departure_min: int,
    scheduled_arrival_min: int,
    onboard_minutes: int,
    transfers_count: int,
) -> Dict[str, object]:
    """Estimate transparent prototype delay risk (minutes) from time-of-day and exposure."""
    midpoint = (departure_min + scheduled_arrival_min) // 2
    hour = (midpoint // 60) % 24

    if (8 <= hour < 10) or (17 <= hour < 20):
        period_label = "Peak traffic window"
        base_delay = 4
    elif (7 <= hour < 8) or (10 <= hour < 17):
        period_label = "Regular daytime traffic"
        base_delay = 2
    else:
        period_label = "Off-peak traffic window"
        base_delay = 1

    length_delay = 2 if onboard_minutes >= 45 else (1 if onboard_minutes >= 25 else 0)
    transfer_delay = transfers_count * 1
    assumed_delay = base_delay + length_delay + transfer_delay

    return {
        "assumed_delay_minutes": assumed_delay,
        "period_label": period_label,
        "note": (
            f"Demo assumption: +{assumed_delay} min buffer added for "
            f"{period_label.lower()} and route exposure."
        ),
    }


def score_journey_reliability(
    *,
    required_arrival_min: int,
    scheduled_arrival_min: int,
    departure_min: int,
    onboard_minutes: int,
    waiting_minutes: int,
    min_transfer_wait_min: int | None,
    transfers_count: int,
    walking_distance_m: int,
) -> Dict[str, object]:
    """Compute an explainable reliability tier (High / Medium / Low) and rationale."""
    delay_info = estimate_delay_risk_minutes(
        departure_min=departure_min,
        scheduled_arrival_min=scheduled_arrival_min,
        onboard_minutes=onboard_minutes,
        transfers_count=transfers_count,
    )
    assumed_delay = int(delay_info["assumed_delay_minutes"])
    expected_arrival_min = scheduled_arrival_min + assumed_delay
    arrival_buffer_min = required_arrival_min - expected_arrival_min

    heuristic_points = 100
    factors: List[Dict[str, str]] = []

    if arrival_buffer_min < 0:
        heuristic_points -= 55
        factors.append({
            "label": "Arrival Buffer",
            "status": "risk",
            "detail": f"Expected arrival is {abs(arrival_buffer_min)} min after your target time.",
        })
    elif arrival_buffer_min < 5:
        heuristic_points -= 28
        factors.append({
            "label": "Arrival Buffer",
            "status": "caution",
            "detail": f"Tight {arrival_buffer_min} min buffer before required arrival.",
        })
    elif arrival_buffer_min < 12:
        heuristic_points -= 12
        factors.append({
            "label": "Arrival Buffer",
            "status": "neutral",
            "detail": f"Moderate {arrival_buffer_min} min buffer before required arrival.",
        })
    else:
        factors.append({
            "label": "Arrival Buffer",
            "status": "positive",
            "detail": f"Comfortable {arrival_buffer_min} min cushion before required arrival.",
        })

    if transfers_count == 0:
        factors.append({
            "label": "Transfers",
            "status": "positive",
            "detail": "Direct single-bus journey with no transfer risk.",
        })
    elif transfers_count == 1:
        heuristic_points -= 16
        factors.append({
            "label": "Transfers",
            "status": "neutral",
            "detail": "1 transfer required; connection depends on first leg punctuality.",
        })
    else:
        heuristic_points -= 32
        factors.append({
            "label": "Transfers",
            "status": "risk",
            "detail": f"{transfers_count} transfers required; higher missed-connection risk.",
        })

    if min_transfer_wait_min is not None:
        if min_transfer_wait_min < 4:
            heuristic_points -= 20
            factors.append({
                "label": "Transfer Window",
                "status": "risk",
                "detail": f"Short {min_transfer_wait_min} min layover may be missed if bus runs late.",
            })
        elif min_transfer_wait_min <= 12:
            factors.append({
                "label": "Transfer Window",
                "status": "positive",
                "detail": f"Balanced {min_transfer_wait_min} min connection window.",
            })
        else:
            heuristic_points -= 6
            factors.append({
                "label": "Transfer Window",
                "status": "neutral",
                "detail": f"Long {min_transfer_wait_min} min transfer wait adds total idle time.",
            })

    if waiting_minutes > 20:
        heuristic_points -= 10
        factors.append({
            "label": "Waiting Time",
            "status": "caution",
            "detail": f"{waiting_minutes} min total waiting time across stops.",
        })
    elif waiting_minutes > 10:
        heuristic_points -= 4

    if walking_distance_m > 500:
        heuristic_points -= 6
        factors.append({
            "label": "Walking Link",
            "status": "caution",
            "detail": f"Includes {walking_distance_m} m walking transfer between stops.",
        })
    elif walking_distance_m > 0:
        heuristic_points -= 2
        factors.append({
            "label": "Walking Link",
            "status": "neutral",
            "detail": f"Short {walking_distance_m} m walk between nearby stops.",
        })

    if assumed_delay >= 6:
        heuristic_points -= 8
        factors.append({
            "label": "Delay Risk",
            "status": "caution",
            "detail": str(delay_info["note"]),
        })
    else:
        heuristic_points -= 3
        factors.append({
            "label": "Delay Risk",
            "status": "neutral",
            "detail": str(delay_info["note"]),
        })

    heuristic_points = max(0, min(100, heuristic_points))

    if heuristic_points >= 75 and arrival_buffer_min >= 5:
        tier = "high"
        label = "High Reliability"
    elif heuristic_points >= 48 and arrival_buffer_min >= 0:
        tier = "medium"
        label = "Medium Reliability"
    else:
        tier = "low"
        label = "Low Reliability"

    summary_parts = []
    if transfers_count == 0:
        summary_parts.append("Direct route")
    elif transfers_count == 1:
        summary_parts.append("1-transfer journey")
    else:
        summary_parts.append(f"{transfers_count}-transfer journey")

    if arrival_buffer_min >= 12:
        summary_parts.append(f"with a {arrival_buffer_min}-min arrival buffer")
    elif arrival_buffer_min >= 0:
        summary_parts.append(f"with a {arrival_buffer_min}-min arrival margin")
    else:
        summary_parts.append(f"arriving {abs(arrival_buffer_min)} min past target")

    if min_transfer_wait_min is not None and min_transfer_wait_min < 4:
        summary_parts.append("and a tight connection window")
    elif walking_distance_m > 0:
        summary_parts.append(f"and a {walking_distance_m} m walk")
    else:
        summary_parts.append(f"during {str(delay_info['period_label']).lower()}")

    explanation = " ".join(summary_parts) + "."

    return {
        "tier": tier,
        "label": label,
        "heuristic_score": heuristic_points,
        "assumed_delay_minutes": assumed_delay,
        "expected_arrival_min": expected_arrival_min,
        "arrival_buffer_minutes": arrival_buffer_min,
        "explanation": explanation,
        "factors": factors,
        "disclaimer": "Demo reliability score based on schedule buffer, transfers, waiting time, and illustrative delay assumptions (no live GPS or validated historical statistics).",
    }
