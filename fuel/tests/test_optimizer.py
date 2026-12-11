from __future__ import annotations

from functools import lru_cache

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fuel.services.optimizer import Candidate, InfeasibleRouteError, optimize_fuel_stops


def station(mile: float, price: float, offset: float = 0) -> Candidate:
    return Candidate(str(mile), "Test", "Testville", "TX", 32.0, -96.0, mile, offset, price)


def brute_force_cost(candidates: list[Candidate], total: int, fuel: int, capacity: int) -> float:
    """O(n²·range²) discrete DP oracle for zero-detour integer-mile cases."""
    points = candidates + [station(total, 0)]

    @lru_cache
    def solve(index: int, remaining: int) -> float:
        if index == len(points) - 1:
            return 0.0
        distance = int(points[index + 1].route_mile - points[index].route_mile)
        best = float("inf")
        for final_tank in range(remaining, capacity + 1):
            if final_tank < distance:
                continue
            bought = final_tank - remaining
            cost = bought * points[index].price / 10
            best = min(best, cost + solve(index + 1, final_tank - distance))
        return best

    first_distance = int(points[0].route_mile)
    if fuel < first_distance:
        return float("inf")
    return solve(0, fuel - first_distance)


@settings(max_examples=100, deadline=None)
@given(
    distances=st.lists(st.integers(min_value=1, max_value=4), min_size=1, max_size=5),
    prices=st.lists(st.integers(min_value=20, max_value=70), min_size=1, max_size=5),
    initial=st.integers(min_value=0, max_value=8),
)
def test_greedy_matches_bruteforce_dp(
    distances: list[int], prices: list[int], initial: int
) -> None:
    prices = (prices * len(distances))[: len(distances)]
    positions: list[int] = []
    current = 0
    for distance in distances:
        current += distance
        positions.append(current)
    total = current + 1
    candidates = [
        station(position, price) for position, price in zip(positions, prices, strict=True)
    ]
    try:
        result = optimize_fuel_stops(candidates, total, range_miles=8, initial_fuel_miles=initial)
    except InfeasibleRouteError:
        assert brute_force_cost(candidates, total, initial, 8) == float("inf")
    else:
        assert result.total_fuel_cost_usd == pytest.approx(
            brute_force_cost(candidates, total, initial, 8)
        )


@pytest.mark.parametrize("distance", [100, 500])
def test_trip_at_or_below_full_tank_needs_no_stop(distance: int) -> None:
    assert optimize_fuel_stops([], distance).stops == []


def test_station_at_start_and_destination_is_not_needed() -> None:
    result = optimize_fuel_stops([station(0, 9), station(400, 1)], 400, initial_fuel_miles=0)
    assert len(result.stops) == 1
    assert result.stops[0].route_mile == 0
    assert result.stops[0].gallons_purchased == pytest.approx(40)


def test_equal_prices_only_fills_when_needed() -> None:
    result = optimize_fuel_stops([station(300, 3), station(550, 3)], 800)
    assert [stop.route_mile for stop in result.stops] == [300]


def test_infeasible_gap_is_reported() -> None:
    with pytest.raises(InfeasibleRouteError):
        optimize_fuel_stops([], 501)


def test_single_station_and_descending_prices() -> None:
    result = optimize_fuel_stops([station(400, 4), station(700, 3)], 1_000)
    assert [stop.route_mile for stop in result.stops] == [400, 700]
    assert result.stops[0].gallons_purchased == pytest.approx(20)


def test_ascending_prices_fills_then_buys_again_only_when_necessary() -> None:
    result = optimize_fuel_stops([station(400, 2), station(700, 4)], 1_000)
    assert [stop.route_mile for stop in result.stops] == [400, 700]
    assert result.stops[0].gallons_purchased == pytest.approx(40)


def test_detour_is_purchased_and_reduces_usable_range() -> None:
    result = optimize_fuel_stops([station(450, 3, offset=10)], 700)
    assert result.stops[0].gallons_purchased == pytest.approx(22)
