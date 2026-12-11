"""Build the committed, city-centroid fuel station index from the raw OPIS CSV."""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from fuel.services.geocoding import (
    DATA_DIR,
    US_STATES,
    Gazetteer,
    NominatimGeocoder,
    Place,
    append_geocode_cache,
    normalize_city,
    read_geocode_cache,
)

RAW_PATH = DATA_DIR / "fuel-prices-for-be-assessment.csv"
OUTPUT_PATH = DATA_DIR / "stations_geocoded.csv"
GAZETTEER_OUTPUT = DATA_DIR / "us_cities.csv"


def clean_text(value: str) -> str:
    return " ".join(value.split())


def state_bounds(rows: list[dict[str, str]]) -> dict[str, tuple[float, float, float, float]]:
    """Derive conservative state envelopes from the same offline gazetteer."""
    values: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in rows:
        values[row["state"]].append((float(row["lat"]), float(row["lon"])))
    return {
        state: (
            min(lat for lat, _ in points) - 0.75,
            max(lat for lat, _ in points) + 0.75,
            min(lon for _, lon in points) - 0.75,
            max(lon for _, lon in points) + 0.75,
        )
        for state, points in values.items()
    }


def inside_bounds(place: Place, bounds: tuple[float, float, float, float]) -> bool:
    min_lat, max_lat, min_lon, max_lon = bounds
    return min_lat <= place.lat <= max_lat and min_lon <= place.lon <= max_lon


class Command(BaseCommand):
    help = "Clean, geocode, and write data/stations_geocoded.csv."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--gazetteer-source",
            type=Path,
            help="CSV source with CITY, STATE_CODE, LATITUDE, LONGITUDE columns.",
        )
        parser.add_argument(
            "--offline-only", action="store_true", help="Do not call Nominatim for misses."
        )

    def handle(self, *_args: Any, **options: Any) -> None:
        source = options.get("gazetteer_source")
        if source:
            self._import_gazetteer(source)
        if not GAZETTEER_OUTPUT.exists():
            raise CommandError(
                "Offline gazetteer required; pass --gazetteer-source on the first run."
            )

        with RAW_PATH.open(newline="", encoding="utf-8-sig") as raw:
            source_rows = list(csv.DictReader(raw))
        rows_in = len(source_rows)
        us_rows = [row for row in source_rows if row["State"].strip().upper() in US_STATES]
        unique_rows: list[dict[str, str]] = []
        seen_rows: set[tuple[str, ...]] = set()
        for row in us_rows:
            cleaned = {key: clean_text(value) for key, value in row.items()}
            signature = tuple(cleaned.values())
            if signature not in seen_rows:
                unique_rows.append(cleaned)
                seen_rows.add(signature)
        groups: dict[str, list[dict[str, str]]] = defaultdict(list)
        for cleaned in unique_rows:
            groups[cleaned["OPIS Truckstop ID"]].append(cleaned)

        gazetteer_rows = self._gazetteer_rows()
        gazetteer = Gazetteer()
        bounds = state_bounds(gazetteer_rows)
        if not (DATA_DIR / "geocode_cache.csv").exists():
            with (DATA_DIR / "geocode_cache.csv").open("w", newline="", encoding="utf-8") as target:
                csv.DictWriter(
                    target, fieldnames=["city_key", "state", "resolved_name", "lat", "lon"]
                ).writeheader()
        cache = read_geocode_cache()
        fallback = NominatimGeocoder() if not options["offline_only"] else None
        unresolved = 0
        violations = 0
        output: list[dict[str, object]] = []
        for station_id, group in groups.items():
            first = group[0]
            state = first["State"].upper()
            city = first["City"]
            city_key = normalize_city(city)
            place = gazetteer.resolve(city, state) or cache.get((city_key, state))
            if place is None and fallback is not None:
                try:
                    place = fallback.resolve(city, state)
                except Exception as exc:  # Network failures do not corrupt the index.
                    self.stderr.write(f"Nominatim failed for {city}, {state}: {exc}")
                if place:
                    append_geocode_cache(place, city_key)
                    cache[(city_key, state)] = place
            if place is None:
                unresolved += 1
                self.stderr.write(f"Unresolved station city: {city}, {state} ({station_id})")
                continue
            if state not in bounds or not inside_bounds(place, bounds[state]):
                violations += 1
                self.stderr.write(f"Out-of-state coordinates: {city}, {state} ({station_id})")
                continue
            median_price = statistics.median(float(row["Retail Price"]) for row in group)
            output.append(
                {
                    "id": station_id,
                    "name": first["Truckstop Name"],
                    "city": city,
                    "state": state,
                    "price": f"{median_price:.6f}",
                    "lat": f"{place.lat:.6f}",
                    "lon": f"{place.lon:.6f}",
                }
            )
        output.sort(key=lambda item: int(str(item["id"])))
        with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(
                target, fieldnames=["id", "name", "city", "state", "price", "lat", "lon"]
            )
            writer.writeheader()
            writer.writerows(output)
        self.stdout.write(
            self.style.SUCCESS(
                f"rows in={rows_in}; Canadian dropped={rows_in - len(us_rows)}; "
                f"exact duplicates collapsed={len(us_rows) - len(unique_rows)}; "
                f"OPIS price records collapsed={len(unique_rows) - len(groups)}; "
                f"final stations={len(output)}; unresolved={unresolved}; "
                f"coordinate violations={violations}; "
                f"match rate={(len(output) / len(groups) * 100) if groups else 0:.2f}%"
            )
        )

    def _import_gazetteer(self, source: Path) -> None:
        if not source.exists():
            raise CommandError(f"Gazetteer source does not exist: {source}")
        with source.open(newline="", encoding="utf-8-sig") as raw:
            output = [
                {
                    "city": clean_text(row["CITY"]),
                    "state": row["STATE_CODE"].strip().upper(),
                    "lat": row["LATITUDE"].strip(),
                    "lon": row["LONGITUDE"].strip(),
                }
                for row in csv.DictReader(raw)
                if row["STATE_CODE"].strip().upper() in US_STATES
            ]
        with GAZETTEER_OUTPUT.open("w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(target, fieldnames=["city", "state", "lat", "lon"])
            writer.writeheader()
            writer.writerows(output)

    @staticmethod
    def _gazetteer_rows() -> list[dict[str, str]]:
        with GAZETTEER_OUTPUT.open(newline="", encoding="utf-8") as source:
            return list(csv.DictReader(source))
