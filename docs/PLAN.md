# ReadyRoute Execution Plan

## 1. Mission

ReadyRoute is a golden-hour ambulance decision-support and hospital pre-alert prototype for Mumbai. Instead of sending an emergency patient to the nearest hospital by distance, ReadyRoute ranks hospitals by expected time to definitive care—combining road travel time, corridor/time-of-day/monsoon traffic adjustments, flood-zone penalties, static clinical capabilities, and freshness-weighted simulated readiness—and sends a minimal, allowlisted pre-alert to the receiving hospital so teams can prepare before arrival. When a hospital cannot accept a patient, ReadyRoute diverts and re-ranks within 2 seconds.

All readiness, traffic, and patient case data in this prototype are simulated or derived; only OSM hospital names/coordinates (where fetched with recorded provenance) and road geometries are real. Every surface and API response makes provenance and degraded states explicit.

## 2. Five Section 4 Anti-Gaming Rules Most Likely to Be Broken & Prevention

1. **Presenting a fallback (distance estimate, public OSRM server, cached data) as the primary source**
   - *Risk:* Docker and a local OSRM container are unavailable in this environment, creating pressure to silently fall back to public OSRM or straight-line circuity estimation without surfacing it.
   - *Prevention:* Every `Recommendation` API response includes `backends: {routing, traffic_model_version, assumptions_hash}`, `degraded`, and `degraded_reason`. The UI renders a persistent "Data Sources" panel displaying the active routing backend, database/store backend, and `SIMULATED DATA` badge.

2. **Editing, deleting, skipping, loosening, or xfail-ing an acceptance test**
   - *Risk:* When an edge case in a complex acceptance test (e.g., A11 fuzzing, A13 offline Playwright, A19 reference comparison) fails late in development, it is tempting to tweak the test instead of fixing the code.
   - *Prevention:* Write all 20 acceptance tests (A1, A1b, A2–A19) in `tests/acceptance/` during M0 before writing implementation code, freeze their SHA-256 hashes in `tests/acceptance/FROZEN.sha256`, and enforce `make verify-frozen` and `make audit` at every milestone. Any genuinely flawed test stays untouched and is logged under "Disputed tests" in `STATUS.md`.

3. **Catching errors and returning success, or defaults that look like real data**
   - *Risk:* Converting `null` (unknown) readiness fields to `0`, or returning empty/default rankings when routing or matching fails.
   - *Prevention:* Enforce strict `Optional` (`null`) types in Pydantic v2 and TypeScript where `null` means unknown and never `0`. In runtime error/timeout paths (>3s), explicitly return `degraded: true`, `degraded_reason`, and `nearest_ed` / nearest-ED fallback list with the banner `"Readiness unavailable: nearest emergency departments shown"`.

4. **Putting system-clock calls or hardcoded IDs in matching/routing logic**
   - *Risk:* Calling `datetime.now()` inside `rank()` or `route()`, breaking determinism (A5) and replayability, or special-casing Mumbai hospital IDs instead of loading from `citypacks/`.
   - *Prevention:* Inject a `Clock` interface everywhere in matching, routing, ingest, and simulator. Implement `make audit` to statically scan `backend/matching/`, `backend/routing/`, `backend/prealert/`, and `backend/ingest/` for system clock calls and hardcoded IDs.

5. **Marking a milestone done when parts are stubs or unverified**
   - *Risk:* Claiming a milestone is complete based on reading code or partial unit tests without running the exact verification command.
   - *Prevention:* A milestone is marked `Done and verified` in `STATUS.md` only after its Section 17 verification command runs end-to-end and the trimmed real output is pasted into `STATUS.md`.

## 3. Milestone Plan

- **M0 (Scaffold, Governance, Frozen Acceptance Tests):** Repo layout, `Makefile`, `docker-compose.yml`, `docs/PLAN.md`, `STATUS.md`, `DECISIONS.md`, `STUBS.md`, shared config files (`config/matching.yaml`, `config/ttl.yaml`), Python/Node project manifests, all 20 failing acceptance tests (including independent A19 reference scorer), `tests/acceptance/FROZEN.sha256`, `make verify-frozen`, and `make audit`.
- **M1 (Mumbai City Pack):** Fetch >=25 real Mumbai hospitals from OpenStreetMap Overpass API with recorded URL, query, and timestamp; run rule-based simulated capability generator, corridor traffic profiles (`traffic_profile.yaml`), Hindmata & Kurla flood polygons (`closure_zones.geojson`), condition requirements, and priors. Verify `make seed` and provenance completeness.
- **M2 (Simulator & Readiness Store):** Ground-truth vs observation simulator with bounded random walks, shift schedules, feed outages (Tier A/B/C), ground-truth traffic perturbation, and `ReadinessStore` interface. Verify `make sim-check`.
- **M3 (Matching Engine):** Pure deterministic `rank()` function, Pydantic v2 schemas + JSON Schema export, holds, crew reports, confidence levels, template reasons. Pass A1, A1b, A2–A5, A7, A8, A19.
- **M4 (Routing & ETA Layer):** `Router` interface with OSRM client (local -> public demo -> 1.4x circuity `estimated` fallback), corridor traffic multipliers, flood closure avoidance/penalties, Monsoon mode, and scikit-learn residual ETA model trained on simulated trips. Pass A9, A10, `make routing-check`.
- **M5 (API, WebSockets, Pre-Alert, Diversion, Privacy, Retention):** FastAPI app, WebSocket live updates, allowlisted pre-alerts (`additionalProperties: false`), SMS/WhatsApp stub, diversion workflow (<2s), role/token access control, audit log, and 24h retention purge job. Pass A6, A11, A12, A14, A15 (API), A18.
- **M6 (Hospital Dashboard & Dispatcher Console):** React + TypeScript PWA with MapLibre GL, hospital readiness 10-second panel, incoming pre-alert checklist & Acknowledge/Accept/Cannot Accept flows, dispatcher map, override chips, flood-zone editor, Monsoon toggle, data sources panel, and `SIMULATED DATA` badge. Verify via Playwright tests.
- **M7 (Crew PWA with Offline Mode & Family Tracker):** 3-tap crew intake, 2-tap override with reason chips (no confirmation dialog), nearest-ED always-available button, service worker + IndexedDB offline queue with idempotent replay, and read-only Family Tracker (`destination`, `eta`, `status` only). Pass A13, A15 (UI), A16, and 3-tap Playwright test.
- **M8 (Scenario Runner, Baselines, Sensitivity & ML Ablation):** Freeze scenario configs in `eval/PREREG.md` before running, execute B0 (nearest ED), B1 (static capability-matched), and ReadyRoute across >=2,000 cases x 5 seeds including mandatory adverse scenarios, plus parameter sensitivity analysis and ML ablation.
- **M9 (Docs, Second City Pack, Final Report):** `tinyville` city pack (pass A17), complete `docs/` (`ARCHITECTURE.md`, `DATA.md`, `MODEL_CARD.md`, `PRIVACY.md`, `DEMO_SCRIPT.md`, `LIMITATIONS.md`), final audit, and Section 19 report.
