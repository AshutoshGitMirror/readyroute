# Model Card: ReadyRoute Matching & Residual ETA Model

> **Decision support only. Not a substitute for clinical judgement.**
> **Simulated results from seeded synthetic data; not evidence of real-world impact.**

## Intended Use
ReadyRoute ranks candidate receiving hospitals for emergency ambulance transport by expected time to definitive care and estimates road ETA quantiles (`eta_p50`, `eta_p90`). It is an engineering prototype designed for dispatchers and EMS crews to compare hospital readiness and diversion alternatives—never an autonomous clinical directive.

## Model Components
1. **Deterministic Readiness & Expected Time-to-Care Ranker (`backend/matching/engine.py`):**
   - Applies static capability & operational hard gates per condition (`condition_requirements.yaml`), incorporating TTL freshness decay (`config/ttl.yaml`), shift-tiered priors (`priors.yaml`), active soft holds (`hold_duration_min = 12`), and recent crew unavailability reports.
   - Scores candidate hospitals via `score = expected_time_to_care + kappa * uncertainty`, where `expected_time_to_care = P_ready * ETA_p50 + (1 - P_ready) * (ETA_p50 + D + ETA_alt)`.
2. **Residual ETA & Spread Model (`backend/routing/eta_model.py`):**
   - Two `scikit-learn` `Ridge(alpha=1.0)` regressors trained deterministically (`seed=202604`) on 400 synthetic Mumbai corridor samples (`base_min`, cyclical `sin/cos(hour)`, `is_weekend`, `monsoon`, `corridor_multiplier`).
   - Adjusts analytical road travel time with a clamped residual correction (`[-8%, +15%]`) and predicts congestion-aware `eta_p90` uncertainty bounds.

## Evaluation Summary (Pre-Registered Synthetic Suite, `eval/RESULTS.md`)
- **Main Benchmark (n = 2,000 paired Mumbai cases across 5 seeds):**
  - **B0 (Nearest ED):** Mean TTC `23.46m`, P90 TTC `48.47m`, Mismatch/Secondary Transfer `41.9%`.
  - **B1 (Static Capability-Matched):** Mean TTC `16.52m`, P90 TTC `32.52m`, Mismatch/Secondary Transfer `1.4%`.
  - **ReadyRoute:** Mean TTC `17.17m`, P90 TTC `32.73m`, Mismatch/Secondary Transfer `0.7%`.
- **Adverse Scenarios (n = 500 each):** Mismatch remains `0.4%` (`all_feeds_down`), `0.4%` (`stale_only`), and `0.6%` (`high_noise`), vs `45.0%` for B0.
- **ML Ablation (n = 1,000):** `ResidualETAModel` improves P90 ETA calibration coverage from `82.0%` -> `88.1%` and lowers RMSE (`4.55m -> 4.49m`; MAE `2.72m` vs `2.71m`).

## Clinical Assumptions & Governance
All condition capability rules and readiness thresholds are flagged `[CLINICIAN REVIEW]` in `DECISIONS.md` and require formal clinical sign-off prior to any field pilot.
