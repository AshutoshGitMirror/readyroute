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
    RouteResult,
)


def _haversine_km(a: LatLon, b: LatLon) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp = math.radians(b.lat - a.lat)
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(h), math.sqrt(1 - h))


class _FallbackDistanceRouter:
    """Minimal fallback used only when rank() is invoked without a router before M4 or on router failure."""

    def route(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> RouteResult:
        dist_km = _haversine_km(origin, destination) * 1.25
        speed = 24.0 if not monsoon else 17.0
        p50 = max(2.0, (dist_km / speed) * 60.0)
        p90 = p50 * (1.35 if monsoon else 1.20)
        return RouteResult(
            eta_p50_min=p50,
            eta_p90_min=p90,
            distance_km=dist_km,
            geometry=[[origin.lon, origin.lat], [destination.lon, destination.lat]],
            backend="estimated",
        )

    def travel_time_between(
        self,
        h1: Hospital,
        h2: Hospital,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> float:
        return self.route(
            LatLon(lat=h1.lat, lon=h1.lon),
            LatLon(lat=h2.lat, lon=h2.lon),
            closures,
            clock,
            monsoon=monsoon,
        ).eta_p50_min


def _normalize_snapshots(
    snapshots: dict[str, list[ReadinessSnapshot]] | dict[str, ReadinessSnapshot] | list[ReadinessSnapshot],
) -> dict[str, list[ReadinessSnapshot]]:
    grouped: dict[str, list[ReadinessSnapshot]] = {}
    if isinstance(snapshots, list):
        for snap in snapshots:
            grouped.setdefault(snap.hospital_id, []).append(snap)
    elif isinstance(snapshots, dict):
        for hid, item in snapshots.items():
            grouped[hid] = list(item) if isinstance(item, list) else [item]
    return grouped


def _aggregate_blood(blood: dict[str, str | None]) -> str | None:
    non_null = [blood.get(g) for g in BLOOD_GROUPS if blood.get(g) is not None]
    if not non_null:
        return None
    if "ok" in non_null:
        return "ok"
    if "low" in non_null:
        return "low"
    return "out"


def _ttl_key(resource_name: str) -> str:
    if resource_name in ("cardiology", "neurology", "neurosurgery", "obstetrics", "ortho"):
        return "specialists_on_duty"
    return resource_name


def _get_prior(config: dict[str, Any], tier: str, now: datetime, resource_name: str) -> float:
    priors = config.get("priors", {})
    tier_priors = priors.get(tier, priors.get("default", {}))
    period = "night" if (now.hour < 7 or now.hour >= 22) else "day"
    day_type = "weekend" if now.weekday() >= 5 else "weekday"
    for candidate in (
        tier_priors.get(f"{day_type}_{period}", {}),
        tier_priors.get(period, {}),
        tier_priors,
    ):
        if isinstance(candidate, dict) and resource_name in candidate:
            return float(candidate[resource_name])
    return 0.5


def _extract_value(snap: ReadinessSnapshot, resource_name: str) -> Any:
    if resource_name in ("icu_beds_free", "ventilators_free", "ed_beds_free", "ct_available", "cath_lab_ready", "trauma_team_on_duty"):
        return getattr(snap, resource_name)
    if resource_name in ("cardiology", "neurology", "neurosurgery", "obstetrics", "ortho"):
        return getattr(snap.specialists_on_duty, resource_name)
    if resource_name == "blood":
        return _aggregate_blood(snap.blood)
    return None


def _is_zero(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val is False
    if isinstance(val, (int, float)):
        return val <= 0
    if isinstance(val, str):
        return val == "out"
    return False


def _p_obs(val: Any, config: dict[str, Any]) -> float:
    cfg = config.get("p_obs", {})
    if isinstance(val, bool):
        return float(cfg.get("bool_true", 0.95) if val else cfg.get("bool_false", 0.02))
    if isinstance(val, (int, float)):
        if val >= 2:
            return float(cfg.get("count_ge_2", 0.95))
        if val == 1:
            return float(cfg.get("count_eq_1", 0.75))
        return float(cfg.get("count_eq_0", 0.02))
    if isinstance(val, str):
        if val == "ok":
            return float(cfg.get("blood_ok", 0.95))
        if val == "low":
            return float(cfg.get("blood_low", 0.75))
        return float(cfg.get("blood_out", 0.02))
    return 0.5


def rank(
    case: Case,
    hospitals: list[Hospital],
    snapshots: dict[str, list[ReadinessSnapshot]] | dict[str, ReadinessSnapshot] | list[ReadinessSnapshot],
    holds: list[Hold],
    closures: list[ClosureZone],
    clock: Clock,
    config: dict[str, Any],
    router: Router | None = None,
    monsoon: bool = False,
) -> Recommendation:
    """
    Deterministic 7-step capability + readiness + travel-time matching engine (Section 11).
    Never reads system clock; uses `clock.now()` exclusively.
    """
    now = clock.now()
    active_router: Router = router if router is not None else _FallbackDistanceRouter()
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
    step1_capable: list[Hospital] = []

    # Step 1: Hard capability & diversion exclusion filter
    for h in sorted(hospitals, key=lambda x: x.id):
        if h.id in case.excluded_hospital_ids:
            rejected.append(
                RejectedHospital(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    reason_code="EXCLUDED_DIVERSION",
                    detail="Hospital excluded due to prior diversion on this case",
                )
            )
            continue

        missing_cap: str | None = None
        for req in hard_caps:
            if isinstance(req, list):
                if not any(c in h.capabilities for c in req):
                    missing_cap = "|".join(req)
                    break
            elif req not in h.capabilities:
                missing_cap = req
                break

        if missing_cap is not None:
            rejected.append(
                RejectedHospital(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    reason_code=f"MISSING_CAPABILITY:{missing_cap}",
                    detail=f"Lacks required capability {missing_cap}",
                )
            )
            continue

        step1_capable.append(h)

    candidates: list[
        tuple[Hospital, float, float, float, float, str, list[str], list[str], list[list[float]], float | None, RouteResult]
    ] = []

    for h in step1_capable:
        h_snaps = [s for s in snaps_by_hosp.get(h.id, []) if s.observed_at <= now]
        fm_snaps = [s for s in h_snaps if s.source in ("feed", "manual")]
        crew_snaps = [s for s in h_snaps if s.source == "crew_report"]

        latest_fm = max(fm_snaps, key=lambda s: (s.observed_at, s.received_at), default=None)
        latest_crew = max(crew_snaps, key=lambda s: (s.observed_at, s.received_at), default=None)

        age_fm_min: float | None = None
        if latest_fm is not None:
            age_fm_min = max(0.0, (now - latest_fm.observed_at).total_seconds() / 60.0)

        # Step 2: Count active soft holds for this hospital
        hold_counts: dict[str, int] = {}
        for hold in holds:
            if hold.hospital_id == h.id and hold.expires_at > now:
                hold_counts[hold.resource] = hold_counts.get(hold.resource, 0) + 1

        # Step 3: Fresh-zero rejection (pre-hold observed values from feed/manual only)
        fresh_zero_res: str | None = None
        if latest_fm is not None and age_fm_min is not None:
            for req in hard_res:
                if isinstance(req, list):
                    all_zero = True
                    for sub in req:
                        ttl = float(ttls.get(_ttl_key(sub), 10.0))
                        val = _extract_value(latest_fm, sub)
                        if not (age_fm_min <= ttl and _is_zero(val)):
                            all_zero = False
                            break
                    if all_zero:
                        fresh_zero_res = "|".join(req)
                        break
                else:
                    ttl = float(ttls.get(_ttl_key(req), 10.0))
                    val = _extract_value(latest_fm, req)
                    if age_fm_min <= ttl and _is_zero(val):
                        fresh_zero_res = req
                        break

        if fresh_zero_res is not None:
            rejected.append(
                RejectedHospital(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    reason_code=f"RESOURCE_UNAVAILABLE:{fresh_zero_res}",
                    detail=f"Fresh observation reported {fresh_zero_res} unavailable",
                )
            )
            continue

        # Step 4: Staleness-decayed readiness probability P_ready
        def eval_single(res_name: str) -> tuple[float, bool, bool]:
            ttl = float(ttls.get(_ttl_key(res_name), 10.0))
            prior = _get_prior(config, h.tier, now, res_name)
            if latest_fm is None or age_fm_min is None:
                return prior, False, False
            raw_val = _extract_value(latest_fm, res_name)
            if raw_val is None or age_fm_min > stale_mult * ttl:
                return prior, False, False
            eff_val = raw_val
            if isinstance(raw_val, int) and not isinstance(raw_val, bool):
                eff_val = max(0, raw_val - hold_counts.get(res_name, 0))
            p_obs = _p_obs(eff_val, config)
            w = math.exp(-age_fm_min / ttl)
            p_val = w * p_obs + (1.0 - w) * prior
            return p_val, (age_fm_min <= ttl), True

        def eval_req(req: Any) -> tuple[float, bool, bool]:
            if isinstance(req, list):
                sub_evals = [eval_single(sub) for sub in req]
                p_none = 1.0
                for p_s, _, _ in sub_evals:
                    p_none *= 1.0 - p_s
                return 1.0 - p_none, any(f for _, f, _ in sub_evals), any(o for _, _, o in sub_evals)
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
                p_ready *= w_crew * p_crew + (1.0 - w_crew) * 1.0

        all_hard_fresh = bool(hard_evals) and all(f for _, f, _ in hard_evals) and not crew_active
        any_hard_obs = any(o for _, _, o in hard_evals) or crew_active
        if all_hard_fresh:
            confidence = "high"
        elif any_hard_obs:
            confidence = "medium"
        else:
            confidence = "low"

        # Step 5: Route ETA and fallback T_alt to next capable hospital
        route_res = active_router.route(case.origin, LatLon(lat=h.lat, lon=h.lon), closures, clock, monsoon=monsoon)
        alt_times = [
            active_router.travel_time_between(h, other, closures, clock, monsoon=monsoon)
            for other in step1_capable
            if other.id != h.id
        ]
        t_alt = min(alt_times) if alt_times else no_alt_pen

        # Step 6: Expected Time to Definitive Care objective
        eta_eff = route_res.eta_p50_min + kappa * (route_res.eta_p90_min - route_res.eta_p50_min)
        expected_time = eta_eff + (1.0 - p_ready) * (delay_d + t_alt)

        warnings = list(route_res.warnings)
        if not any_hard_obs:
            warnings.append("No live data")
        if crew_active:
            warnings.append("Recent crew unavailability report")
        if hold_counts:
            warnings.append(f"Active soft hold(s): {sum(hold_counts.values())}")

        reasons = [
            f"Expected time to care {expected_time:.1f} min (ETA {route_res.eta_p50_min:.0f}-{route_res.eta_p90_min:.0f} min)",
            f"Readiness P_ready {p_ready:.2f} ({confidence} confidence)",
            f"Fallback transfer T_alt {t_alt:.1f} min",
        ]

        candidates.append(
            (
                h,
                expected_time,
                route_res.eta_p50_min,
                route_res.eta_p90_min,
                p_ready,
                confidence,
                reasons,
                warnings,
                route_res.geometry,
                age_fm_min,
                route_res,
            )
        )

    # Step 7: Deterministic sort + top 3 + always-present nearest ED fallback list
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

    ed_list: list[NearestED] = []
    routing_backend_used = candidates[0][10].backend if candidates else "estimated"
    traffic_version = (
        candidates[0][10].traffic_model_version
        if candidates and candidates[0][10].traffic_model_version
        else str(config.get("traffic_profile", {}).get("version", "0.1.0"))
    )

    for h in sorted(hospitals, key=lambda x: x.id):
        if "ed_24x7" in h.capabilities:
            rr = active_router.route(case.origin, LatLon(lat=h.lat, lon=h.lon), closures, clock, monsoon=monsoon)
            if not candidates:
                routing_backend_used = rr.backend
                if rr.traffic_model_version:
                    traffic_version = rr.traffic_model_version
            ed_list.append(
                NearestED(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    eta_p50=rr.eta_p50_min,
                    distance_km=rr.distance_km,
                    route_geometry=rr.geometry,
                )
            )
    ed_list.sort(key=lambda e: (round(e.eta_p50, 9), e.hospital_id))

    degraded = len(ranked) == 0
    degraded_reason = "NO_CAPABLE_HOSPITAL" if degraded else None

    return Recommendation(
        case_id=case.id,
        computed_at=now,
        degraded=degraded,
        degraded_reason=degraded_reason,
        backends=BackendDisclosure(
            routing=routing_backend_used,
            traffic_model_version=traffic_version,
            assumptions_hash=str(config.get("assumptions_hash", "")),
        ),
        ranked=ranked,
        rejected=rejected,
        nearest_ed=ed_list[0] if ed_list else None,
        nearest_eds=ed_list,
        provenance="derived",
    )
