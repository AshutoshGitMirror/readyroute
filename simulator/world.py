from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from shapely.geometry import LineString, Polygon

from backend.clock import SimulatedClock
from backend.interfaces import ReadinessStore
from backend.models import (
    BLOOD_GROUPS,
    BloodStatus,
    ClosureZone,
    Hospital,
    LatLon,
    ReadinessSnapshot,
    SpecialistsOnDuty,
)


@dataclass
class HospitalTruth:
    hospital: Hospital
    icu_beds_cap: int
    icu_beds_free: int
    ventilators_cap: int
    ventilators_free: int
    ed_beds_cap: int
    ed_beds_free: int
    ct_available: bool
    cath_lab_ready: bool
    trauma_team_on_duty: bool
    specialists_on_duty: dict[str, bool] = field(default_factory=dict)
    blood: dict[str, BloodStatus] = field(default_factory=dict)
    next_feed_at: datetime | None = None
    last_observed_at: datetime | None = None


def _shift_bucket(now: datetime) -> str:
    # Convert UTC to IST (+5:30) for Mumbai shift patterns cleanly
    ist = now + timedelta(hours=5, minutes=30)
    if ist.weekday() >= 5:
        return "weekend"
    if 8 <= ist.hour < 20:
        return "weekday_day"
    return "weekday_night"


def _haversine_km(a: LatLon, b: LatLon) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp = math.radians(b.lat - a.lat)
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(h), math.sqrt(1 - h))


