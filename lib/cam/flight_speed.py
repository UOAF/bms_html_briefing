"""Campaign flight speed reconstructed from OpenCAM data, not live airspeed.

See dev_docs/campaign_speed.md for the reference calculation and its limits.
"""
from __future__ import annotations

from ctypes import c_float
import math

from .opencam.uni_wrappers import FlightUnit


def _f32(value: float) -> float:
    """Keep the simulator's single-precision rounding at arithmetic boundaries."""
    return c_float(value).value


def flight_campaign_speed_knots(flight: FlightUnit, current_time_ms: int | None) -> int | None:
    unit_class = flight.unit_class
    if unit_class is None or unit_class.move_speed < 0:
        return None
    speed = unit_class.move_speed
    if speed and flight.tactic_code >= 7:
        speed = _scheduled_speed_kmh(flight, speed, current_time_ms)
    if speed is None:
        return None
    # Preserve both conversion steps and truncate as the map display does.
    return int(_f32(_f32(speed * _f32(0.9111053)) * _f32(0.592474)))


def _scheduled_speed_kmh(flight: FlightUnit, class_speed: int, current_time_ms: int | None) -> int | None:
    limit = int(_f32(class_speed * _f32(1.5)))
    waypoint_index = flight.current_wp - 1
    if not 0 <= waypoint_index < len(flight.record.waypoints):
        return limit
    if current_time_ms is None:
        return None
    waypoint = flight.record.waypoints[waypoint_index]
    if waypoint.arrive_ms <= current_time_ms:
        return limit

    x, y = flight.campaign_position
    dx, dy = waypoint.x - x, waypoint.y - y
    distance = _f32(math.sqrt(_f32(dx * dx + dy * dy)))
    angle = _f32(math.atan2(dx, dy)) if dx or dy else 0.0
    if angle < 0:
        angle = _f32(angle + _f32(6.2831855))
    angle = _f32(angle * _f32(57.29578))
    while angle >= 45:
        angle = _f32(angle - 45)
    # Campaign movement uses cardinal and diagonal grid steps.
    radians_per_degree = _f32(0.017453292)
    first = _f32(math.sin(_f32(_f32(45 - angle) * radians_per_degree)))
    second = _f32(math.sin(_f32(angle * radians_per_degree)))
    travel = _f32(_f32(first + second) * distance)
    required = int(_f32(_f32(travel * _f32(5091168.5)) / _f32(waypoint.arrive_ms - current_time_ms)))
    required = max(required, limit // 2)
    if required < limit:
        return required
    if distance < 30:
        return int(_f32(limit * _f32(1.3)))
    return limit
