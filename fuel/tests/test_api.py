from __future__ import annotations

from unittest.mock import patch

import numpy as np
from django.core.cache import cache
from django.test import Client

from fuel.services.routing import Route


class FakeProvider:
    calls = 0

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route:
        self.__class__.calls += 1
        return Route(np.array([[-97.0, 32.0], [-96.0, 32.0]]), 59.0, 1.0)


def test_route_is_cached_and_does_not_repeat_external_call() -> None:
    cache.clear()
    FakeProvider.calls = 0
    client = Client()
    with patch("fuel.services.route_service.get_routing_provider", return_value=FakeProvider()):
        first = client.post("/api/v1/route", data={"start": "32,-97", "finish": "32,-96"})
        second = client.post("/api/v1/route", data={"start": "32,-97", "finish": "32,-96"})
    assert first.status_code == 200
    assert first.json()["meta"]["external_api_calls"] == 1
    assert second.status_code == 200
    assert second.json()["meta"]["external_api_calls"] == 0
    assert second.json()["meta"]["cache"] == "hit"
    assert FakeProvider.calls == 1
    assert "X-Compute-Time-Ms" in first.headers


def test_invalid_location_is_machine_readable() -> None:
    response = Client().get("/api/v1/route", {"start": "London, UK", "finish": "Dallas, TX"})
    assert response.status_code == 422
    assert response.json()["code"] == "non_us_location"
