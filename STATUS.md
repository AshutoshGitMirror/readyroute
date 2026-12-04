# ReadyRoute Milestone Status

## M0: Scaffold, Governance, Frozen Acceptance Tests
- **State:** Done and verified
- **Command:** `make test; make verify-frozen && make audit`
- **Output:**
```text
tests/acceptance/test_acceptance.py: 21 failed (all failing on NotImplementedError / HTTP 501 / missing M6-M7 web/dist)
.venv/bin/python scripts/verify_frozen.py
OK   tests/acceptance/reference_scorer.py (253779a1b415...)
OK   tests/acceptance/test_acceptance.py (fc7214bd1254...)
All 2 frozen acceptance test files verified.
.venv/bin/python scripts/audit.py -> AUDIT PASSED (0 issues).
```
- **Known issues:** Docker is not installed on this host; `docker-compose.yml` is provided for standard container environments while local execution uses SQLite+Shapely and in-process store fallbacks (recorded in `STUBS.md`).

## M1: Mumbai City Pack
- **State:** Done and verified
- **Command:** `make seed && make audit`
- **Output:**
```text
Overpass (https://maps.mail.ru/osm/tools/overpass/api/interpreter) returned 1087 raw elements (HTTP 200).
Wrote 36 hospitals to citypacks/mumbai/hospitals.csv and documented provenance in citypacks/mumbai/SOURCES.md.
OK: All checked models and seeded hospital rows have provenance and source_ref.
AUDIT PASSED (0 issues).
```
- **Known issues:** None (36 real Mumbai hospital names/coords from OSM Overpass; capabilities/tiers/ownership/feed_type are rule-based simulated per `SOURCES.md`).

## M2: Simulator and Readiness Store
- **State:** Done and verified
- **Command:** `make sim-check && make audit`
- **Output:**
```text
.venv/bin/python scripts/sim_check.py
SIM_CHECK PASSED: hospitals=36, TierA_median_age=2.0m (n=17), TierB_median_age=11.5m (n=16), TierC_unobserved=3, travel_dry=55.55m, travel_peak=65.87m, travel_monsoon=96.74m, determinism=OK, sqlite_store=OK.
AUDIT PASSED (0 issues).
```
- **Known issues:** None

## M3: Matching Engine
- **State:** Done and verified
- **Command:** `.venv/bin/pytest -v tests/extra/test_matching_unit.py tests/acceptance/test_acceptance.py -k "degraded or test_a1_ or test_a1b_ or test_a2_ or test_a3_ or test_a4_ or test_a5_ or test_a7_ or test_a19_" && make audit`
- **Output:**
```text
10 passed, 12 deselected in 6.49s (test_rank_degraded_when_no_capable_hospital, A1, A1b, A2, A3, A4, A4_property, A5, A7, A19).
AUDIT PASSED (0 issues).
```
- **Known issues:** Full API-level `A8` test runs in M5 after FastAPI endpoints are implemented (pure-engine `degraded=True` behavior verified via `test_rank_degraded_when_no_capable_hospital`).

## M4: Routing and ETA Layer
- **State:** Done and verified
- **Command:** `make routing-check && .venv/bin/pytest -v tests/acceptance/test_acceptance.py -k "test_a9_ or test_a10_" && make sim-check && make audit`
- **Output:**
```text
ROUTING_CHECK PASSED: samples=320, backend=estimated, MAE=8.24m, p90_coverage=80.9%, model_version=mumbai-traffic-0.1.
2 passed, 19 deselected in 8.17s (test_a9_flood_closure, test_a10_time_of_day).
SIM_CHECK PASSED: hospitals=36, TierA_median_age=2.0m (n=17), TierB_median_age=11.5m (n=16), TierC_unobserved=3, travel_dry=33.71m, travel_peak=51.27m, travel_monsoon=75.3m, determinism=OK, sqlite_store=OK.
AUDIT PASSED (0 issues).
```
- **Known issues:** Local OSRM (`http://localhost:5000`) is not running on host without Docker, so router falls back cleanly to `estimated` geometry + Shapely closure avoidance + scikit-learn `ResidualETAModel` (explicitly disclosed in `BackendDisclosure.routing`).

## M5: API, Pre-Alert, Diversion, Privacy, Retention
- **State:** Not started
- **Command:** `pytest tests/acceptance -k "A6 or A11 or A12 or A14 or A15 or A18"`
- **Output:** Pending
- **Known issues:** None yet

## M6: Hospital Dashboard and Dispatcher Console
- **State:** Not started
- **Command:** `npx playwright test tests/e2e/hospital_dispatcher.spec.ts`
- **Output:** Pending
- **Known issues:** None yet

## M7: Crew PWA (Offline) and Family Tracker
- **State:** Not started
- **Command:** `pytest tests/acceptance -k "A13 or A15 or A16"`
- **Output:** Pending
- **Known issues:** None yet

## M8: Scenario Runner, Baselines, Sensitivity
- **State:** Not started
- **Command:** `make scenarios`
- **Output:** Pending
- **Known issues:** None yet

## M9: Docs, Tinyville City Pack, Final Audit
- **State:** Not started
- **Command:** `pytest tests/acceptance -k "A17" && make audit`
- **Output:** Pending
- **Known issues:** None yet

---

## Disputed tests
None.

## What does not work
- Project is at initial scaffold; no application runtime components are implemented yet.
- Docker / PostGIS / local OSRM server binaries are not installed in the current host environment.
