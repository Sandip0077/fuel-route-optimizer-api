from __future__ import annotations

import numpy as np
import pytest

from fuel.services.corridor import candidates_in_corridor, resample_route
from fuel.services.routing import decode_polyline6, haversine_miles
from fuel.services.stations import StationIndex


def test_decode_polyline6() -> None:
    decoded = decode_polyline6("??AA")
    assert decoded.tolist() == [[0.0, 0.0], [0.000001, 0.000001]]


def test_haversine_miles() -> None:
    assert haversine_miles(np.array([[0.0, 0.0], [1.0, 0.0]]))[0] == pytest.approx(69.09, abs=0.1)


def test_resample_and_find_nearby_station() -> None:
    index = StationIndex.from_records(
        [
            {
                "id": "near",
                "name": "Near",
                "city": "A",
                "state": "TX",
                "price": "3",
                "lat": "0",
                "lon": "0.5",
            },
            {
                "id": "far",
                "name": "Far",
                "city": "A",
                "state": "TX",
                "price": "3",
                "lat": "4",
                "lon": "0.5",
            },
        ]
    )
    route = np.array([[0.0, 0.0], [1.0, 0.0]])
    samples, distances = resample_route(route, spacing_miles=10)
    assert samples.shape[0] > 2
    assert distances[-1] == pytest.approx(69.09, abs=0.1)
    result = candidates_in_corridor(route, index, corridor_miles=5)
    assert [candidate.id for candidate in result.candidates] == ["near"]
