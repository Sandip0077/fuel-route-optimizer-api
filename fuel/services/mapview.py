"""GeoJSON construction, route simplification, and a standalone Leaflet map page."""

from __future__ import annotations

import json
from html import escape
from typing import Any

import numpy as np


def simplify_route(coordinates: np.ndarray, tolerance_miles: float = 0.5) -> np.ndarray:
    """Apply iterative Douglas–Peucker simplification in a local mile projection."""
    if len(coordinates) <= 2:
        return coordinates
    mean_latitude = np.radians(np.mean(coordinates[:, 1]))
    projected = np.column_stack(
        (coordinates[:, 0] * 69.172 * np.cos(mean_latitude), coordinates[:, 1] * 69.093)
    )
    keep = np.zeros(len(coordinates), dtype=bool)
    keep[[0, -1]] = True
    segments = [(0, len(coordinates) - 1)]
    while segments:
        start, end = segments.pop()
        points = projected[start + 1 : end]
        if not len(points):
            continue
        baseline = projected[end] - projected[start]
        baseline_length = np.hypot(*baseline)
        if baseline_length == 0:
            distances = np.hypot(*(points - projected[start]).T)
        else:
            relative = points - projected[start]
            cross_products = baseline[0] * relative[:, 1] - baseline[1] * relative[:, 0]
            distances = np.abs(cross_products) / baseline_length
        relative_index = int(np.argmax(distances))
        if distances[relative_index] > tolerance_miles:
            index = start + 1 + relative_index
            keep[index] = True
            segments.extend(((start, index), (index, end)))
    return coordinates[keep]


def _point(coordinates: list[float], kind: str, **properties: object) -> dict[str, object]:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": coordinates},
        "properties": {"kind": kind, **properties},
    }


def build_geojson(
    coordinates: np.ndarray,
    start: dict[str, object],
    finish: dict[str, object],
    stops: list[dict[str, object]],
) -> dict[str, object]:
    """Build a compact route LineString plus start, finish, and stop features."""
    simplified = simplify_route(coordinates)
    features: list[dict[str, object]] = [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": simplified.tolist()},
            "properties": {"kind": "route"},
        },
        _point([float(start["lon"]), float(start["lat"])], "start", name=start["resolved_name"]),
        _point(
            [float(finish["lon"]), float(finish["lat"])], "finish", name=finish["resolved_name"]
        ),
    ]
    for number, stop in enumerate(stops, start=1):
        features.append(
            _point(
                [float(stop["lon"]), float(stop["lat"])],
                "fuel_stop",
                number=number,
                **stop,
            )
        )
    return {"type": "FeatureCollection", "features": features}


def leaflet_html(route_id: str, geojson: dict[str, Any]) -> str:
    """Render an HTML document whose only dynamic input is safely encoded GeoJSON."""
    payload = json.dumps(geojson, separators=(",", ":")).replace("</", "<\\/")
    title = escape(f"Fuel route {route_id}")
    return "\n".join(
        [
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
            f"<title>{title}</title>",
            "<link rel=\"stylesheet\" href=\"https://unpkg.com/leaflet@1.9.4/dist/leaflet.css\">",
            "<style>html,body,#map{height:100%;margin:0}.fuel-stop{background:#157f3b;color:#fff;",
            "border-radius:50%;text-align:center;padding:4px}</style></head><body>",
            "<div id=\"map\"></div>",
            "<script src=\"https://unpkg.com/leaflet@1.9.4/dist/leaflet.js\"></script>",
            f"<script>const data={payload};const map=L.map('map');",
            "const route=L.geoJSON(data,{style:{color:'#2563eb',weight:5},",
            "pointToLayer:(feature,latlng)=>{const p=feature.properties;",
            "if(p.kind==='fuel_stop')return L.marker(latlng,{icon:L.divIcon({",
            "className:'fuel-stop',html:p.number})});return L.marker(latlng)},",
            "onEachFeature:(feature,layer)=>{const p=feature.properties;",
            "if(p.kind==='fuel_stop')layer.bindPopup(`<b>${p.name}</b><br>",
            "Price: $${p.price_per_gallon}/gal<br>Gallons: ${p.gallons_purchased}<br>",
            "Cost: $${p.cost}`);else if(p.name)layer.bindPopup(p.name)}}).addTo(map);",
            "map.fitBounds(route.getBounds(),{padding:[20,20]});",
            "L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{",
            "attribution:'© OpenStreetMap contributors'}).addTo(map);</script></body></html>",
        ]
    )
