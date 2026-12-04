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
- **State:** Done and verified
- **Command:** `.venv/bin/pytest -v tests/acceptance/test_acceptance.py -k "not test_a13_ and not test_a16_ and not test_a17_" && make audit`
- **Output:**
```text
collected 21 items / 3 deselected / 18 selected
tests/acceptance/test_acceptance.py::test_a1_capability_beats_proximity PASSED [  5%]
tests/acceptance/test_acceptance.py::test_a1b_worked_example PASSED      [ 11%]
tests/acceptance/test_acceptance.py::test_a2_fresh_zero_rejects PASSED   [ 16%]
tests/acceptance/test_acceptance.py::test_a3_unknown_is_not_zero PASSED  [ 22%]
tests/acceptance/test_acceptance.py::test_a4_staleness_decay PASSED      [ 27%]
tests/acceptance/test_acceptance.py::test_a4_staleness_decay_property PASSED [ 33%]
tests/acceptance/test_acceptance.py::test_a5_determinism PASSED          [ 38%]
tests/acceptance/test_acceptance.py::test_a6_diversion PASSED            [ 44%]
tests/acceptance/test_acceptance.py::test_a7_soft_hold PASSED            [ 50%]
tests/acceptance/test_acceptance.py::test_a8_no_capable_hospital PASSED  [ 55%]
tests/acceptance/test_acceptance.py::test_a9_flood_closure PASSED        [ 61%]
tests/acceptance/test_acceptance.py::test_a10_time_of_day PASSED         [ 66%]
tests/acceptance/test_acceptance.py::test_a11_privacy_allowlist_and_fuzz PASSED [ 72%]
tests/acceptance/test_acceptance.py::test_a12_access_control PASSED      [ 77%]
tests/acceptance/test_acceptance.py::test_a14_never_blocking PASSED      [ 83%]
tests/acceptance/test_acceptance.py::test_a15_override PASSED            [ 88%]
tests/acceptance/test_acceptance.py::test_a18_retention_purge PASSED     [ 94%]
tests/acceptance/test_acceptance.py::test_a19_reference_implementation PASSED [100%]
================= 18 passed, 3 deselected, 1 warning in 17.24s =================
AUDIT PASSED (0 issues).
```
- **Known issues:** Pre-alert SMS/WhatsApp delivery uses `ConsoleSMSWhatsAppStubNotifier` (`STUBS.md`); OSRM local binary unavailable so `HybridRouter` falls back to `estimated` geometry + Shapely detours + `ResidualETAModel`.

## M6: Hospital Dashboard and Dispatcher Console
- **State:** Done and verified
- **Command:** `TMPDIR=/tmp ./web/node_modules/.bin/playwright test tests/e2e/hospital_dispatcher.spec.ts && make audit`
- **Output:**
```text
Running 1 test using 1 worker

[WebServer] INFO:     127.0.0.1:38184 - "WebSocket /ws/dispatcher" [accepted]
[WebServer] INFO:     127.0.0.1:37674 - "WebSocket /ws/hospital/MUM_001" [accepted]
[WebServer] INFO:     127.0.0.1:37682 - "WebSocket /ws/hospital/MUM_003" [accepted]
  ✓  1 tests/e2e/hospital_dispatcher.spec.ts:3:1 › M6: Hospital Dashboard readiness + pre-alert + diversion and Dispatcher Console map + monsoon + closure + override (11.3s)

  1 passed (23.6s)
AUDIT PASSED (0 issues).
```
- **Known issues:** Requires `TMPDIR=/tmp` when running Chromium inside sandboxes with long default `$TMPDIR` paths (Unix socket length limit); MapLibre uses OSM raster tiles when online and falls back gracefully without crashing when offline.

## M7: Crew PWA (Offline) and Family Tracker
- **State:** Done and verified
- **Command:** `TMPDIR=/tmp .venv/bin/pytest -v tests/acceptance/test_acceptance.py -k "test_a13_ or test_a15_ or test_a16_" && TMPDIR=/tmp ./web/node_modules/.bin/playwright test tests/e2e/crew_family.spec.ts tests/e2e/hospital_dispatcher.spec.ts && make audit`
- **Output:**
```text
tests/acceptance/test_acceptance.py::test_a13_offline PASSED             [ 33%]
tests/acceptance/test_acceptance.py::test_a15_override PASSED            [ 66%]
tests/acceptance/test_acceptance.py::test_a16_provenance_labels PASSED   [100%]
================= 3 passed, 18 deselected, 1 warning in 34.93s =================

Running 2 tests using 2 workers
  ✓  2 tests/e2e/crew_family.spec.ts:3:1 › M7: Crew 3-tap intake, 1-tap override chip without confirmation, and Family Tracker 3-field view (8.5s)
  ✓  1 tests/e2e/hospital_dispatcher.spec.ts:3:1 › M6: Hospital Dashboard readiness + pre-alert + diversion and Dispatcher Console map + monsoon + closure + override (18.9s)
  2 passed (32.3s)

AUDIT PASSED (0 issues).
```
- **Known issues:** Requires `TMPDIR=/tmp` in sandboxes with long `$TMPDIR` paths for Chromium Unix sockets; in headless browser contexts without granted geolocation permission, `"Use GPS"` falls back after 350ms to Mumbai Central coordinates (`19.0176, 72.8562`) with disclosure pill.

