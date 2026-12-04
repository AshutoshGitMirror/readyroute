# ReadyRoute Decisions Log

## D1: Database and Cache Fallback (Docker Unavailable)
- **Decision:** Use SQLite + Shapely as the local persistence layer behind repository interfaces and an in-process store behind `ReadinessStore`, while still shipping `docker-compose.yml` with PostGIS + Redis + OSRM services for environments with Docker.
- **Alternative rejected:** Failing hard on missing `docker` binary or rewriting SQL queries specifically for SQLite without an interface boundary.
- **Why:** Section 8 explicitly allows SQLite with Shapely and an in-process `ReadinessStore` when Docker is unavailable, provided it is recorded in `STUBS.md` and disclosed in the UI/API.
- **Risk:** Concurrency and spatial query performance differ from PostGIS; production deployments must use PostGIS + Redis.
- **Confirm by:** OWNER

## D2: Hospital Naming Mode in Seeded Mumbai Pack **[OWNER DECISION]**
- **Decision:** Default committed `citypacks/mumbai/hospitals.csv` uses real OSM hospital names and coordinates with `provenance.name_coords: real` and recorded Overpass API URL/query/retrieval date, while keeping `provenance.capabilities: simulated` and all capacity/readiness `simulated` with persistent `SIMULATED DATA` UI badges. Also support an `--anonymise` flag in the seed script to generate anonymised labels ("Hospital A", etc.) if desired before publishing.
- **Alternative rejected:** Committing only anonymised names without real Mumbai hospital coordinates, which weakens the Mumbai-specific geographic demonstration.
- **Why:** The brief notes real OSM names make the demo convincing so long as `SIMULATED DATA` is persistently badged and the repo is not misrepresented as real hospital capability data. Owner must decide before public repo publication whether to run `--anonymise`.
- **Risk:** A viewer might mistakenly attribute simulated capacities to a real named Mumbai hospital if they ignore the badge.
- **Confirm by:** OWNER

## D3: Placeholder Clinical Condition Requirements & Blood Group Aggregation **[CLINICIAN REVIEW]**
- **Decision:** Use the Section 11 condition table as placeholder rules (`stroke`, `heart_attack`, `major_trauma`, `pregnancy_childbirth`, `cardiac_arrest`, `other_critical`). For the `blood` resource (`A+, A-, B+, B-, O+, O-, AB+, AB-`), aggregate availability as: `ok` if any non-null group is `ok`, `low` if none is `ok` and any is `low`, `out` if at least one group is non-null and all non-null groups are `out`, and `null` (unknown) if all 8 groups are `null`.
- **Alternative rejected:** Requiring a patient's specific blood type at intake or failing if any single rare blood group (e.g., AB-) is `out`.
- **Why:** Pre-hospital ambulance crews rarely know the patient's blood group; emergency resuscitation uses O-negative or type-specific stock when available.
- **Risk:** A hospital out of O-negative but holding A+ would appear `ok` under simple aggregation.
- **Confirm by:** CLINICIAN

## D4: OR-Combined Hard/Soft Resources and No-Alternative Redirect Penalty **[CLINICIAN REVIEW]**
- **Decision:**
  1. For `cardiac_arrest` hard resource (`ventilators_free or icu_beds_free`), reject in Step 3 only if BOTH are fresh-zero (`feed`/`manual` within TTL); compute combined readiness as `1 - (1 - p_vent) * (1 - p_icu)`. Treat confidence as High if at least one of the two is fresh within TTL and the other is not stale-missing—specifically, all hard requirement groups have a fresh observation within TTL.
  2. For `major_trauma` soft resource (`neurosurgery or ortho on duty`), compute `1 - (1 - p_neuro) * (1 - p_ortho)`.
  3. For `T_alt(h)` when `h` is the sole hospital passing Step 1 (no alternative capable hospital exists), set `T_alt(h) = no_alternative_penalty_min` (default `30.0` minutes in `config/matching.yaml`).
  4. Treat `crew_report` unavailability (20-minute TTL) as `p_obs = 0.05` without triggering Step 3 hard rejection, so that a hospital with a recent diversion can still appear as a last resort if no other capable option exists (matching A6).
- **Alternative rejected:** Hard-rejecting on `crew_report` (which would leave zero options if it was the only capable hospital) or dividing by zero/crashing when `T_alt` has no second hospital.
- **Why:** Ensures deterministic, mathematically sound behaviour aligned with Section 11 and Acceptance Tests A6 and A8.
- **Risk:** Clinical validity of treating ventilator and ICU bed as independent OR terms is unverified.
- **Confirm by:** CLINICIAN

## D5: Routing Backend Fallback Order
- **Decision:** Check local OSRM (`OSRM_URL`, default `http://localhost:5000`); if unavailable, optionally use public OSRM demo server only when `ALLOW_PUBLIC_OSRM=true` (not in deterministic automated tests), and otherwise fall back to straight-line Haversine distance * `1.4` circuity factor at configurable base speed (`30 km/h` urban free-flow), flagged `backends.routing: "estimated"`.
- **Alternative rejected:** Always calling the public OSRM server during tests (risks rate-limits, non-determinism, and network failures).
- **Why:** Ensures reproducible, deterministic offline tests while keeping real OSRM integration ready whenever OSRM is running.
- **Risk:** Straight-line * 1.4 circuity ignores Mumbai's bridges, creek crossings, and one-way arterial topology.
- **Confirm by:** OWNER

## D6: Clinical Assumption Constants **[CLINICIAN REVIEW]**
- **Decision:** Initial constants in `config/matching.yaml` and `config/ttl.yaml`: `D = 10` min discovery/handover delay, `kappa = 0.5` default (`0.75` for cardiac_arrest/stroke), `lambda = 0.15`, `p_obs = {>=2: 0.95, 1: 0.75, 0: 0.02, crew_report: 0.05}`, `ambulance_factor = 0.85`, TTLs `{beds/ventilators: 10m, equipment: 15m, specialists: 30m, blood: 60m, crew_report: 20m}`, hold duration `20m`.
- **Alternative rejected:** Embedding constants in Python code.
- **Why:** Centralising in YAML allows sensitivity analysis (M8) and clinician sign-off without code changes.
- **Risk:** All values are unvalidated assumptions and will be tested via sensitivity analysis.
- **Confirm by:** CLINICIAN
