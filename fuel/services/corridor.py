"""Vectorized KD-tree station search around a driving-route corridor."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from fuel.services.optimizer import Candidate
from fuel.services.routing import EARTH_RADIUS_MILES, haversine_miles
from fuel.services.stations import StationIndex, lat_lon_to_unit_vectors


class CorridorInfeasibleError(ValueError):
    """Raised when available stations cannot bridge the route within vehicle range."""


@dataclass(frozen=True, slots=True)
class CorridorResult:
    candidates: list[Candidate]
    corridor_miles: float
    route_samples: np.ndarray
    route_sample_miles: np.ndarray


def resample_route(
    coordinates: np.ndarray, spacing_miles: float = 1.0
) -> tuple[np.ndarray, np.ndarray]:
    """Resample [lon, lat] geometry at approximately fixed mileage intervals."""
    if len(coordinates) < 2:
        raise ValueError("route geometry must contain at least two coordinates")
    cumulative = np.concatenate(([0.0], np.cumsum(haversine_miles(coordinates))))
    targets = np.arange(0, cumulative[-1], spacing_miles)
    targets = np.append(targets, cumulative[-1])
    longitude = np.interp(targets, cumulative, coordinates[:, 0])
    latitude = np.interp(targets, cumulative, coordinates[:, 1])
    samples = np.column_stack((longitude, latitude))
    return samples, targets


def _radius_to_chord(miles: float) -> float:
    return 2 * np.sin(miles / (2 * EARTH_RADIUS_MILES))


def candidates_in_corridor(
    coordinates: np.ndarray, index: StationIndex, corridor_miles: float
) -> CorridorResult:
    """Find nearby stations without scanning all stations in Python."""
    samples, sample_miles = resample_route(coordinates)
    sample_vectors = lat_lon_to_unit_vectors(samples[:, 1], samples[:, 0])
    nearby = index.tree.query_ball_point(sample_vectors, r=_radius_to_chord(corridor_miles))
    nonempty = [np.asarray(found, dtype=np.intp) for found in nearby if found]
    if not nonempty:
        return CorridorResult([], corridor_miles, samples, sample_miles)
    station_indexes = np.unique(np.concatenate(nonempty))
    sample_tree = cKDTree(sample_vectors)
    chord_distances, nearest_samples = sample_tree.query(index.unit_vectors[station_indexes], k=1)
    offset_miles = 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(chord_distances / 2, 0, 1))
    order = np.argsort(sample_miles[nearest_samples], kind="stable")
    selected = station_indexes[order]
    nearest_samples = nearest_samples[order]
    offset_miles = offset_miles[order]
    candidates = [
        Candidate(
            id=str(index.ids[row]),
            name=str(index.names[row]),
            city=str(index.cities[row]),
            state=str(index.states[row]),
            lat=float(index.latitudes[row]),
            lon=float(index.longitudes[row]),
            route_mile=float(sample_miles[sample]),
            offset_miles=float(offset),
            price=float(index.prices[row]),
        )
        for row, sample, offset in zip(selected, nearest_samples, offset_miles, strict=True)
    ]
    return CorridorResult(candidates, corridor_miles, samples, sample_miles)


def find_feasible_corridor(
    coordinates: np.ndarray,
    index: StationIndex,
    *,
    initial_corridor_miles: float = 5,
    range_miles: float = 500,
) -> CorridorResult:
    """Expand 5→15→30 miles only if the narrower corridor cannot bridge the route."""
    total_miles = float(np.sum(haversine_miles(coordinates)))
    radii = list(dict.fromkeys([initial_corridor_miles, 15.0, 30.0]))
    last: CorridorResult | None = None
    for radius in radii:
        result = candidates_in_corridor(coordinates, index, radius)
        positions = np.array([0.0, *(item.route_mile for item in result.candidates), total_miles])
        if len(positions) == 2 or np.max(np.diff(positions)) <= range_miles:
            return result
        last = result
    assert last is not None
    positions = np.array([0.0, *(item.route_mile for item in last.candidates), total_miles])
    gap_start = int(np.argmax(np.diff(positions)))
    raise CorridorInfeasibleError(
        f"no fuel station can bridge route miles {positions[gap_start]:.0f}"
        f"–{positions[gap_start + 1]:.0f} "
        f"within {range_miles:.0f} miles, even using a {radii[-1]:.0f}-mile corridor"
    )
