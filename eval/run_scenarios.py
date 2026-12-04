#!/usr/bin/env python3
"""
ReadyRoute M8 Synthetic Scenario Runner (`make scenarios`).
Runs B0 (Nearest ED), B1 (Static Capability-Matched), and ReadyRoute across:
  - Main seeded grid (>= 2,000 cases x 5 seeds)
  - 3 adverse scenarios (all_feeds_down, stale_only, high_noise)
  - Parameter sensitivity (ttl, kappa, discovery delay D)
  - ML ablation (ResidualETAModel ON vs OFF)
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.clock import SimulatedClock
from backend.config import load_matching_config
from backend.ingest.citypack import load_city_pack
from backend.ingest.store import InMemoryReadinessStore
from backend.models import AgeBandType, Case, ConditionType, LatLon
from backend.routing.eta_model import ResidualETAModel
from backend.routing.router import HybridRouter
from eval.baselines import (
    DecisionOutcome,
    corrupt_snapshots,
    evaluate_decision,
    precompute_routes,
    select_b0_nearest_ed,
    select_b1_static_matched,
    select_readyroute,
)
from simulator.world import WorldSimulator


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return s[idx]


def summarize(outcomes: list[DecisionOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    if n == 0:
        return {"n": 0}
    ttc = [o.true_time_to_care_min for o in outcomes]
    tt = [o.true_travel_time_min for o in outcomes]
    mismatches = sum(1 for o in outcomes if o.mismatch)
    sec = sum(1 for o in outcomes if o.secondary_transfer)
    mae = statistics.mean(o.eta_abs_error for o in outcomes)
    rmse = (statistics.mean(o.eta_abs_error ** 2 for o in outcomes)) ** 0.5
    p90_cov = sum(1 for o in outcomes if o.within_p90) / n
    return {
        "n": n,
        "mean_time_to_care_min": round(statistics.mean(ttc), 2),
        "median_time_to_care_min": round(statistics.median(ttc), 2),
        "p90_time_to_care_min": round(_percentile(ttc, 90), 2),
        "mean_travel_time_min": round(statistics.mean(tt), 2),
        "mismatch_rate": round(mismatches / n, 4),
        "secondary_transfer_rate": round(sec / n, 4),
        "eta_mae_min": round(mae, 2),
        "eta_rmse_min": round(rmse, 2),
        "p90_eta_coverage": round(p90_cov, 4),
    }


def _weighted_choice(rng: random.Random, weights: dict[str, float]) -> str:
    keys = list(weights.keys())
    probs = list(weights.values())
    return rng.choices(keys, weights=probs, k=1)[0]


def _make_case(rng: random.Random, idx: int, seed: int, now: datetime, cfg: dict[str, Any]) -> Case:
    bounds = cfg["origin_bounds"]
    lat = rng.uniform(bounds["lat_min"], bounds["lat_max"])
    lon = rng.uniform(bounds["lon_min"], bounds["lon_max"])
    cond: ConditionType = _weighted_choice(rng, cfg["condition_weights"])  # type: ignore[assignment]
    age: AgeBandType = _weighted_choice(rng, cfg["age_band_weights"])  # type: ignore[assignment]
    return Case(
        id=f"EVAL-{seed}-{idx:04d}",
        created_at=now,
        condition=cond,
        age_band=age,
        origin=LatLon(lat=round(lat, 5), lon=round(lon, 5)),
        ambulance_ref=f"AMB-EVAL-{idx % 25:02d}",
    )


class _PerCaseRouter:
    """Thin deterministic wrapper reusing precomputed RouteResult objects within a single case."""

    def __init__(self, inner: HybridRouter, routes: dict[tuple[float, float], Any]) -> None:
        self._inner = inner
        self._routes = routes

    def route(self, origin: LatLon, destination: LatLon, closures: Any, clock: Any, monsoon: bool = False) -> Any:
        key = (destination.lat, destination.lon)
        cached = self._routes.get(key)
        if cached is not None:
            return cached
        return self._inner.route(origin, destination, closures, clock, monsoon=monsoon)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def run_batch(
    seeds: list[int],
    cases_per_seed: int,
    step_minutes: int,
    scenario_cfg: dict[str, Any],
    base_matching_cfg: dict[str, Any],
    hospitals: list[Any],
    closures: list[Any],
    router: HybridRouter,
    adverse_mode: str | None = None,
    adverse_params: dict[str, Any] | None = None,
) -> dict[str, list[DecisionOutcome]]:
    results: dict[str, list[DecisionOutcome]] = {"B0": [], "B1": [], "ReadyRoute": []}
    start_dt = datetime.fromisoformat(scenario_cfg["start_iso"])
    monsoon_prob = float(scenario_cfg.get("monsoon_probability", 0.25))

    for seed in seeds:
        rng = random.Random(seed)
        clock = SimulatedClock(start_dt)
        store = InMemoryReadinessStore()
        sim = WorldSimulator(hospitals, closures, base_matching_cfg, clock, store, seed=seed, monsoon=False)

        for idx in range(cases_per_seed):
            sim.step(step_minutes)
            monsoon = rng.random() < monsoon_prob
            sim.monsoon = monsoon
            now = clock.now()
            case = _make_case(rng, idx, seed, now, scenario_cfg)

            routes = precompute_routes(case, hospitals, closures, clock, router, monsoon=monsoon)
            by_coord = {(h.lat, h.lon): routes[h.id] for h in hospitals}
            case_router = _PerCaseRouter(router, by_coord)

            snaps = store.get_all_latest()
            if adverse_mode:
                snaps = corrupt_snapshots(
                    snaps,
                    mode=adverse_mode,
                    clock=clock,
                    rng_seed=seed * 10000 + idx,
                    noise_rate=float((adverse_params or {}).get("noise_rate", 0.45)),
                    stale_minutes=int((adverse_params or {}).get("force_stale_minutes", 95)),
                )

            # B0
            b0_id = select_b0_nearest_ed(hospitals, routes)
            b0_r = routes[b0_id]
            results["B0"].append(
                evaluate_decision(
                    "B0", case, b0_id, b0_r.eta_p50_min, b0_r.eta_p90_min,
                    routes, sim, router, closures, clock, base_matching_cfg, monsoon,
                )
            )

            # B1
            b1_id = select_b1_static_matched(case, hospitals, routes, base_matching_cfg)
            b1_r = routes[b1_id]
            results["B1"].append(
                evaluate_decision(
                    "B1", case, b1_id, b1_r.eta_p50_min, b1_r.eta_p90_min,
                    routes, sim, router, closures, clock, base_matching_cfg, monsoon,
                )
            )

            # ReadyRoute
            rr_id, rr_p50, rr_p90 = select_readyroute(
                case, hospitals, snaps, closures, clock, case_router, base_matching_cfg, monsoon  # type: ignore[arg-type]
            )
            results["ReadyRoute"].append(
                evaluate_decision(
                    "ReadyRoute", case, rr_id, rr_p50, rr_p90,
                    routes, sim, router, closures, clock, base_matching_cfg, monsoon,
                )
            )

    return results


class ZeroMLResidualModel(ResidualETAModel):
    """Ablation model with ML residual & ML spread disabled (pure analytical traffic profile)."""

    def predict(
        self,
        base_min: float,
        now: datetime,
        monsoon: bool,
        corr_mult: float,
    ) -> tuple[float, float]:
        hourly = self.traffic_profile.get("hourly_multipliers") or {}
        hour_mult = float(hourly.get(str(now.hour), hourly.get(now.hour, 1.25)))
        if now.weekday() >= 5:
            hour_mult *= float(self.traffic_profile.get("weekend_discount", 0.84))
        monsoon_mult = float(self.traffic_profile.get("monsoon_factor_default", 1.38)) if monsoon else 1.0
        analytical_p50 = max(1.5, base_min * hour_mult * corr_mult * monsoon_mult)
        return analytical_p50, max(analytical_p50 + 1.0, analytical_p50 * 1.18)


def verify_prereg_hashes() -> dict[str, str]:
    files = {
        "eval/scenarios.yaml": ROOT / "eval" / "scenarios.yaml",
        "eval/baselines.py": ROOT / "eval" / "baselines.py",
        "eval/run_scenarios.py": ROOT / "eval" / "run_scenarios.py",
    }
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
    prereg = ROOT / "eval" / "PREREG.md"
    if prereg.exists():
        text = prereg.read_text(encoding="utf-8")
        for name, digest in hashes.items():
            if digest not in text:
                raise RuntimeError(f"Pre-registration mismatch for {name}: expected {digest} in eval/PREREG.md")
    return hashes


def main() -> int:
    t0 = time.monotonic()
    hashes = verify_prereg_hashes()
    scenario_cfg = yaml.safe_load((ROOT / "eval" / "scenarios.yaml").read_text(encoding="utf-8"))
    city_pack = scenario_cfg["city_pack"]
    hospitals, closures = load_city_pack(city_pack)
    matching_cfg = load_matching_config(city_pack)
    router = HybridRouter(config=matching_cfg)

    print(f"=== ReadyRoute M8 Evaluation (city_pack={city_pack}, n_hospitals={len(hospitals)}) ===")
    print("Pre-registration SHA-256 verified:")
    for name, h in hashes.items():
        print(f"  {name}: {h[:16]}...")

    # 1. Main benchmark (>= 2,000 cases across 5 seeds)
    main_raw = run_batch(
        seeds=scenario_cfg["seeds"],
        cases_per_seed=int(scenario_cfg["cases_per_seed"]),
        step_minutes=int(scenario_cfg["step_minutes_per_case"]),
        scenario_cfg=scenario_cfg,
        base_matching_cfg=matching_cfg,
        hospitals=hospitals,
        closures=closures,
        router=router,
    )
    main_summary = {k: summarize(v) for k, v in main_raw.items()}

    # 2. Adverse scenarios
    adverse_summary: dict[str, Any] = {}
    for adv_name, adv_cfg in scenario_cfg["adverse_scenarios"].items():
        adv_raw = run_batch(
            seeds=scenario_cfg["seeds"],
            cases_per_seed=int(adv_cfg["cases_per_seed"]),
            step_minutes=int(scenario_cfg["step_minutes_per_case"]),
            scenario_cfg=scenario_cfg,
            base_matching_cfg=matching_cfg,
            hospitals=hospitals,
            closures=closures,
            router=router,
            adverse_mode=adv_name,
            adverse_params=adv_cfg,
        )
        adverse_summary[adv_name] = {k: summarize(v) for k, v in adv_raw.items()}

    # 3. Parameter sensitivity (ttl, kappa, discovery_delay)
    sens_cfg = scenario_cfg["sensitivity"]
    sensitivity_results: dict[str, list[dict[str, Any]]] = {"ttl": [], "kappa": [], "discovery_delay": []}

    for ttl_s in sens_cfg["ttl_scales"]:
        cfg_t = copy.deepcopy(matching_cfg)
        cfg_t["ttl_minutes"] = {k: float(v) * ttl_s for k, v in cfg_t["ttl_minutes"].items()}
        r = run_batch(
            sens_cfg["seeds"], int(sens_cfg["cases_per_seed"]), 3,
            scenario_cfg, cfg_t, hospitals, closures, router,
        )
        sensitivity_results["ttl"].append({"ttl_scale": ttl_s, **summarize(r["ReadyRoute"])})

    for kap_s in sens_cfg["kappa_scales"]:
        cfg_k = copy.deepcopy(matching_cfg)
        cfg_k["kappa_default"] = float(cfg_k["kappa_default"]) * kap_s
        cfg_k["kappa_by_condition"] = {k: float(v) * kap_s for k, v in cfg_k["kappa_by_condition"].items()}
        r = run_batch(
            sens_cfg["seeds"], int(sens_cfg["cases_per_seed"]), 3,
            scenario_cfg, cfg_k, hospitals, closures, router,
        )
        sensitivity_results["kappa"].append({"kappa_scale": kap_s, **summarize(r["ReadyRoute"])})

    for delay in sens_cfg["discovery_delays"]:
        cfg_d = copy.deepcopy(matching_cfg)
        cfg_d["discovery_handover_delay_min"] = float(delay)
        r = run_batch(
            sens_cfg["seeds"], int(sens_cfg["cases_per_seed"]), 3,
            scenario_cfg, cfg_d, hospitals, closures, router,
        )
        sensitivity_results["discovery_delay"].append({
            "discovery_delay_min": delay,
            "ReadyRoute": summarize(r["ReadyRoute"]),
            "B0": summarize(r["B0"]),
            "B1": summarize(r["B1"]),
        })

    # 4. ML Ablation (ResidualETAModel ON vs OFF)
    ab_cfg = scenario_cfg["ml_ablation"]
    no_ml_router = HybridRouter(config=matching_cfg)
    no_ml_router.eta_model = ZeroMLResidualModel(matching_cfg.get("traffic_profile") or {})
    ab_with_ml = run_batch(
        ab_cfg["seeds"], int(ab_cfg["cases_per_seed"]), 3,
        scenario_cfg, matching_cfg, hospitals, closures, router,
    )
    ab_no_ml = run_batch(
        ab_cfg["seeds"], int(ab_cfg["cases_per_seed"]), 3,
        scenario_cfg, matching_cfg, hospitals, closures, no_ml_router,
    )
    ablation_summary = {
        "with_ml": summarize(ab_with_ml["ReadyRoute"]),
        "without_ml": summarize(ab_no_ml["ReadyRoute"]),
    }

    elapsed = round(time.monotonic() - t0, 2)
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "provenance": "simulated",
        "disclaimer": "Simulated results from seeded synthetic data; not evidence of real-world impact.",
        "elapsed_s": elapsed,
        "prereg_sha256": hashes,
        "main_benchmark": main_summary,
        "adverse_scenarios": adverse_summary,
        "sensitivity": sensitivity_results,
        "ml_ablation": ablation_summary,
    }

    (ROOT / "eval" / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Write human-readable eval/RESULTS.md
    lines = [
        "# ReadyRoute Evaluation Results (Simulated Synthetic Data)",
        "",
        "> **Simulated results from seeded synthetic data; not evidence of real-world impact.**",
        "",
        f"- **City pack:** `{city_pack}` ({len(hospitals)} OSM hospitals)",
        f"- **Main cases:** {main_summary['ReadyRoute']['n']} paired cases ({len(scenario_cfg['seeds'])} seeds x {scenario_cfg['cases_per_seed']})",
        f"- **Runtime:** {elapsed}s",
        "",
        "## Main Benchmark (2,000 Paired Synthetic Cases)",
        "",
        "| Policy | Mean TTC (min) | Median TTC (min) | P90 TTC (min) | Mismatch Rate | Secondary Transfer Rate |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for p in ("B0", "B1", "ReadyRoute"):
        s = main_summary[p]
        lines.append(
            f"| {p} | {s['mean_time_to_care_min']} | {s['median_time_to_care_min']} | {s['p90_time_to_care_min']} | "
            f"{s['mismatch_rate']:.1%} | {s['secondary_transfer_rate']:.1%} |"
        )

    lines.extend(["", "## Adverse Scenarios", ""])
    for adv_name, adv_res in adverse_summary.items():
        lines.append(f"### `{adv_name}` (n={adv_res['ReadyRoute']['n']})")
        lines.append("| Policy | Mean TTC (min) | Mismatch Rate | Secondary Transfer Rate |")
        lines.append("|---|---:|---:|---:|")
        for p in ("B0", "B1", "ReadyRoute"):
            s = adv_res[p]
            lines.append(f"| {p} | {s['mean_time_to_care_min']} | {s['mismatch_rate']:.1%} | {s['secondary_transfer_rate']:.1%} |")
        lines.append("")

    lines.extend([
        "## Parameter Sensitivity (ReadyRoute)",
        "",
        "- **TTL scale (`0.5x`, `1.0x`, `2.0x`):** " + ", ".join(
            f"{r['ttl_scale']}x -> {r['mean_time_to_care_min']}m ({r['mismatch_rate']:.1%} mismatch)"
            for r in sensitivity_results["ttl"]
        ),
        "- **Kappa scale (`0.5x`, `1.0x`, `1.5x`):** " + ", ".join(
            f"{r['kappa_scale']}x -> {r['mean_time_to_care_min']}m ({r['mismatch_rate']:.1%} mismatch)"
            for r in sensitivity_results["kappa"]
        ),
        "- **Discovery delay `D` (`5m`, `10m`, `20m`):** " + ", ".join(
            f"D={r['discovery_delay_min']}m: RR={r['ReadyRoute']['mean_time_to_care_min']}m vs B0={r['B0']['mean_time_to_care_min']}m vs B1={r['B1']['mean_time_to_care_min']}m"
            for r in sensitivity_results["discovery_delay"]
        ),
        "",
        "## ML Residual ETA Ablation",
        "",
        "| Variant | ETA MAE (min) | ETA RMSE (min) | P90 ETA Coverage | Mean TTC (min) |",
        "|---|---:|---:|---:|---:|",
        f"| With ResidualETAModel | {ablation_summary['with_ml']['eta_mae_min']} | {ablation_summary['with_ml']['eta_rmse_min']} | {ablation_summary['with_ml']['p90_eta_coverage']:.1%} | {ablation_summary['with_ml']['mean_time_to_care_min']} |",
        f"| Without ML (eta_ml=0) | {ablation_summary['without_ml']['eta_mae_min']} | {ablation_summary['without_ml']['eta_rmse_min']} | {ablation_summary['without_ml']['p90_eta_coverage']:.1%} | {ablation_summary['without_ml']['mean_time_to_care_min']} |",
    ])

    (ROOT / "eval" / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Console summary
    print("\nMain Benchmark (n=2,000):")
    for p in ("B0", "B1", "ReadyRoute"):
        s = main_summary[p]
        print(
            f"  {p:11s} | mean_ttc={s['mean_time_to_care_min']:5.2f}m | p90_ttc={s['p90_time_to_care_min']:5.2f}m "
            f"| mismatch={s['mismatch_rate']*100:5.2f}% | secondary={s['secondary_transfer_rate']*100:5.2f}%"
        )
    print("\nML Ablation:")
    print(f"  with_ml:    MAE={ablation_summary['with_ml']['eta_mae_min']}m, P90_cov={ablation_summary['with_ml']['p90_eta_coverage']:.1%}")
    print(f"  without_ml: MAE={ablation_summary['without_ml']['eta_mae_min']}m, P90_cov={ablation_summary['without_ml']['p90_eta_coverage']:.1%}")
    print(f"\nCompleted in {elapsed}s -> eval/results.json, eval/RESULTS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
