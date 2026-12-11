"""Orchestrate offline location resolution, routing, station search, and caching."""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import numpy as np
from django.core.cache import cache

from fuel.exceptions import UnprocessableEntity
from fuel.services.corridor import CorridorInfeasibleError, find_feasible_corridor
from fuel.services.geocoding import (
    US_STATES,
    Gazetteer,
    NominatimGeocoder,
    append_geocode_cache,
    normalize_city,
    read_geocode_cache,
)
from fuel.services.mapview import build_geojson
from fuel.services.optimizer import InfeasibleRouteError, OptimizationResult, optimize_fuel_stops
from fuel.services.routing import NoRouteError, Route, RoutingError, get_routing_provider
from fuel.services.stations import get_station_index

CACHE_SECONDS = 86_400
COORDINATE_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
CITY_STATE_RE = re.compile(r"^\s*(.+?)\s*,\s*([A-Za-z]{2})\s*$")


@dataclass(frozen=True, slots=True)
class ResolvedLocation:
    query: str
    lat: float
    lon: float
    resolved_name: str


def _cache_key(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode()).hexdigest()
    return f"fuel:{prefix}:{digest}"


def _normal_input(value: str) -> str:
    return " ".join(value.upper().split())


def _is_us_coordinate(lat: float, lon: float) -> bool:
    """Accept coordinates inside a conservative envelope of an offline US state."""
    return any(
        abs(place.lat - lat) <= 1.2 and abs(place.lon - lon) <= 1.2
        for place in Gazetteer().by_key.values()
    )


def resolve_location(query: str) -> tuple[ResolvedLocation, int]:
    """Resolve coordinate input locally, then city/state from gazetteer, then Nominatim once."""
    coordinate = COORDINATE_RE.match(query)
    if coordinate:
        lat, lon = (float(value) for value in coordinate.groups())
        if not _is_us_coordinate(lat, lon):
            raise UnprocessableEntity(
                detail={"location": "coordinates must be within the USA"}, code="non_us_location"
            )
        return ResolvedLocation(query, lat, lon, f"{lat:.6f}, {lon:.6f}"), 0
    city_state = CITY_STATE_RE.match(query)
    if not city_state:
        raise UnprocessableEntity(
            detail={"location": 'use "City, ST" or "lat,lon"'}, code="invalid_location"
        )
    city, state = city_state.groups()
    state = state.upper()
    if state not in US_STATES:
        raise UnprocessableEntity(
            detail={"location": "state must be a US state or DC"}, code="non_us_location"
        )
    gazetteer = Gazetteer()
    place = gazetteer.resolve(city, state)
    if place is None:
        city_key = normalize_city(city)
        place = read_geocode_cache().get((city_key, state))
    calls = 0
    if place is None:
        calls = 1
        try:
            place = NominatimGeocoder().resolve(city, state)
        except Exception as exc:
            raise UnprocessableEntity(
                detail={"location": f"could not resolve {city}, {state}"},
                code="unresolvable_location",
            ) from exc
        if place is not None:
            append_geocode_cache(place, normalize_city(city))
    if place is None:
        raise UnprocessableEntity(
            detail={"location": f"could not resolve {city}, {state}"}, code="unresolvable_location"
        )
    return ResolvedLocation(query, place.lat, place.lon, f"{place.name}, {place.state}"), calls


def _route_from_cache(start: ResolvedLocation, finish: ResolvedLocation) -> tuple[Route, int]:
    identity = f"{start.lat:.4f},{start.lon:.4f}:{finish.lat:.4f},{finish.lon:.4f}"
    key = _cache_key("provider", identity)
    cached = cache.get(key)
    if cached:
        return (
            Route(
                coordinates=np.asarray(cached["coordinates"], dtype=np.float64),
                distance_miles=float(cached["distance_miles"]),
                duration_hours=float(cached["duration_hours"]),
            ),
            0,
        )
    route = get_routing_provider().route((start.lat, start.lon), (finish.lat, finish.lon))
    cache.set(
        key,
        {
            "coordinates": route.coordinates.tolist(),
            "distance_miles": route.distance_miles,
            "duration_hours": route.duration_hours,
        },
        CACHE_SECONDS,
    )
    return route, 1


def _location_json(location: ResolvedLocation) -> dict[str, object]:
    return {
        "query": location.query,
        "lat": round(location.lat, 6),
        "lon": round(location.lon, 6),
        "resolved_name": location.resolved_name,
    }


