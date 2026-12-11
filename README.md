# Fuel Route Optimizer API

A Django/DRF API that finds cost-optimal fuel purchases along US driving routes.
It makes one OSRM route call on a cold calculation, uses in-memory station data
and a KD-tree, then caches full results for 24 hours.

## Run

Requires Python 3.13 (the pinned Django 6.1.4 supports Python 3.12+).

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
.venv/bin/python manage.py runserver
```

Open `http://127.0.0.1:8000/api/docs/`. Verify locally with:

```bash
.venv/bin/pytest && .venv/bin/ruff check .
```

## API

```bash
curl -X POST http://127.0.0.1:8000/api/v1/route \
  -H 'Content-Type: application/json' \
  -d '{"start":"Dallas, TX","finish":"Seattle, WA","corridor_miles":5}'

curl 'http://127.0.0.1:8000/api/v1/route?start=Dallas%2C%20TX&finish=Chicago%2C%20IL'
```

The API also exposes `GET /api/v1/health`, `/api/schema/`, `/api/docs/`, and
`GET /api/v1/route/{route_id}/map`. Import
`postman/fuel-route.postman_collection.json` for short, cross-country, and
error examples.

## Architecture

```text
request -> DRF validation -> full-result cache -------------------> JSON
              | miss
              v
offline city gazetteer -> OSRM (one call; provider cache) -> route geometry
                                                      |
station CSV -> numpy unit vectors + cKDTree -> corridor candidates
                                                      |
                                     monotonic-stack fuel optimizer
                                                      |
                                    GeoJSON + cached Leaflet map
```

OSRM uses a pooled `requests.Session`, a 10-second timeout, and one retry for
transient failures. Set `ROUTING_PROVIDER=ors` plus `OPENROUTESERVICE_API_KEY`
to use OpenRouteService. There are no committed secrets. The default cache is
local memory; use `DJANGO_CACHE_BACKEND=redis` and `REDIS_URL` for Redis.

## Data pipeline

`data/stations_geocoded.csv` is committed, so routine use needs no rebuild.
Positions are city centroids, not truck-stop entrances. To rebuild using an
equivalent free offline US city gazetteer:

```bash
.venv/bin/python manage.py build_station_index --gazetteer-source /path/to/us_cities.csv
```

The command normalizes whitespace/city aliases, removes non-US rows and exact
duplicates, reduces each OPIS ID to its median price, validates state envelopes,
and caches fallback Nominatim geocodes. Nominatim is used only for city/state
misses, at one request per second with a named User-Agent. The supplied data
produced 8,151 input rows, 620 Canadian rows removed, 26 exact duplicates
removed, 6,614 stations retained, and a 99.82% city match rate. Twelve unmatched
stations were logged and dropped when Nominatim returned 403 in this environment.

## Algorithm and assumptions

The route is resampled at about one-mile intervals. Stations are found with a
unit-sphere `cKDTree`; the corridor expands from the requested radius to 15 and
30 miles only when needed to bridge a fuel-range gap. A selected station's
round-trip offset consumes extra fuel and reduces usable range.

The optimizer is exact for its ordered candidate sequence: buy only enough to
reach the first strictly cheaper reachable station; otherwise fill the tank, or
only buy enough for the destination. A monotonic stack provides next-cheaper
lookups in O(n); property tests compare it with a brute-force DP on random small
instances.

Range is 500 miles and fuel economy is 10 mpg. The vehicle starts with a full
tank whose cost is sunk and excluded. No additional fuel is bought for the
destination. Trips within the initial fuel range have zero required stops and
include `cheapest_option_in_corridor`. `initial_fuel_miles` overrides the start.

Known limits: city-centroid station locations make detours approximate; public
OSRM has no SLA; and coordinate validation uses offline city envelopes rather
than political-boundary geometry.

## Benchmark and live smoke test

```bash
.venv/bin/python scripts/benchmark.py
RUN_LIVE_TESTS=1 .venv/bin/pytest -m live
```

The benchmark clears local cache for five long routes and prints elapsed time,
stop count, and provider-call count. Regular tests never call external services.
