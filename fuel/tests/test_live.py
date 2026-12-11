"""Opt-in smoke test for the public OSRM demo service."""

from __future__ import annotations

import os

import pytest

from fuel.services.routing import OSRMProvider


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("RUN_LIVE_TESTS") != "1", reason="set RUN_LIVE_TESTS=1")
def test_osrm_live_route() -> None:
    route = OSRMProvider().route((32.7767, -96.797), (41.8781, -87.6298))
    assert route.distance_miles > 700
    assert len(route.coordinates) > 2
