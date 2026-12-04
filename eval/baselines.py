"""Baseline policies (B0 Nearest ED, B1 Static Capability-Matched) and ground-truth outcome evaluator."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from backend.clock import SimulatedClock
from backend.matching.engine import rank
from backend.models import Case, ClosureZone, Hospital, LatLon, ReadinessSnapshot, RouteResult
from backend.routing.router import HybridRouter
from simulator.world import HospitalTruth, WorldSimulator


@dataclass
class DecisionOutcome:
    policy: str
    case_id: str
    chosen_hospital_id: str
    predicted_eta_p50: float
    predicted_eta_p90: float
    true_travel_time_min: float
    true_time_to_care_min: float
    mismatch: bool
    secondary_transfer: bool
    eta_abs_error: float
    within_p90: bool


def precompute_routes(
    case: Case,
    hospitals: list[Hospital],
    closures: list[ClosureZone],
    clock: SimulatedClock,
    router: HybridRouter,
    monsoon: bool,
) -> dict[str, RouteResult]:
    return {
        h.id: router.route(case.origin, LatLon(lat=h.lat, lon=h.lon), closures, clock, monsoon=monsoon)
        for h in hospitals
    }


def _check_static_capability_match(
    hospital: Hospital,
    condition: str,
    config: dict[str, Any],
) -> bool:
    req = (config.get("condition_requirements") or {}).get(condition) or {}
    for cap_req in req.get("hard_capabilities", []):
        if isinstance(cap_req, list):
            if not any(c in hospital.capabilities for c in cap_req):
                return False
        elif cap_req not in hospital.capabilities:
            return False
    return True


def select_b0_nearest_ed(
    hospitals: list[Hospital],
    routes: dict[str, RouteResult],
) -> str:
    """B0: Nearest ED by estimated travel time (ETA p50), ignoring capabilities & readiness."""
    best = min(hospitals, key=lambda h: (routes[h.id].eta_p50_min, h.id))
    return best.id


def select_b1_static_matched(
    case: Case,
    hospitals: list[Hospital],
    routes: dict[str, RouteResult],
    config: dict[str, Any],
) -> str:
    """B1: Closest hospital satisfying static capability requirements, ignoring live readiness & holds."""
    matched = [h for h in hospitals if _check_static_capability_match(h, case.condition, config)]
    pool = matched if matched else hospitals
    best = min(pool, key=lambda h: (routes[h.id].eta_p50_min, h.id))
    return best.id


def select_readyroute(
    case: Case,
    hospitals: list[Hospital],
    snapshots: dict[str, list[ReadinessSnapshot]],
    closures: list[ClosureZone],
    clock: SimulatedClock,
    router: HybridRouter,
    config: dict[str, Any],
    monsoon: bool,
) -> tuple[str, float, float]:
    """ReadyRoute 7-step time-to-care policy."""
    rec = rank(
        case=case,
        hospitals=hospitals,
        snapshots=snapshots,
        holds=[],
        closures=closures,
        clock=clock,
        router=router,
        config=config,
        monsoon=monsoon,
    )
    if rec.ranked:
        top = rec.ranked[0]
        return top.hospital_id, top.eta_p50, top.eta_p90
    if rec.nearest_ed:
        return rec.nearest_ed.hospital_id, rec.nearest_ed.eta_p50, rec.nearest_ed.eta_p50 * 1.25
    fallback = min(hospitals, key=lambda h: h.id)
    return fallback.id, 20.0, 25.0


def is_ground_truth_ready(
    truth: HospitalTruth,
    condition: str,
    config: dict[str, Any],
) -> bool:
    """Evaluate hidden ground truth at hospital arrival."""
    h = truth.hospital
    if not _check_static_capability_match(h, condition, config):
        return False

    req = (config.get("condition_requirements") or {}).get(condition) or {}
    for eq in req.get("required_equipment", []):
        if eq == "ct_available" and not truth.ct_available:
            return False
        if eq == "cath_lab_ready" and not truth.cath_lab_ready:
            return False
        if eq == "trauma_team_on_duty" and not truth.trauma_team_on_duty:
            return False

    spec = req.get("required_specialist")
    if spec and not truth.specialists_on_duty.get(spec, False):
        return False

    bed_field = req.get("required_bed_field", "ed_beds_free")
    if bed_field == "icu_beds_free" and truth.icu_beds_free <= 0:
        return False
    if bed_field == "ed_beds_free" and truth.ed_beds_free <= 0:
        return False

    return True


def evaluate_decision(
    policy: str,
    case: Case,
    chosen_id: str,
    pred_p50: float,
    pred_p90: float,
    routes: dict[str, RouteResult],
    sim: WorldSimulator,
    router: HybridRouter,
    closures: list[ClosureZone],
    clock: SimulatedClock,
    config: dict[str, Any],
    monsoon: bool,
) -> DecisionOutcome:
    hospital_by_id = {h.id: h for h in sim.hospitals}
    chosen_h = hospital_by_id[chosen_id]
    chosen_loc = LatLon(lat=chosen_h.lat, lon=chosen_h.lon)
    true_tt = sim.true_travel_time_min(case.origin, chosen_loc, clock.now(), monsoon=monsoon)
    # Apply ground-truth closure delay if route crossed an active closed zone
    if routes[chosen_id].crosses_closure:
        true_tt += 15.0

    truth = sim.get_truth(chosen_id)
    ready = is_ground_truth_ready(truth, case.condition, config)

    if ready:
        time_to_care = true_tt
        mismatch = False
        secondary = False
    else:
        mismatch = True
        secondary = True
        handover_delay = float(config.get("discovery_handover_delay_min", 10.0))
        no_alt_penalty = float(config.get("no_alternative_penalty_min", 30.0))

        # Nearest ground-truth-ready alternative hospital
        alts = [
            h
            for h in sim.hospitals
            if h.id != chosen_id and is_ground_truth_ready(sim.get_truth(h.id), case.condition, config)
        ]
        if alts:
            best_alt_tt = min(
                sim.true_travel_time_min(chosen_loc, LatLon(lat=alt.lat, lon=alt.lon), clock.now(), monsoon=monsoon)
                for alt in alts
            )
            time_to_care = true_tt + handover_delay + best_alt_tt
        else:
            time_to_care = true_tt + handover_delay + no_alt_penalty

    return DecisionOutcome(
        policy=policy,
        case_id=case.id,
        chosen_hospital_id=chosen_id,
        predicted_eta_p50=pred_p50,
        predicted_eta_p90=pred_p90,
        true_travel_time_min=true_tt,
        true_time_to_care_min=time_to_care,
        mismatch=mismatch,
        secondary_transfer=secondary,
        eta_abs_error=abs(pred_p50 - true_tt),
        within_p90=(true_tt <= pred_p90),
    )


def corrupt_snapshots(
    snapshots: dict[str, list[ReadinessSnapshot]],
    mode: str,
    clock: SimulatedClock,
    rng_seed: int,
    noise_rate: float = 0.45,
    stale_minutes: int = 95,
) -> dict[str, list[ReadinessSnapshot]]:
    """Produce modified observation snapshots for adverse scenario testing."""
    import random
    from datetime import timedelta

    if mode == "all_feeds_down":
        return {hid: [] for hid in snapshots}

    if mode == "stale_only":
        stale_ts = clock.now() - timedelta(minutes=stale_minutes)
        out: dict[str, list[ReadinessSnapshot]] = {}
        for hid, snaps in snapshots.items():
            out[hid] = [s.model_copy(update={"observed_at": stale_ts}) for s in snaps]
        return out

    if mode == "high_noise":
        rng = random.Random(rng_seed)
        out = {}
        for hid, snaps in snapshots.items():
            new_snaps: list[ReadinessSnapshot] = []
            for s in snaps:
                if rng.random() < noise_rate:
                    # Optimistic false availability noise
                    new_snaps.append(
                        s.model_copy(
                            update={
                                "icu_beds_free": 4,
                                "ed_beds_free": 6,
                                "ct_available": True,
                                "cath_lab_ready": True,
                                "trauma_team_on_duty": True,
                            }
                        )
                    )
                else:
                    new_snaps.append(copy.deepcopy(s))
            out[hid] = new_snaps
        return out

    return snapshots
