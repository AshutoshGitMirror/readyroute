# Pre-Registered Evaluation Protocol (`eval/PREREG.md`)

> Recorded **before** executing `make scenarios` (`eval/run_scenarios.py`). All metrics, baselines, seeds, adverse scenarios, sensitivity sweeps, and ablation definitions are locked prior to inspecting results.

## Pre-Registered SHA-256 Hashes

- `eval/scenarios.yaml`: `d6a53e09c6c3b7d5ef016eb810df87c3b00d1a1f8420146a646d2efc38b92a3b`
- `eval/baselines.py`: `6d0aef3caf79cf5fe102e98d13db7466c4776542a6cdf220cf63195ee97d3671`
- `eval/run_scenarios.py`: `96a2f359b3c14601066f685a1225607a19116212f32f31440067d8316c88fd29`

## Experimental Design

- **City Pack:** `mumbai` (36 real OpenStreetMap hospitals, synthetic readiness & traffic).
- **Main Benchmark:** 2,000 paired emergency cases (5 seeds `[101, 202, 303, 404, 505]` x 400 cases/seed, advancing simulated clock 3 minutes/case, 25% monsoon probability).
- **Baselines Compared:**
  1. **B0 (Nearest ED):** Closest hospital by estimated road ETA (`eta_p50_min`), ignoring static capabilities and live readiness.
  2. **B1 (Static Capability-Matched):** Closest hospital satisfying static `hard_capabilities`, ignoring live equipment/specialist/bed readiness.
  3. **ReadyRoute:** 7-step expected-time-to-care policy (`backend.matching.engine.rank`).
- **Primary Endpoints:** Mean / Median / P90 Time-to-Care (min), Capability/Readiness Mismatch Rate, Secondary Transfer Rate.
- **Secondary Endpoints:** ETA MAE (min), ETA RMSE (min), P90 ETA Interval Coverage.
- **Mandatory Adverse Scenarios (500 paired cases each):**
  1. `all_feeds_down`: 100% readiness observation outage (`feed_dropout = 1.0`).
  2. `stale_only`: All snapshots shifted 95 minutes into the past (`> 3 * TTL`).
  3. `high_noise`: 45% optimistic/corrupted readiness observations.
- **Sensitivity Sweeps:** `ttl_scale` (`0.5x, 1.0x, 2.0x`), `kappa_scale` (`0.5x, 1.0x, 1.5x`), `discovery_handover_delay_min` (`5m, 10m, 20m`).
- **ML Ablation:** `ResidualETAModel` ON vs OFF (`eta_ml = 0.0`) across 1,000 paired cases (5 seeds x 200).
