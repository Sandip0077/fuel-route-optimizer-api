#!/usr/bin/env python3
"""Time representative uncached route computations against the configured provider."""

from __future__ import annotations

import os
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

ROUTES = [
    ("Los Angeles, CA", "New York, NY"),
    ("Miami, FL", "Seattle, WA"),
    ("Dallas, TX", "Chicago, IL"),
    ("Phoenix, AZ", "Denver, CO"),
    ("Atlanta, GA", "Boston, MA"),
]


def main() -> None:
    from django.core.cache import cache

    from fuel.services.route_service import calculate_route

    for start, finish in ROUTES:
        cache.clear()
        started = time.perf_counter()
        result = calculate_route(
            {"start": start, "finish": finish, "corridor_miles": 5, "initial_fuel_miles": 500}
        )
        elapsed = (time.perf_counter() - started) * 1_000
        print(
            f"{start} -> {finish}: miles={result['distance_miles']:.1f}, compute_ms={elapsed:.1f}, "
            f"stops={result['summary']['number_of_stops']}, "
            f"provider_calls={result['meta']['external_api_calls']}"
        )


if __name__ == "__main__":
    main()
