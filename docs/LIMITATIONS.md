# Known Limitations & Scope Boundaries

1. **Simulated Readiness, Traffic, and Cases:**
   - Hospital capabilities, bed counts, specialist duty rosters, traffic multipliers, and patient cases are synthetic (`provenance = simulated`). Only OSM Mumbai hospital coordinates/names (`36` rows) are real, and capabilities have not been verified with BMC or hospital administrators.
   - *Simulated results from seeded synthetic data; not evidence of real-world impact.*
2. **Stubbed Infrastructure Integrations (see `STUBS.md`):**
   - Local OSRM road-graph routing (`docker-compose.yml`) and PostGIS are not running in this host environment; `HybridRouter` falls back to `estimated` (`1.4x` circuity + Shapely flood-zone avoidance + `ResidualETAModel`).
   - SMS/WhatsApp pre-alerts are logged locally via `ConsoleSMSWhatsAppStubNotifier`; no live telecom gateway is integrated.
3. **Evaluation Trade-Offs (`eval/RESULTS.md`):**
   - Under our pre-registered synthetic scenario distribution where simulated tertiary hospitals frequently retain spare capacity (`B1` mismatch rate `1.35%`), ReadyRoute's conservative `kappa * uncertainty` penalty halves mismatches (`1.35% -> 0.70%`) at a `+0.65m` mean TTC trade-off (`17.17m` vs `16.52m` for `B1`). Benefit over `B1` increases sharply when hospital saturation or discovery handover delays rise.
4. **Pending Clinical Validation:**
   - All condition-to-capability rules (`condition_requirements.yaml`), TTL decay horizons (`config/ttl.yaml`), and handover delay constants (`DECISIONS.md`) are marked `[CLINICIAN REVIEW]` and are not clinically validated.
5. **Environment Constraints:**
   - Headless Chromium Playwright execution in deep sandbox directories requires `TMPDIR=/tmp` due to Linux's 108-byte Unix domain socket path limit.
   - Geolocation permission absence in automated browsers falls back after 350ms to Dadar, Mumbai (`19.0176, 72.8562`) with an explicit UI origin pill.