class WorldSimulator:
    """
    Simulated Mumbai emergency world keeping GROUND TRUTH strictly separate from
    OBSERVATIONS pushed into ReadinessStore.
    """

    def __init__(
        self,
        hospitals: list[Hospital],
        closures: list[ClosureZone],
        config: dict[str, Any],
        clock: SimulatedClock,
        store: ReadinessStore,
        seed: int = 2026,
        monsoon: bool = False,
    ) -> None:
        self.hospitals = sorted(hospitals, key=lambda h: h.id)
        self.closures = closures
        self.config = config
        self.clock = clock
        self.store = store
        self.seed = seed
        self.monsoon = monsoon
        self._rng = random.Random(seed)
        self._truth: dict[str, HospitalTruth] = {}
        self._init_truth()

    def _init_truth(self) -> None:
        now = self.clock.now()
        shift = _shift_bucket(now)
        for h in self.hospitals:
            if h.tier == "tertiary":
                icu_cap = self._rng.randint(8, 20)
                vent_cap = self._rng.randint(6, 14)
                ed_cap = self._rng.randint(12, 28)
            elif h.tier == "secondary":
                icu_cap = self._rng.randint(3, 8)
                vent_cap = self._rng.randint(2, 6)
                ed_cap = self._rng.randint(6, 14)
            else:
                icu_cap = self._rng.randint(1, 3) if "icu" in h.capabilities else 0
                vent_cap = self._rng.randint(0, 2) if "ventilation" in h.capabilities else 0
                ed_cap = self._rng.randint(3, 8)

            occ_base = 0.72 if shift == "weekday_day" else (0.78 if shift == "weekday_night" else 0.75)
            icu_free = max(0, min(icu_cap, round(icu_cap * (1.0 - occ_base + self._rng.uniform(-0.20, 0.25)))))
            vent_free = max(0, min(vent_cap, round(vent_cap * (1.0 - occ_base + self._rng.uniform(-0.18, 0.25)))))
            ed_free = max(0, min(ed_cap, round(ed_cap * (1.0 - occ_base + self._rng.uniform(-0.15, 0.30)))))

            ct_avail = ("ct_24x7" in h.capabilities) and (self._rng.random() < 0.90)
            cath_ready = ("cath_lab" in h.capabilities) and (self._rng.random() < (0.86 if shift == "weekday_day" else 0.72))
            trauma_duty = (bool({"trauma_l1", "trauma_l2"} & h.capabilities)) and (self._rng.random() < 0.85)

            spec_base = 0.85 if h.tier == "tertiary" else (0.58 if h.tier == "secondary" else 0.25)
            if shift != "weekday_day":
                spec_base *= 0.80
            specialists = {
                "cardiology": ("cardiology" in h.capabilities) and (self._rng.random() < spec_base),
                "neurology": ("stroke_unit" in h.capabilities) and (self._rng.random() < spec_base),
                "neurosurgery": ("trauma_l1" in h.capabilities) and (self._rng.random() < spec_base * 0.92),
                "obstetrics": ("obstetrics" in h.capabilities) and (self._rng.random() < min(0.95, spec_base + 0.08)),
                "ortho": (bool({"trauma_l1", "trauma_l2"} & h.capabilities)) and (self._rng.random() < spec_base),
            }

            blood: dict[str, BloodStatus] = {}
            for g in BLOOD_GROUPS:
                if "blood_bank" not in h.capabilities:
                    blood[g] = "out"
                else:
                    r = self._rng.random()
                    blood[g] = "ok" if r < 0.78 else ("low" if r < 0.94 else "out")

            # Initial schedule for Tier A/B/C observations
            if h.feed_type == "automated":
                offset_min = self._rng.randint(0, 4)
            elif h.feed_type == "manual":
                offset_min = self._rng.randint(5, 30)
            else:
                offset_min = 999999

            self._truth[h.id] = HospitalTruth(
                hospital=h,
                icu_beds_cap=icu_cap,
                icu_beds_free=icu_free,
                ventilators_cap=vent_cap,
                ventilators_free=vent_free,
                ed_beds_cap=ed_cap,
                ed_beds_free=ed_free,
                ct_available=ct_avail,
                cath_lab_ready=cath_ready,
                trauma_team_on_duty=trauma_duty,
                specialists_on_duty=specialists,
                blood=blood,
                next_feed_at=now - timedelta(minutes=offset_min) if h.feed_type != "none" else None,
            )

        # Emit initial baseline observations at t=0 for Tier A and Tier B
        self._emit_observations(force_initial=True)

    def get_truth(self, hospital_id: str) -> HospitalTruth:
        """Return hidden ground-truth state (for evaluation/outcome checks ONLY, never matching)."""
        return self._truth[hospital_id]

    def step(self, minutes: int = 1) -> list[ReadinessSnapshot]:
        """Advance simulated world by `minutes` in 1-minute ticks and emit Tier A/B observations."""
        emitted: list[ReadinessSnapshot] = []
        for _ in range(max(0, minutes)):
            self.clock.advance(timedelta(minutes=1))
            self._evolve_truth_one_minute()
            emitted.extend(self._emit_observations(force_initial=False))
        return emitted

    def _evolve_truth_one_minute(self) -> None:
        now = self.clock.now()
        shift = _shift_bucket(now)
        ist_hour = (now + timedelta(hours=5, minutes=30)).hour
        surge_bias = -0.04 if 10 <= ist_hour <= 22 else 0.04

        for truth in self._truth.values():
            h = truth.hospital
            # Bounded walks on bed counts
            for attr, cap_attr in (
                ("icu_beds_free", "icu_beds_cap"),
                ("ventilators_free", "ventilators_cap"),
                ("ed_beds_free", "ed_beds_cap"),
            ):
                cap = getattr(truth, cap_attr)
                if cap <= 0:
                    continue
                cur = getattr(truth, attr)
                # Mean-reverting discrete step
                target = max(0.0, min(float(cap), cap * (0.35 + surge_bias)))
                p_up = 0.10 + (0.06 if cur < target else -0.04)
                p_down = 0.10 + (0.06 if cur > target else -0.04)
                r = self._rng.random()
                if r < p_up and cur < cap:
                    setattr(truth, attr, cur + 1)
                elif r < p_up + p_down and cur > 0:
                    setattr(truth, attr, cur - 1)

            # Equipment / specialist Markov transitions
            if "ct_24x7" in h.capabilities:
                if truth.ct_available and self._rng.random() < 0.002:
                    truth.ct_available = False
                elif not truth.ct_available and self._rng.random() < 0.04:
                    truth.ct_available = True

            if "cath_lab" in h.capabilities:
                p_down = 0.003 if shift == "weekday_day" else 0.005
                if truth.cath_lab_ready and self._rng.random() < p_down:
                    truth.cath_lab_ready = False
                elif not truth.cath_lab_ready and self._rng.random() < 0.03:
                    truth.cath_lab_ready = True

            if {"trauma_l1", "trauma_l2"} & h.capabilities:
                if truth.trauma_team_on_duty and self._rng.random() < 0.003:
                    truth.trauma_team_on_duty = False
                elif not truth.trauma_team_on_duty and self._rng.random() < 0.04:
                    truth.trauma_team_on_duty = True

            for spec, cap_req in (
                ("cardiology", "cardiology"),
                ("neurology", "stroke_unit"),
                ("neurosurgery", "trauma_l1"),
                ("obstetrics", "obstetrics"),
            ):
                if cap_req in h.capabilities:
                    if truth.specialists_on_duty[spec] and self._rng.random() < 0.002:
                        truth.specialists_on_duty[spec] = False
                    elif not truth.specialists_on_duty[spec] and self._rng.random() < 0.02:
                        truth.specialists_on_duty[spec] = True

            if "blood_bank" in h.capabilities and self._rng.random() < 0.01:
                g = self._rng.choice(BLOOD_GROUPS)
                cur_b = truth.blood[g]
                if cur_b == "ok" and self._rng.random() < 0.3:
                    truth.blood[g] = "low"
                elif cur_b == "low":
                    truth.blood[g] = self._rng.choice(["ok", "out"])
                elif cur_b == "out" and self._rng.random() < 0.4:
                    truth.blood[g] = "low"

    def _emit_observations(self, force_initial: bool = False) -> list[ReadinessSnapshot]:
        now = self.clock.now()
        emitted: list[ReadinessSnapshot] = []
        for truth in self._truth.values():
            h = truth.hospital
            if h.feed_type == "none":
                continue

            should_emit = force_initial or (truth.next_feed_at is not None and now >= truth.next_feed_at)
            if not should_emit:
                continue

            # Occasional dropped update (stale burst)
            drop_prob = 0.03 if h.feed_type == "automated" else 0.10
            if not force_initial and self._rng.random() < drop_prob:
                cadence = self._rng.randint(3, 5) if h.feed_type == "automated" else self._rng.randint(18, 42)
                truth.next_feed_at = now + timedelta(minutes=cadence)
                continue

            if h.feed_type == "automated":
                obs_lag = self._rng.randint(0, 1)
                cadence = self._rng.randint(3, 5)
                source = "feed"
                noise = self._rng.choice([0, 0, 0, 0, -1, 1])
            else:
                obs_lag = self._rng.randint(1, 6)
                cadence = self._rng.randint(18, 42)
                source = "manual"
                noise = self._rng.choice([0, 0, -1, 1])

            observed_at = now - timedelta(minutes=obs_lag)
            snap = ReadinessSnapshot(
                hospital_id=h.id,
                observed_at=observed_at,
                received_at=now,
                source=source,  # type: ignore[arg-type]
                icu_beds_free=max(0, min(truth.icu_beds_cap, truth.icu_beds_free + noise)) if truth.icu_beds_cap > 0 else 0,
                ventilators_free=max(0, min(truth.ventilators_cap, truth.ventilators_free + noise)) if truth.ventilators_cap > 0 else 0,
                ed_beds_free=max(0, min(truth.ed_beds_cap, truth.ed_beds_free + noise)),
                ct_available=truth.ct_available if "ct_24x7" in h.capabilities else False,
                cath_lab_ready=truth.cath_lab_ready if "cath_lab" in h.capabilities else False,
                trauma_team_on_duty=truth.trauma_team_on_duty if ({"trauma_l1", "trauma_l2"} & h.capabilities) else False,
                specialists_on_duty=SpecialistsOnDuty(**truth.specialists_on_duty),
                blood=dict(truth.blood),
                crew_unavailable_report=False,
                provenance="simulated",
            )
            self.store.put(snap)
            emitted.append(snap)
            truth.last_observed_at = observed_at
            truth.next_feed_at = now + timedelta(minutes=cadence)

        return emitted

    def true_travel_time_min(
        self,
        origin: LatLon,
        destination: LatLon,
        now: datetime | None = None,
        monsoon: bool | None = None,
    ) -> float:
        """
        Compute ground-truth perturbed travel time (minutes), intentionally distinct
        from the router's estimated ETA so scenarios measure real estimation error.
        """
        t_now = now or self.clock.now()
        use_monsoon = self.monsoon if monsoon is None else monsoon
        tp = self.config.get("traffic_profile") or {}
        base_speed = float(tp.get("base_free_flow_speed_kmh", 36.0))
        hourly = tp.get("hourly_multipliers") or {}

        ist = t_now + timedelta(hours=5, minutes=30)
        hour_mult = float(hourly.get(str(ist.hour), hourly.get(ist.hour, 1.25)))
        if ist.weekday() >= 5:
            hour_mult *= float(tp.get("weekend_discount", 0.85))

        dist_km = _haversine_km(origin, destination) * 1.28  # Mumbai road detour factor
        base_min = max(2.0, (dist_km / base_speed) * 60.0)

        # Corridor multiplier
        mid_lon = (origin.lon + destination.lon) / 2.0
        mid_lat = (origin.lat + destination.lat) / 2.0
        corr_mult = 1.0
        for corr in tp.get("corridors", []):
            bbox = corr.get("bbox")
            if bbox and len(bbox) == 4:
                if bbox[0] <= mid_lon <= bbox[2] and bbox[1] <= mid_lat <= bbox[3]:
                    corr_mult = max(corr_mult, float(corr.get("peak_multiplier", 1.1)))
                    if use_monsoon:
                        corr_mult *= float(corr.get("monsoon_multiplier", 1.2)) / max(1.0, float(corr.get("peak_multiplier", 1.1)))

        monsoon_mult = float(tp.get("monsoon_factor_default", 1.38)) if use_monsoon else 1.0

        # Active closure penalty if straight/arterial corridor intersects a closed zone
        line = LineString([(origin.lon, origin.lat), (destination.lon, destination.lat)])
        closure_delay = 0.0
        for cz in self.closures:
            active = True
            if cz.active_from and t_now < cz.active_from:
                active = False
            if cz.active_until and t_now > cz.active_until:
                active = False
            if active and len(cz.polygon) >= 3:
                poly = Polygon(cz.polygon)
                if line.intersects(poly):
                    closure_delay += 12.0 if cz.level == "closed" else 4.0

        # Deterministic stochastic perturbation (seeded from world seed + time + endpoints)
        key = f"{self.seed}:{int(t_now.timestamp() // 60)}:{origin.lat:.4f},{origin.lon:.4f}->{destination.lat:.4f},{destination.lon:.4f}"
        h_int = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
        local_rng = random.Random(h_int)
        sigma = 0.22 if use_monsoon else 0.14
        jitter = math.exp(local_rng.gauss(0.0, sigma))

        return round(base_min * hour_mult * corr_mult * monsoon_mult * jitter + closure_delay, 2)

    def admit_patient(self, hospital_id: str, condition: str) -> tuple[bool, str | None]:
        """
        Check in hidden ground truth whether the patient can actually be treated on arrival,
        and decrement a bed if admitted. Returns (success, failure_reason_or_none).
        """
        truth = self._truth[hospital_id]
        req = (self.config.get("condition_requirements") or {}).get(condition) or {}
        hard_caps = req.get("hard_capabilities", [])
        for item in hard_caps:
            if isinstance(item, list):
                if not any(c in truth.hospital.capabilities for c in item):
                    return False, f"missing_capability:{item}"
            elif item not in truth.hospital.capabilities:
                return False, f"missing_capability:{item}"

        hard_res = req.get("hard_resources", [])
        for item in hard_res:
            if isinstance(item, list):
                ok_any = False
                for sub in item:
                    if self._truth_resource_ok(truth, sub):
                        ok_any = True
                        break
                if not ok_any:
                    return False, f"resource_zero:{item}"
            else:
                if not self._truth_resource_ok(truth, item):
                    return False, f"resource_zero:{item}"

        # Occupy resource in truth on successful admission
        if truth.icu_beds_free > 0 and condition in ("stroke", "heart_attack", "major_trauma", "cardiac_arrest", "other_critical"):
            truth.icu_beds_free -= 1
        elif truth.ed_beds_free > 0:
            truth.ed_beds_free -= 1
        return True, None

    @staticmethod
    def _truth_resource_ok(truth: HospitalTruth, res: str) -> bool:
        if res in ("icu_beds_free", "ventilators_free", "ed_beds_free"):
            return int(getattr(truth, res)) > 0
        if res in ("ct_available", "cath_lab_ready", "trauma_team_on_duty"):
            return bool(getattr(truth, res))
        if res in ("cardiology", "neurology", "neurosurgery", "obstetrics", "ortho"):
            return bool(truth.specialists_on_duty.get(res, False))
        if res == "blood":
            return any(v in ("ok", "low") for v in truth.blood.values())
        return True