def _stop_json(stop: Any) -> dict[str, object]:
    return {
        "station_id": stop.id,
        "name": stop.name,
        "city": stop.city,
        "state": stop.state,
        "lat": round(stop.lat, 6),
        "lon": round(stop.lon, 6),
        "route_mile": round(stop.route_mile, 2),
        "offset_miles": round(stop.offset_miles, 2),
        "price_per_gallon": round(stop.price_per_gallon, 3),
        "gallons_purchased": round(stop.gallons_purchased, 3),
        "cost": round(stop.cost, 2),
        "fuel_in_tank_on_arrival_gallons": round(stop.fuel_in_tank_on_arrival_gallons, 3),
    }


def _summary(result: OptimizationResult) -> dict[str, object]:
    average = (
        result.total_fuel_cost_usd / result.total_gallons_purchased
        if result.total_gallons_purchased
        else 0
    )
    return {
        "total_fuel_cost_usd": round(result.total_fuel_cost_usd, 2),
        "total_gallons_purchased": round(result.total_gallons_purchased, 3),
        "trip_fuel_consumed_gallons": round(result.trip_fuel_consumed_gallons, 3),
        "trip_distance_miles": round(result.trip_distance_miles, 2),
        "number_of_stops": len(result.stops),
        "average_price_paid": round(average, 3),
    }


def calculate_route(request_data: dict[str, object]) -> dict[str, object]:
    """Calculate once, cache for a day, and return an API-ready response payload."""
    start_query = str(request_data["start"])
    finish_query = str(request_data["finish"])
    corridor_miles = float(request_data["corridor_miles"])
    initial_fuel_miles = float(request_data["initial_fuel_miles"])
    identity = (
        f"{_normal_input(start_query)}:{_normal_input(finish_query)}:"
        f"{corridor_miles}:{initial_fuel_miles}"
    )
    full_key = _cache_key("result", identity)
    started = perf_counter()
    cached = cache.get(full_key)
    if cached:
        response = copy.deepcopy(cached)
        response["meta"] = {
            "external_api_calls": 0,
            "cache": "hit",
            "compute_ms": round((perf_counter() - started) * 1_000, 2),
        }
        return response

    start, geocode_calls_start = resolve_location(start_query)
    finish, geocode_calls_finish = resolve_location(finish_query)
    try:
        route, routing_calls = _route_from_cache(start, finish)
    except NoRouteError as exc:
        raise UnprocessableEntity(detail={"route": str(exc)}, code="no_route") from exc
    except RoutingError:
        raise
    try:
        corridor = find_feasible_corridor(
            route.coordinates,
            get_station_index(),
            initial_corridor_miles=corridor_miles,
        )
        optimized = optimize_fuel_stops(
            corridor.candidates,
            route.distance_miles,
            initial_fuel_miles=initial_fuel_miles,
        )
    except (CorridorInfeasibleError, InfeasibleRouteError) as exc:
        raise UnprocessableEntity(detail={"route": str(exc)}, code="infeasible_route") from exc

    route_id = hashlib.sha256(identity.encode()).hexdigest()[:16]
    stops = [_stop_json(stop) for stop in optimized.stops]
    response: dict[str, object] = {
        "route_id": route_id,
        "start": _location_json(start),
        "finish": _location_json(finish),
        "distance_miles": round(route.distance_miles, 2),
        "duration_hours": round(route.duration_hours, 2),
        "fuel_stops": stops,
        "summary": _summary(optimized),
        "assumptions": {
            "range_miles": 500,
            "mpg": 10,
            "initial_fuel": (
                "full, cost excluded" if initial_fuel_miles == 500 else initial_fuel_miles
            ),
            "corridor_miles": corridor.corridor_miles,
            "station_location_accuracy": "city-centroid",
        },
        "map": {"map_url": f"/api/v1/route/{route_id}/map"},
        "meta": {
            "external_api_calls": geocode_calls_start + geocode_calls_finish + routing_calls,
            "cache": "miss",
            "compute_ms": round((perf_counter() - started) * 1_000, 2),
        },
    }
    if route.distance_miles <= initial_fuel_miles:
        cheapest = min(corridor.candidates, key=lambda candidate: candidate.price, default=None)
        if cheapest:
            response["cheapest_option_in_corridor"] = {
                "station_id": cheapest.id,
                "name": cheapest.name,
                "city": cheapest.city,
                "state": cheapest.state,
                "price_per_gallon": round(cheapest.price, 3),
                "route_mile": round(cheapest.route_mile, 2),
            }
    response["map"] = {
        "geojson": build_geojson(route.coordinates, response["start"], response["finish"], stops),
        "map_url": f"/api/v1/route/{route_id}/map",
    }
    cache.set(full_key, copy.deepcopy(response), CACHE_SECONDS)
    cache.set(
        f"fuel:route-detail:{route_id}",
        {"response": response, "coordinates": route.coordinates.tolist()},
        CACHE_SECONDS,
    )
    return response
