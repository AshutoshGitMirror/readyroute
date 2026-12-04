# Data Inventory & Provenance

Every hospital row and readiness response in ReadyRoute explicitly labels its provenance (`real`, `simulated`, or `derived`) and `source_ref`.

## 1. Real Data (`provenance = real`)
- **Mumbai Hospital Names & Coordinates (`citypacks/mumbai/hospitals.csv`):** 36 hospitals fetched from the OpenStreetMap Overpass API (`https://maps.mail.ru/osm/tools/overpass/api/interpreter`, retrieved `2026-12-04T15:41:25Z`, bounding box `18.89, 72.77, 19.28, 72.99`), each carrying its `osm:node|way|relation/<id>` reference.
- **Map Base Tiles (when online):** OpenStreetMap raster tiles rendered via MapLibre GL.

## 2. Simulated Data (`provenance = simulated`)
- **Hospital Capabilities, Tiers, & Feed Types (`citypacks/mumbai/hospitals.csv`):** Rule-based synthetic attributes generated from OSM tags; **not clinically verified against BMC or state registries**.
- **Hospital Readiness Telemetry (`simulator/world.py`):** Bounded random walks for ICU/ventilator/ED beds, CT/cath-lab/trauma-team status, specialist shift schedules, and blood stock across Tier A (automated, 3–5m cadence), Tier B (manual, 18–42m cadence), and Tier C (no feed).
- **Corridor Traffic & Monsoon Multipliers (`traffic_profile.yaml`):** Heuristic hourly and monsoon congestion multipliers.
- **Flood Closure Polygons (`closure_zones.geojson`):** 4 chronic BMC waterlogging zones defaulted to `risk` level for demonstration.
- **Tinyville City Pack (`citypacks/tinyville/`):** 100% synthetic 6-hospital city pack (`source_ref: synthetic:tinyville/*`) used for portability verification (`CITY_PACK=tinyville`).
- **Scenario Cases (`eval/`):** Synthetic emergency origins, conditions, and outcomes.

## 3. Derived Data (`provenance = derived`)
- **Rankings, Expected Time-to-Care, P50/P90 ETAs, Confidence Levels, and Reason Summaries:** Deterministically computed from inputs via `backend/matching/engine.py` and `backend/routing/`.
