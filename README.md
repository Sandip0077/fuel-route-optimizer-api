# Fuel Route Optimizer API

This Django API accepts two US locations, gets a driving route, and returns fuel
stops that minimize fuel-purchase cost from the supplied station prices. It also
returns GeoJSON and a Leaflet map for the calculated route.

## Quick start

```bash
git clone <repository-url> fuel-route-optimizer-api && cd fuel-route-optimizer-api
python3.13 -m venv .venv && .venv/bin/pip install -e '.[dev]'
cp .env.example .env
.venv/bin/python manage.py runserver
curl -X POST http://127.0.0.1:8000/api/v1/route -H 'Content-Type: application/json' -d '{"start":"Dallas, TX","finish":"Chicago, IL"}'
```

`ROUTING_PROVIDER=osrm` is the default. Set `ROUTING_PROVIDER=ors` and
`OPENROUTESERVICE_API_KEY` in `.env` to use OpenRouteService instead.

## Request and response

`POST /api/v1/route` accepts JSON; `GET /api/v1/route?start=...&finish=...`
accepts the same fields as query parameters. This is a trimmed, real response
for Dallas to Chicago:

```json
{
  "route_id": "abb482f82339a362",
  "distance_miles": 914.37,
  "duration_hours": 17.17,
  "fuel_stops": [{
    "station_id": "64106", "name": "RAPID ROBERTS #122",
    "city": "Joplin", "state": "MO", "route_mile": 334.0,
    "price_per_gallon": 2.899, "gallons_purchased": 33.4, "cost": 96.83
  }],
  "summary": {
    "total_fuel_cost_usd": 143.97,
    "total_gallons_purchased": 48.9,
    "number_of_stops": 17,
    "average_price_paid": 2.944
  },
  "meta": {"external_api_calls": 1, "cache": "miss", "compute_ms": 1005.81}
}
```

Input errors are JSON with a machine-readable `code`. A full result is cached
for 24 hours. A repeat request returns `external_api_calls: 0`.

## Map

Take `route_id` from the route response and open:

```text
http://127.0.0.1:8000/api/v1/route/abb482f82339a362/map
```

The page draws the simplified route, start/finish markers, and numbered fuel
stops. It uses Leaflet and OpenStreetMap tiles.

## How it works

```text
input -> resolve location -> one routing call -> corridor search -> optimizer -> response
                            |                    |
                         route cache          station KD-tree
```

- City/state input resolves from the committed offline city gazetteer. Nominatim
  is used only for misses and persisted in `data/geocode_cache.csv`.
- Stations load once per worker into NumPy arrays and a 3D `cKDTree`; requests do
  not query a database or reread the CSV.
- The routing response and full API response are cached for 24 hours. A cold,
  ordinary city-to-city request makes one routing call.
- Route points are resampled at roughly one-mile spacing. The station corridor
  widens from its requested width to 15 then 30 miles only when required.
- The optimizer buys enough to reach the first cheaper reachable station, or
  fills when none exists. Property tests compare it with a brute-force DP.

## Data cleaning

The input CSV has no coordinates, contains Canadian rows, duplicate rows, price
variants for one OPIS ID, and padded strings. `build_station_index` normalizes
text, drops non-US rows, removes exact duplicates, uses the median price per
OPIS ID, and geocodes each station at the city/state level. Its recorded build
result was 8,151 input rows, 620 Canadian rows removed, 26 exact duplicates
removed, 6,614 stations retained, and a 99.82% offline city match rate.

`data/us_cities.csv` is retained because it is the runtime offline gazetteer for
city/state requests. `data/stations_geocoded.csv` is the generated station index.

## Assumptions

- Range is 500 miles; fuel economy is 10 mpg.
- The vehicle starts with a full tank. Its starting cost is excluded.
- Station coordinates are city centroids, so detours are estimates.
- The default corridor is 5 miles and can widen to 15 or 30 miles.

## Performance

`python scripts/benchmark.py` was run against the public OSRM server on this
machine. Times include the external routing call and the local calculation.

| Route | Miles | Stops | Compute ms | External calls |
| --- | ---: | ---: | ---: | ---: |
| Los Angeles to New York | 2801.0 | 47 | 1996.5 | 1 |
| Miami to Seattle | 3302.3 | 48 | 1893.4 | 1 |
| Dallas to Chicago | 914.4 | 17 | 1006.5 | 1 |
| Phoenix to Denver | 824.8 | 18 | 1005.9 | 1 |
| Atlanta to Boston | 1070.7 | 25 | 1027.3 | 1 |

## Tests

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest -q
.venv/bin/vulture . --min-confidence 80 --exclude .venv
.venv/bin/deptry .
```

Tests cover request validation and caching, routing geometry, KD-tree corridor
selection, GeoJSON/map output, optimizer edge cases, and the optimizer property
test. The live OSRM test is opt-in: `RUN_LIVE_TESTS=1 .venv/bin/pytest -m live`.

## Limitations and next steps

City-centroid locations can differ materially from a station entrance. The
public OSRM endpoint has no SLA. Production deployment should use a supported
routing provider, Redis, monitoring, and a geocoder dataset with station-level
coordinates.

## Layout

```text
config/                       Django settings and root URLs
data/                         raw prices, generated station index, offline city gazetteer
fuel/services/                routing, geocoding, corridor, optimizer, map code
fuel/management/commands/     station-index build command
fuel/tests/                   unit, API, property, and opt-in live tests
fuel/views.py                 HTTP endpoints
postman/                      saved API requests
scripts/benchmark.py          five-route benchmark
.env.example                  environment variables
pyproject.toml                dependencies and tool configuration
```
