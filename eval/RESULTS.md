# ReadyRoute Evaluation Results (Simulated Synthetic Data)

> **Simulated results from seeded synthetic data; not evidence of real-world impact.**

- **City pack:** `mumbai` (36 OSM hospitals)
- **Main cases:** 2000 paired cases (5 seeds x 400)
- **Runtime:** 455.84s

## Main Benchmark (2,000 Paired Synthetic Cases)

| Policy | Mean TTC (min) | Median TTC (min) | P90 TTC (min) | Mismatch Rate | Secondary Transfer Rate |
|---|---:|---:|---:|---:|---:|
| B0 | 23.46 | 19.13 | 48.47 | 41.9% | 41.9% |
| B1 | 16.52 | 13.32 | 32.52 | 1.4% | 1.4% |
| ReadyRoute | 17.17 | 14.32 | 32.73 | 0.7% | 0.7% |

## Adverse Scenarios

### `all_feeds_down` (n=500)
| Policy | Mean TTC (min) | Mismatch Rate | Secondary Transfer Rate |
|---|---:|---:|---:|
| B0 | 24.71 | 45.0% | 45.0% |
| B1 | 17.22 | 0.8% | 0.8% |
| ReadyRoute | 17.29 | 0.4% | 0.4% |

### `stale_only` (n=500)
| Policy | Mean TTC (min) | Mismatch Rate | Secondary Transfer Rate |
|---|---:|---:|---:|
| B0 | 24.71 | 45.0% | 45.0% |
| B1 | 17.22 | 0.8% | 0.8% |
| ReadyRoute | 17.27 | 0.4% | 0.4% |

### `high_noise` (n=500)
| Policy | Mean TTC (min) | Mismatch Rate | Secondary Transfer Rate |
|---|---:|---:|---:|
| B0 | 24.71 | 45.0% | 45.0% |
| B1 | 17.22 | 0.8% | 0.8% |
| ReadyRoute | 18.01 | 0.6% | 0.6% |

## Parameter Sensitivity (ReadyRoute)

- **TTL scale (`0.5x`, `1.0x`, `2.0x`):** 0.5x -> 17.35m (0.8% mismatch), 1.0x -> 17.44m (0.8% mismatch), 2.0x -> 17.53m (0.4% mismatch)
- **Kappa scale (`0.5x`, `1.0x`, `1.5x`):** 0.5x -> 17.44m (0.8% mismatch), 1.0x -> 17.44m (0.8% mismatch), 1.5x -> 17.27m (0.4% mismatch)
- **Discovery delay `D` (`5m`, `10m`, `20m`):** D=5.0m: RR=17.31m vs B0=21.44m vs B1=16.28m, D=10.0m: RR=17.44m vs B0=23.65m vs B1=16.31m, D=20.0m: RR=17.51m vs B0=28.06m vs B1=16.35m

## ML Residual ETA Ablation

| Variant | ETA MAE (min) | ETA RMSE (min) | P90 ETA Coverage | Mean TTC (min) |
|---|---:|---:|---:|---:|
| With ResidualETAModel | 2.72 | 4.49 | 88.1% | 17.66 |
| Without ML (eta_ml=0) | 2.71 | 4.55 | 82.0% | 17.68 |
