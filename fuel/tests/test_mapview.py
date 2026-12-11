from __future__ import annotations

import numpy as np
from django.core.cache import cache
from django.test import Client

from fuel.services.mapview import build_geojson, simplify_route


def test_simplify_route_removes_collinear_points() -> None:
    route = np.array([[0.0, 0.0], [0.5, 0.0], [1.0, 0.0]])
    assert simplify_route(route, tolerance_miles=0.1).tolist() == [[0.0, 0.0], [1.0, 0.0]]


def test_geojson_and_cached_map_page() -> None:
    geojson = build_geojson(
        np.array([[-97.0, 32.0], [-96.0, 32.0]]),
        {"lat": 32, "lon": -97, "resolved_name": "Start"},
        {"lat": 32, "lon": -96, "resolved_name": "Finish"},
        [],
    )
    cache.set("fuel:route-detail:example", {"response": {"map": {"geojson": geojson}}})
    response = Client().get("/api/v1/route/example/map")
    assert response.status_code == 200
    assert "leaflet" in response.content.decode().lower()
