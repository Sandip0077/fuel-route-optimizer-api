"""Routing provider adapters with pooled HTTP connections and robust errors."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

EARTH_RADIUS_MILES = 3_958.7613


class RoutingError(RuntimeError):
    """A routing provider failed unexpectedly."""


class NoRouteError(RoutingError):
    """The provider could not connect the submitted locations by road."""


@dataclass(frozen=True, slots=True)
class Route:
    coordinates: np.ndarray  # [longitude, latitude]
    distance_miles: float
    duration_hours: float


class RoutingProvider(Protocol):
    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route: ...


def pooled_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=1,
        connect=1,
        read=1,
        status=1,
        allowed_methods=frozenset({"GET"}),
        status_forcelist=(500, 502, 503, 504),
        backoff_factor=0.1,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=16, max_retries=retry)
    session.mount("https://", adapter)
    return session


def decode_polyline6(encoded: str) -> np.ndarray:
    """Decode a Google polyline6 string to an Nx2 longitude/latitude array."""
    values: list[int] = []
    current = [0, 0]
    index = 0
    length = len(encoded)
    while index < length:
        shift = 0
        result = 0
        while True:
            if index >= length:
                raise ValueError("truncated polyline")
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        component = len(values) % 2
        current[component] += ~(result >> 1) if result & 1 else result >> 1
        values.append(current[component])
    if len(values) % 2:
        raise ValueError("polyline must contain latitude/longitude pairs")
    lat_lon = np.asarray(values, dtype=np.float64).reshape(-1, 2) / 1_000_000
    return lat_lon[:, ::-1]


def haversine_miles(points: np.ndarray) -> np.ndarray:
    """Vectorized distances between consecutive [lon, lat] points in miles."""
    if len(points) < 2:
        return np.empty(0, dtype=np.float64)
    lon_lat = np.radians(points)
    deltas = np.diff(lon_lat, axis=0)
    latitude_1 = lon_lat[:-1, 1]
    latitude_2 = lon_lat[1:, 1]
    a = (
        np.sin(deltas[:, 1] / 2) ** 2
        + np.cos(latitude_1) * np.cos(latitude_2) * np.sin(deltas[:, 0] / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


class OSRMProvider:
    """Adapter for the public OSRM route service; exactly one GET per route."""

    base_url = "https://router.project-osrm.org/route/v1/driving"

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or pooled_session()

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route:
        start_lat, start_lon = start
        finish_lat, finish_lon = finish
        url = f"{self.base_url}/{start_lon},{start_lat};{finish_lon},{finish_lat}"
        try:
            response = self.session.get(
                url,
                params={"overview": "full", "geometries": "polyline6", "steps": "false"},
                timeout=10,
            )
        except requests.RequestException as exc:
            raise RoutingError("routing provider is unavailable") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise RoutingError("routing provider returned an invalid response") from exc
        if payload.get("code") == "NoRoute":
            raise NoRouteError("locations cannot be connected by road")
        if response.status_code >= 400 or payload.get("code") != "Ok" or not payload.get("routes"):
            raise RoutingError("routing provider could not calculate this route")
        route = payload["routes"][0]
        return Route(
            coordinates=decode_polyline6(route["geometry"]),
            distance_miles=float(route["distance"]) / 1_609.344,
            duration_hours=float(route["duration"]) / 3_600,
        )


class OpenRouteServiceProvider:
    """Optional ORS adapter enabled with ROUTING_PROVIDER=ors and an API key."""

    base_url = "https://api.openrouteservice.org/v2/directions/driving-car"

    def __init__(self, api_key: str, session: requests.Session | None = None) -> None:
        self.api_key = api_key
        self.session = session or pooled_session()

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route:
        try:
            response = self.session.get(
                self.base_url,
                params={
                    "api_key": self.api_key,
                    "start": f"{start[1]},{start[0]}",
                    "end": f"{finish[1]},{finish[0]}",
                },
                timeout=10,
            )
            response.raise_for_status()
            feature = response.json()["features"][0]
        except (KeyError, IndexError, ValueError, requests.RequestException) as exc:
            raise RoutingError("routing provider could not calculate this route") from exc
        properties = feature["properties"]["summary"]
        return Route(
            coordinates=np.asarray(feature["geometry"]["coordinates"], dtype=np.float64),
            distance_miles=float(properties["distance"]) / 1_609.344,
            duration_hours=float(properties["duration"]) / 3_600,
        )


def get_routing_provider() -> RoutingProvider:
    if os.environ.get("ROUTING_PROVIDER", "osrm").lower() == "ors":
        key = os.environ.get("OPENROUTESERVICE_API_KEY")
        if not key:
            raise RoutingError("OPENROUTESERVICE_API_KEY is required for the ORS provider")
        return OpenRouteServiceProvider(key)
    return OSRMProvider()
