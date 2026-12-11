"""Exact greedy fuel purchasing for an ordered sequence of route stations.

For an on-route station sequence, buying just enough to reach the first strictly
cheaper reachable station is optimal: moving any of that fuel to the cheaper
station cannot increase cost.  If no cheaper station is reachable, every gallon
needed before one is found is cheapest at the current station, so filling the
tank is optimal.  A monotonic stack finds that first cheaper station in O(n).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

EPSILON = 1e-7


class InfeasibleRouteError(ValueError):
    """Raised when no sequence of available stations can cover a route gap."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """A station projected on to the driving route."""

    id: str
    name: str
    city: str
    state: str
    lat: float
    lon: float
    route_mile: float
    offset_miles: float
    price: float

    @property
    def detour_miles(self) -> float:
        return 2 * self.offset_miles


@dataclass(frozen=True, slots=True)
class FuelStop:
    id: str
    name: str
    city: str
    state: str
    lat: float
    lon: float
    route_mile: float
    offset_miles: float
    price_per_gallon: float
    gallons_purchased: float
    cost: float
    fuel_in_tank_on_arrival_gallons: float


@dataclass(frozen=True, slots=True)
class OptimizationResult:
    stops: list[FuelStop]
    total_fuel_cost_usd: float
    total_gallons_purchased: float
    trip_distance_miles: float
    trip_fuel_consumed_gallons: float


def _validate_candidates(candidates: Sequence[Candidate], total_distance: float) -> list[Candidate]:
    ordered = sorted(
        (candidate for candidate in candidates if candidate.route_mile < total_distance - EPSILON),
        key=lambda candidate: (candidate.route_mile, candidate.price),
    )
    previous = 0.0
    for candidate in ordered:
        if candidate.route_mile < -EPSILON or candidate.route_mile + EPSILON < previous:
            raise ValueError("candidate route miles must be within the route and ordered")
        if candidate.price < 0 or candidate.offset_miles < 0:
            raise ValueError("candidate prices and offsets must be non-negative")
        previous = candidate.route_mile
    return ordered


def _next_strictly_cheaper(prices: list[float]) -> list[int | None]:
    """Return each item's first later index with a strictly lower price."""
    result: list[int | None] = [None] * len(prices)
    stack: list[int] = []
    for index in range(len(prices) - 1, -1, -1):
        while stack and prices[stack[-1]] >= prices[index]:
            stack.pop()
        result[index] = stack[-1] if stack else None
        stack.append(index)
    return result


def optimize_fuel_stops(
    candidates: Sequence[Candidate],
    total_distance: float,
    *,
    range_miles: float = 500,
    mpg: float = 10,
    initial_fuel_miles: float = 500,
) -> OptimizationResult:
    """Return the minimum-cost fuel purchases for an ordered station sequence.

    Stations are optional opportunities on the route.  A selected station's
    round-trip corridor offset is consumed immediately after purchase, which
    both charges fuel for the detour and leaves less usable range.  This keeps
    the classic greedy proof intact while accounting for the supplied detour
    penalty.  The initial fuel is sunk and therefore excluded from cost.
    """
    if total_distance < 0 or range_miles <= 0 or mpg <= 0:
        raise ValueError("distance, range, and mpg must be positive")
    if not 0 <= initial_fuel_miles <= range_miles + EPSILON:
        raise ValueError("initial_fuel_miles must be between zero and range_miles")

    stations = _validate_candidates(candidates, total_distance)
    route_miles = [station.route_mile for station in stations] + [total_distance]
    prices = [station.price for station in stations] + [0.0]  # destination terminal node
    next_cheaper = _next_strictly_cheaper(prices)

    tank_miles = initial_fuel_miles
    prior_mile = 0.0
    stops: list[FuelStop] = []
    total_cost = 0.0
    total_gallons = 0.0

    for index, station in enumerate(stations):
        tank_miles -= station.route_mile - prior_mile
        if tank_miles < -EPSILON:
            raise InfeasibleRouteError(
                f"cannot reach station at mile {station.route_mile:.1f}; "
                "available fuel range is exhausted"
            )
        tank_miles = max(tank_miles, 0.0)
        cheaper_index = next_cheaper[index]
        cheaper_distance = (
            route_miles[cheaper_index] - station.route_mile
            if cheaper_index is not None
            else float("inf")
        )
        destination_distance = total_distance - station.route_mile
        detour = station.detour_miles
        if cheaper_index is not None and cheaper_distance + detour <= range_miles + EPSILON:
            desired_before_detour = cheaper_distance + detour
        elif destination_distance + detour <= range_miles + EPSILON:
            desired_before_detour = destination_distance + detour
        else:
            desired_before_detour = range_miles

        purchase_miles = max(0.0, desired_before_detour - tank_miles)
        if purchase_miles > EPSILON:
            gallons = purchase_miles / mpg
            cost = gallons * station.price
            stops.append(
                FuelStop(
                    id=station.id,
                    name=station.name,
                    city=station.city,
                    state=station.state,
                    lat=station.lat,
                    lon=station.lon,
                    route_mile=station.route_mile,
                    offset_miles=station.offset_miles,
                    price_per_gallon=station.price,
                    gallons_purchased=gallons,
                    cost=cost,
                    fuel_in_tank_on_arrival_gallons=tank_miles / mpg,
                )
            )
            tank_miles += purchase_miles - detour
            total_cost += cost
            total_gallons += gallons
        prior_mile = station.route_mile

    tank_miles -= total_distance - prior_mile
    if tank_miles < -EPSILON:
        raise InfeasibleRouteError("no feasible station sequence can reach the destination")
    return OptimizationResult(
        stops=stops,
        total_fuel_cost_usd=total_cost,
        total_gallons_purchased=total_gallons,
        trip_distance_miles=total_distance,
        trip_fuel_consumed_gallons=total_distance / mpg,
    )
