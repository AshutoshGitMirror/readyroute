"""
Deliberately simple, independent reference implementation of the Section 11
matching formulas, written in M0 before backend/matching/engine.py for Acceptance Test A19.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from backend.interfaces import Clock, Router
from backend.models import (
    BLOOD_GROUPS,
    BackendDisclosure,
    Case,
    ClosureZone,
    Hold,
    Hospital,
    LatLon,
    NearestED,
    RankedHospital,
    ReadinessSnapshot,
    Recommendation,
    RejectedHospital,
)


def _aggregate_blood(blood: dict[str, str | None]) -> str | None:
    vals = [blood.get(g) for g in BLOOD_GROUPS if blood.get(g) is not None]
    if not vals:
        return None
    if "ok" in vals:
        return "ok"
    if "low" in vals:
        return "low"
    return "out"


def _ttl_key(resource_name: str) -> str:
    if resource_name in ("cardiology", "neurology", "neurosurgery", "obstetrics", "ortho"):
        return "specialists_on_duty"
    if resource_name in ("icu_beds_free", "ventilators_free", "ed_beds_free"):
        return resource_name
    if resource_name in ("ct_available", "cath_lab_ready"):
        return resource_name
    if resource_name == "trauma_team_on_duty":
        return "trauma_team_on_duty"
    if resource_name == "blood":
        return "blood"
    return resource_name


def _get_prior(config: dict[str, Any], tier: str, now: datetime, resource_name: str) -> float:
    priors = config.get("priors", {})
    tier_priors = priors.get(tier, priors.get("default", {}))
    period = "night" if (now.hour < 7 or now.hour >= 22) else "day"
    day_type = "weekend" if now.weekday() >= 5 else "weekday"
    # Check nested or flat prior lookup
    for candidate in (
        tier_priors.get(f"{day_type}_{period}", {}),
        tier_priors.get(period, {}),
        tier_priors,
    ):
        if isinstance(candidate, dict) and resource_name in candidate:
            return float(candidate[resource_name])
    return 0.5


def _extract_raw_value(snap: ReadinessSnapshot, resource_name: str) -> Any:
    if resource_name in ("icu_beds_free", "ventilators_free", "ed_beds_free"):
        return getattr(snap, resource_name)
    if resource_name in ("ct_available", "cath_lab_ready", "trauma_team_on_duty"):
        return getattr(snap, resource_name)
    if resource_name in ("cardiology", "neurology", "neurosurgery", "obstetrics", "ortho"):
        return getattr(snap.specialists_on_duty, resource_name)
    if resource_name == "blood":
        return _aggregate_blood(snap.blood)
    return None


def _is_zero_value(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val is False
    if isinstance(val, (int, float)):
        return val <= 0
    if isinstance(val, str):
        return val == "out"
    return False


def _p_obs_for_value(val: Any, config: dict[str, Any]) -> float:
    p_obs_cfg = config.get("p_obs", {})
    if isinstance(val, bool):
        return float(p_obs_cfg.get("bool_true", 0.95) if val else p_obs_cfg.get("bool_false", 0.02))
    if isinstance(val, (int, float)):
        if val >= 2:
            return float(p_obs_cfg.get("count_ge_2", 0.95))
        if val == 1:
            return float(p_obs_cfg.get("count_eq_1", 0.75))
        return float(p_obs_cfg.get("count_eq_0", 0.02))
    if isinstance(val, str):
        if val == "ok":
            return float(p_obs_cfg.get("blood_ok", 0.95))
        if val == "low":
            return float(p_obs_cfg.get("blood_low", 0.75))
        return float(p_obs_cfg.get("blood_out", 0.02))
    return 0.5


def _normalize_snapshots(
    snapshots: dict[str, list[ReadinessSnapshot]] | dict[str, ReadinessSnapshot] | list[ReadinessSnapshot],
) -> dict[str, list[ReadinessSnapshot]]:
    out: dict[str, list[ReadinessSnapshot]] = {}
    if isinstance(snapshots, list):
        for s in snapshots:
            out.setdefault(s.hospital_id, []).append(s)
    elif isinstance(snapshots, dict):
        for hid, val in snapshots.items():
            if isinstance(val, list):
                out[hid] = list(val)
            else:
                out[hid] = [val]
    return out


def reference_rank(
    case: Case,
    hospitals: list[Hospital],
    snapshots: dict[str, list[ReadinessSnapshot]] | dict[str, ReadinessSnapshot] | list[ReadinessSnapshot],
    holds: list[Hold],
    closures: list[ClosureZone],
    clock: Clock,
    config: dict[str, Any],
    router: Router,
    monsoon: bool = False,
) -> Recommendation:
    now = clock.now()
    snaps_by_hosp = _normalize_snapshots(snapshots)
    cond_reqs = config.get("condition_requirements", {}).get(case.condition, {})
    hard_caps = cond_reqs.get("hard_capabilities", [])
    hard_res = cond_reqs.get("hard_resources", [])
    soft_res = cond_reqs.get("soft_resources", [])
    ttls = config.get("ttl_minutes", {})
    stale_mult = float(config.get("stale_cutoff_multiplier", 3.0))
    lambda_soft = float(config.get("lambda_soft", 0.15))
    delay_d = float(config.get("discovery_handover_delay_min", 10.0))
    no_alt_pen = float(config.get("no_alternative_penalty_min", 30.0))
    if "kappa" in config:
        kappa = float(config["kappa"])
    else:
        kappa = float(config.get("kappa_by_condition", {}).get(case.condition, config.get("kappa_default", 0.5)))

    rejected: list[RejectedHospital] = []
    step1_passed: list[Hospital] = []

    for h in hospitals:
        if h.id in case.excluded_hospital_ids:
            rejected.append(RejectedHospital(
                hospital_id=h.id, hospital_name=h.name,
                reason_code="EXCLUDED_DIVERSION", detail="Excluded due to prior diversion",
            ))
            continue

        missing_cap = None
        for cap_req in hard_caps:
            if isinstance(cap_req, list):
                if not any(c in h.capabilities for c in cap_req):
                    missing_cap = "|".join(cap_req)
                    break
            else:
                if cap_req not in h.capabilities:
                    missing_cap = cap_req
                    break
        if missing_cap is not None:
            rejected.append(RejectedHospital(
                hospital_id=h.id, hospital_name=h.name,
                reason_code=f"MISSING_CAPABILITY:{missing_cap}",
                detail=f"Lacks required capability {missing_cap}",
            ))
            continue
        step1_passed.append(h)

    candidates: list[tuple[Hospital, float, float, float, float, str, list[str], list[str], list[list[float]], float | None]] = []

    for h in step1_passed:
        h_snaps = [s for s in snaps_by_hosp.get(h.id, []) if s.observed_at <= now]
        feed_manual_snaps = [s for s in h_snaps if s.source in ("feed", "manual")]
        crew_snaps = [s for s in h_snaps if s.source == "crew_report"]

        latest_fm = max(feed_manual_snaps, key=lambda s: (s.observed_at, s.received_at), default=None)
        latest_crew = max(crew_snaps, key=lambda s: (s.observed_at, s.received_at), default=None)

        age_fm_min: float | None = None
        if latest_fm is not None:
            age_fm_min = max(0.0, (now - latest_fm.observed_at).total_seconds() / 60.0)

        # Active holds for this hospital
        hold_counts: dict[str, int] = {}
        for hold in holds:
            if hold.hospital_id == h.id and hold.expires_at > now:
                hold_counts[hold.resource] = hold_counts.get(hold.resource, 0) + 1

        # Step 3: Fresh-zero filter (using observed values before holds, feed/manual only)
        fresh_zero_res = None
        if latest_fm is not None and age_fm_min is not None:
            for r_req in hard_res:
                if isinstance(r_req, list):
                    all_fz = True
                    for sub in r_req:
                        ttl = float(ttls.get(_ttl_key(sub), 10.0))
                        val = _extract_raw_value(latest_fm, sub)
                        if not (age_fm_min <= ttl and _is_zero_value(val)):
                            all_fz = False
                            break
                    if all_fz:
                        fresh_zero_res = "|".join(r_req)
                        break
                else:
                    ttl = float(ttls.get(_ttl_key(r_req), 10.0))
                    val = _extract_raw_value(latest_fm, r_req)
                    if age_fm_min <= ttl and _is_zero_value(val):
                        fresh_zero_res = r_req
                        break

        if fresh_zero_res is not None:
            rejected.append(RejectedHospital(
                hospital_id=h.id, hospital_name=h.name,
                reason_code=f"RESOURCE_UNAVAILABLE:{fresh_zero_res}",
                detail=f"Fresh observation reported {fresh_zero_res} unavailable",
            ))
            continue

        # Step 4: Estimate P_ready
        def eval_single(res_name: str) -> tuple[float, bool, bool]:
            ttl = float(ttls.get(_ttl_key(res_name), 10.0))
            pi = _get_prior(config, h.tier, now, res_name)
            if latest_fm is None or age_fm_min is None:
                return pi, False, False
            raw_val = _extract_raw_value(latest_fm, res_name)
            if raw_val is None or age_fm_min > stale_mult * ttl:
                return pi, False, False
            eff_val = raw_val
            if isinstance(raw_val, int) and not isinstance(raw_val, bool):
                eff_val = max(0, raw_val - hold_counts.get(res_name, 0))
            p_obs = _p_obs_for_value(eff_val, config)
            w = math.exp(-age_fm_min / ttl)
            p_val = w * p_obs + (1.0 - w) * pi
            return p_val, (age_fm_min <= ttl), True

        def eval_req(req: Any) -> tuple[float, bool, bool]:
            if isinstance(req, list):
                res = [eval_single(sub) for sub in req]
                p_comb = 1.0
                for p_s, _, _ in res:
                    p_comb *= (1.0 - p_s)
                p_comb = 1.0 - p_comb
                return p_comb, any(f for _, f, _ in res), any(o for _, _, o in res)
            return eval_single(req)

        hard_evals = [eval_req(r) for r in hard_res]
        p_hard = 1.0
        for p_val, _, _ in hard_evals:
            p_hard *= p_val

        if soft_res:
            soft_evals = [eval_req(s) for s in soft_res]
            p_soft_mean = sum(p for p, _, _ in soft_evals) / len(soft_evals)
            p_ready = p_hard * (1.0 - lambda_soft * (1.0 - p_soft_mean))
        else:
            p_ready = p_hard

        crew_active = False
        if latest_crew is not None and latest_crew.crew_unavailable_report:
            age_crew = max(0.0, (now - latest_crew.observed_at).total_seconds() / 60.0)
            ttl_crew = float(ttls.get("crew_report", 20.0))
            if age_crew <= ttl_crew:
                crew_active = True
                w_crew = math.exp(-age_crew / ttl_crew)
                p_crew = float(config.get("p_obs", {}).get("crew_report_unavailable", 0.05))
                p_ready = p_ready * (w_crew * p_crew + (1.0 - w_crew) * 1.0)

        all_hard_fresh = bool(hard_evals) and all(f for _, f, _ in hard_evals) and not crew_active
        any_hard_obs = any(o for _, _, o in hard_evals) or crew_active
        if all_hard_fresh:
            conf = "high"
        elif any_hard_obs:
            conf = "medium"
        else:
            conf = "low"

        # Step 5: Route and T_alt
        route_res = router.route(case.origin, LatLon(lat=h.lat, lon=h.lon), closures, clock, monsoon=monsoon)
        alt_times = [
            router.travel_time_between(h, other, closures, clock, monsoon=monsoon)
            for other in step1_passed
            if other.id != h.id
        ]
        t_alt = min(alt_times) if alt_times else no_alt_pen

        eta_eff = route_res.eta_p50_min + kappa * (route_res.eta_p90_min - route_res.eta_p50_min)
        expected_time = eta_eff + (1.0 - p_ready) * (delay_d + t_alt)

        warnings = list(route_res.warnings)
        if not any_hard_obs:
            warnings.append("No live data")

        reasons = [f"Expected time {expected_time:.1f} min; P_ready {p_ready:.2f}"]
        candidates.append((
            h, expected_time, route_res.eta_p50_min, route_res.eta_p90_min,
            p_ready, conf, reasons, warnings, route_res.geometry, age_fm_min,
        ))

    candidates.sort(key=lambda c: (round(c[1], 9), -round(c[4], 9), round(c[3], 9), c[0].id))

    ranked = [
        RankedHospital(
            hospital_id=c[0].id,
            hospital_name=c[0].name,
            expected_time_to_care_min=c[1],
            eta_p50=c[2],
            eta_p90=c[3],
            p_ready=c[4],
            confidence=c[5],  # type: ignore[arg-type]
            reasons=c[6],
            warnings=c[7],
            route_geometry=c[8],
            data_age_min=c[9],
            feed_type=c[0].feed_type,
            provenance="simulated",
        )
        for c in candidates[:3]
    ]

    # Nearest ED list (always present)
    ed_list: list[NearestED] = []
    for h in hospitals:
        if "ed_24x7" in h.capabilities:
            rr = router.route(case.origin, LatLon(lat=h.lat, lon=h.lon), closures, clock, monsoon=monsoon)
            ed_list.append(NearestED(
                hospital_id=h.id,
                hospital_name=h.name,
                eta_p50=rr.eta_p50_min,
                distance_km=rr.distance_km,
                route_geometry=rr.geometry,
            ))
    ed_list.sort(key=lambda e: (round(e.eta_p50, 9), e.hospital_id))

    degraded = len(ranked) == 0
    degraded_reason = "NO_CAPABLE_HOSPITAL" if degraded else None

    return Recommendation(
        case_id=case.id,
        computed_at=now,
        degraded=degraded,
        degraded_reason=degraded_reason,
        backends=BackendDisclosure(
            routing="estimated",
            traffic_model_version=str(config.get("traffic_profile", {}).get("version", "0.1.0")),
            assumptions_hash=str(config.get("assumptions_hash", "")),
        ),
        ranked=ranked,
        rejected=rejected,
        nearest_ed=ed_list[0] if ed_list else None,
        nearest_eds=ed_list,
        provenance="derived",
    )
