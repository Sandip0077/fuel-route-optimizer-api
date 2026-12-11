"""Offline-first US location lookup and conservative Nominatim fallback."""

from __future__ import annotations

import csv
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import requests

DATA_DIR: Final = Path(__file__).resolve().parents[2] / "data"
GAZETTEER_PATH: Final = DATA_DIR / "us_cities.csv"
GEOCODE_CACHE_PATH: Final = DATA_DIR / "geocode_cache.csv"
US_STATES: Final = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO "
    "MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)


def normalize_city(value: str) -> str:
    """Normalize benign city-name variations shared by source data and user input."""
    value = value.strip().upper()
    value = re.sub(r"\bST\.?\b", "SAINT", value)
    value = re.sub(r"\bMT\.?\b", "MOUNT", value)
    value = re.sub(r"\bFT\.?\b", "FORT", value)
    value = re.sub(r"\bTWP\.?\b", "TOWNSHIP", value)
    return re.sub(r"[^A-Z0-9]+", " ", value).strip()


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    state: str
    lat: float
    lon: float


class Gazetteer:
    """In-memory city/state lookup backed by the committed Census-derived CSV."""

    def __init__(self, path: Path = GAZETTEER_PATH) -> None:
        self.by_key: dict[tuple[str, str], Place] = {}
        if not path.exists():
            return
        with path.open(newline="", encoding="utf-8") as source:
            for row in csv.DictReader(source):
                state = row["state"].strip().upper()
                key = (normalize_city(row["city"]), state)
                # The source is ordered by stable IDs; retain its first centroid.
                self.by_key.setdefault(
                    key,
                    Place(row["city"].strip(), state, float(row["lat"]), float(row["lon"])),
                )

    def resolve(self, city: str, state: str) -> Place | None:
        return self.by_key.get((normalize_city(city), state.strip().upper()))


def read_geocode_cache(path: Path = GEOCODE_CACHE_PATH) -> dict[tuple[str, str], Place]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as source:
        return {
            (row["city_key"], row["state"]): Place(
                row["resolved_name"], row["state"], float(row["lat"]), float(row["lon"])
            )
            for row in csv.DictReader(source)
        }


def append_geocode_cache(place: Place, city_key: str, path: Path = GEOCODE_CACHE_PATH) -> None:
    exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(
            target, fieldnames=["city_key", "state", "resolved_name", "lat", "lon"]
        )
        if not exists:
            writer.writeheader()
        writer.writerow(
            {
                "city_key": city_key,
                "state": place.state,
                "resolved_name": place.name,
                "lat": place.lat,
                "lon": place.lon,
            }
        )


class NominatimGeocoder:
    """Rate-limited, cacheable fallback for missing city/state centroids only."""

    endpoint = "https://nominatim.openstreetmap.org/search"

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = (
            "fuel-route-optimizer-assessment/1.0 (assessment@example.invalid)"
        )
        self._last_request = 0.0

    def resolve(self, city: str, state: str) -> Place | None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < 1.0:
            time.sleep(1.0 - elapsed)
        response = self.session.get(
            self.endpoint,
            params={"city": city, "state": state, "country": "USA", "format": "jsonv2", "limit": 1},
            timeout=10,
        )
        self._last_request = time.monotonic()
        response.raise_for_status()
        matches = response.json()
        if not matches:
            return None
        item = matches[0]
        return Place(city.strip(), state, float(item["lat"]), float(item["lon"]))
