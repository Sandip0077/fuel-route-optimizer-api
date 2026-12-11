"""Read the committed station index once and expose a 3D spatial KD-tree."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "stations_geocoded.csv"


def lat_lon_to_unit_vectors(latitudes: np.ndarray, longitudes: np.ndarray) -> np.ndarray:
    """Convert latitude/longitude degrees to points on the unit sphere."""
    lat_radians = np.radians(latitudes)
    lon_radians = np.radians(longitudes)
    return np.column_stack(
        (
            np.cos(lat_radians) * np.cos(lon_radians),
            np.cos(lat_radians) * np.sin(lon_radians),
            np.sin(lat_radians),
        )
    )


@dataclass(frozen=True, slots=True)
class StationIndex:
    ids: np.ndarray
    names: np.ndarray
    cities: np.ndarray
    states: np.ndarray
    prices: np.ndarray
    latitudes: np.ndarray
    longitudes: np.ndarray
    unit_vectors: np.ndarray
    tree: cKDTree

    @classmethod
    def from_records(cls, records: Iterable[dict[str, str]]) -> StationIndex:
        rows = list(records)
        latitudes = np.array([float(row["lat"]) for row in rows], dtype=np.float64)
        longitudes = np.array([float(row["lon"]) for row in rows], dtype=np.float64)
        unit_vectors = lat_lon_to_unit_vectors(latitudes, longitudes)
        return cls(
            ids=np.array([row["id"] for row in rows], dtype=str),
            names=np.array([row["name"] for row in rows], dtype=str),
            cities=np.array([row["city"] for row in rows], dtype=str),
            states=np.array([row["state"] for row in rows], dtype=str),
            prices=np.array([float(row["price"]) for row in rows], dtype=np.float64),
            latitudes=latitudes,
            longitudes=longitudes,
            unit_vectors=unit_vectors,
            tree=cKDTree(unit_vectors),
        )


@lru_cache(maxsize=1)
def get_station_index() -> StationIndex:
    """Load static station data lazily once per worker, never per request."""
    with DATA_PATH.open(newline="", encoding="utf-8") as source:
        return StationIndex.from_records(csv.DictReader(source))