## M8: Scenario Runner, Baselines, Sensitivity
- **State:** Done and verified
- **Command:** `make scenarios && make audit`
- **Output:**
```text
=== ReadyRoute M8 Evaluation (city_pack=mumbai, n_hospitals=36) ===
Pre-registration SHA-256 verified:
  eval/scenarios.yaml: d6a53e09c6c3b7d5...
  eval/baselines.py: 6d0aef3caf79cf5f...
  eval/run_scenarios.py: 96a24598bbeb7d5b...

Main Benchmark (n=2,000):
  B0          | mean_ttc=23.46m | p90_ttc=48.47m | mismatch=41.90% | secondary=41.90%
  B1          | mean_ttc=16.52m | p90_ttc=32.52m | mismatch= 1.35% | secondary= 1.35%
  ReadyRoute  | mean_ttc=17.17m | p90_ttc=32.73m | mismatch= 0.70% | secondary= 0.70%

ML Ablation:
  with_ml:    MAE=2.72m, P90_cov=88.1%
  without_ml: MAE=2.71m, P90_cov=82.0%

Completed in 455.84s -> eval/results.json, eval/RESULTS.md
AUDIT PASSED (0 issues).
```
- **Known issues:** Simulated results from seeded synthetic data; not evidence of real-world impact. Under low simulated bed-saturation conditions, ReadyRoute halves mismatch rate vs static capability matching (`B1`: `1.35%` -> `0.70%`) at a `+0.65m` mean TTC conservatism cost (`17.17m` vs `16.52m`).

## M9: Docs, Tinyville City Pack, Final Audit
- **State:** Done and verified
- **Command:** `TMPDIR=/tmp .venv/bin/pytest -v && TMPDIR=/tmp ./web/node_modules/.bin/playwright test tests/e2e/hospital_dispatcher.spec.ts tests/e2e/crew_family.spec.ts && make verify-frozen && make audit`
- **Output:**
```text
tests/acceptance/test_acceptance.py::test_a1_capability_beats_proximity PASSED [  4%]
...
tests/acceptance/test_acceptance.py::test_a17_city_pack_swap PASSED      [ 86%]
tests/acceptance/test_acceptance.py::test_a18_retention_purge PASSED     [ 90%]
tests/acceptance/test_acceptance.py::test_a19_reference_implementation PASSED [ 95%]
tests/extra/test_matching_unit.py::test_rank_degraded_when_no_capable_hospital PASSED [100%]
======================== 22 passed, 1 warning in 40.39s ========================

Running 2 tests using 2 workers
  ✓  1 tests/e2e/crew_family.spec.ts:3:1 (7.2s)
  ✓  2 tests/e2e/hospital_dispatcher.spec.ts:3:1 (13.8s)
  2 passed (26.3s)

All 2 frozen acceptance test files verified.
AUDIT PASSED (0 issues).
```
- **Known issues:** Requires `TMPDIR=/tmp` when running Chromium inside sandboxes with >108-byte `$TMPDIR` paths; local `make demo` runs SQLite + Shapely fallback via `scripts/run_local_demo.py` when Docker/OSRM are absent.

---

## Disputed tests
None.

## What does not work
- **Local OSRM / Docker / PostGIS containers:** Docker and local OSRM binaries are not installed in this host environment; `HybridRouter` falls back to `estimated` (`1.4x` circuity + Shapely flood-zone avoidance + `ResidualETAModel`), and storage uses SQLite/in-memory (`STUBS.md`).
- **Live SMS / WhatsApp gateways & real hospital telemetry:** `ConsoleSMSWhatsAppStubNotifier` logs pre-alerts locally; hospital capabilities, readiness feeds, traffic profiles, and `tinyville` hospitals are synthetic (`provenance = simulated`).
- **Clinical sign-off:** Condition rules (`condition_requirements.yaml`) and TTL/handover assumptions (`DECISIONS.md`) await `[CLINICIAN REVIEW]`.
- **Browser geolocation in headless test environments:** Denied/unavailable GPS falls back after 350ms to Dadar, Mumbai (`19.0176, 72.8562`) with an explicit UI indicator.
