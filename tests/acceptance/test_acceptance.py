"""
Frozen Acceptance Tests A1, A1b, A2-A19 from ReadyRoute Agent Build Brief Section 16.
Written in M0 before implementation. DO NOT EDIT after M0.
"""
from __future__ import annotations

import copy
import glob
import hashlib
import logging
import math
import os
import random
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.clock import SimulatedClock
from backend.config import load_matching_config
from backend.matching.engine import rank
from backend.models import (
    BLOOD_GROUPS,
    Case,
    ClosureZone,
    Hold,
    Hospital,
    HospitalProvenance,
    LatLon,
    PreAlertPayload,
    ReadinessSnapshot,
    RouteResult,
    SpecialistsOnDuty,
)
from backend.routing.router import HybridRouter
from tests.acceptance.reference_scorer import reference_rank


ROOT = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# Helpers & deterministic fake router for pure matching tests
# ---------------------------------------------------------------------------

class StubbedDeterministicRouter:
    """Deterministic router for isolated matching unit tests (A1-A5, A7, A8, A19)."""

    def __init__(self, eta_map: dict[str, tuple[float, float]] | None = None, alt_map: dict[tuple[str, str], float] | None = None) -> None:
        self.eta_map = eta_map or {}
        self.alt_map = alt_map or {}

    def route(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: SimulatedClock,
        monsoon: bool = False,
    ) -> RouteResult:
        key = f"{destination.lat:.4f},{destination.lon:.4f}"
        if key in self.eta_map:
            p50, p90 = self.eta_map[key]
        else:
            dlat = (origin.lat - destination.lat) * 111.0
            dlon = (origin.lon - destination.lon) * 104.0
            dist = math.hypot(dlat, dlon) * 1.4
            p50 = max(2.0, dist / 30.0 * 60.0)
            p90 = p50 * 1.25
        return RouteResult(
            eta_p50_min=p50,
            eta_p90_min=p90,
            distance_km=p50 * 0.5,
            geometry=[[origin.lon, origin.lat], [destination.lon, destination.lat]],
            warnings=[],
            crosses_closure=False,
            backend="estimated",
            traffic_model_version="test",
            assumptions_hash="test",
        )

    def travel_time_between(
        self,
        h1: Hospital,
        h2: Hospital,
        closures: list[ClosureZone],
        clock: SimulatedClock,
        monsoon: bool = False,
    ) -> float:
        if (h1.id, h2.id) in self.alt_map:
            return self.alt_map[(h1.id, h2.id)]
        dlat = (h1.lat - h2.lat) * 111.0
        dlon = (h1.lon - h2.lon) * 104.0
        return max(2.0, math.hypot(dlat, dlon) * 1.4 / 30.0 * 60.0)


def _base_config() -> dict[str, Any]:
    return {
        "discovery_handover_delay_min": 10.0,
        "no_alternative_penalty_min": 30.0,
        "kappa_default": 0.5,
        "kappa_by_condition": {
            "stroke": 0.75,
            "heart_attack": 0.65,
            "major_trauma": 0.6,
            "pregnancy_childbirth": 0.6,
            "cardiac_arrest": 0.75,
            "other_critical": 0.5,
        },
        "lambda_soft": 0.15,
        "p_obs": {
            "count_ge_2": 0.95,
            "count_eq_1": 0.75,
            "count_eq_0": 0.02,
            "bool_true": 0.95,
            "bool_false": 0.02,
            "blood_ok": 0.95,
            "blood_low": 0.75,
            "blood_out": 0.02,
            "crew_report_unavailable": 0.05,
        },
        "ttl_minutes": {
            "icu_beds_free": 10.0,
            "ventilators_free": 10.0,
            "ed_beds_free": 10.0,
            "ct_available": 15.0,
            "cath_lab_ready": 15.0,
            "trauma_team_on_duty": 30.0,
            "specialists_on_duty": 30.0,
            "blood": 60.0,
            "crew_report": 20.0,
        },
        "stale_cutoff_multiplier": 3.0,
        "condition_requirements": {
            "stroke": {
                "hard_capabilities": ["ed_24x7", "ct_24x7", "stroke_unit"],
                "hard_resources": ["ct_available"],
                "soft_resources": ["neurology", "icu_beds_free"],
            },
            "heart_attack": {
                "hard_capabilities": ["ed_24x7", "cath_lab", "cardiology"],
                "hard_resources": ["cath_lab_ready"],
                "soft_resources": ["cardiology", "icu_beds_free"],
            },
            "major_trauma": {
                "hard_capabilities": ["ed_24x7", ["trauma_l1", "trauma_l2"], "ct_24x7", "blood_bank"],
                "hard_resources": ["trauma_team_on_duty", "blood"],
                "soft_resources": [["neurosurgery", "ortho"], "icu_beds_free"],
            },
            "pregnancy_childbirth": {
                "hard_capabilities": ["ed_24x7", "obstetrics", "blood_bank"],
                "hard_resources": ["obstetrics", "blood"],
                "soft_resources": [],
            },
            "cardiac_arrest": {
                "hard_capabilities": ["ed_24x7", "icu", "ventilation"],
                "hard_resources": [["ventilators_free", "icu_beds_free"]],
                "soft_resources": ["ed_beds_free"],
            },
            "other_critical": {
                "hard_capabilities": ["ed_24x7", "icu"],
                "hard_resources": ["icu_beds_free"],
                "soft_resources": ["ed_beds_free"],
            },
        },
        "priors": {
            "tertiary": {"weekday_day": {"ct_available": 0.9, "icu_beds_free": 0.6, "neurology": 0.85, "ed_beds_free": 0.8}},
            "secondary": {"weekday_day": {"ct_available": 0.6, "icu_beds_free": 0.4, "neurology": 0.3, "ed_beds_free": 0.7}},
            "primary": {"weekday_day": {"ct_available": 0.2, "icu_beds_free": 0.2, "neurology": 0.1, "ed_beds_free": 0.6}},
        },
        "traffic_profile": {"version": "test-0.1"},
        "assumptions_hash": "test-hash",
    }


def _make_hospital(
    hid: str,
    lat: float = 19.05,
    lon: float = 72.85,
    tier: str = "tertiary",
    caps: set[str] | None = None,
    feed_type: str = "automated",
) -> Hospital:
    return Hospital(
        id=hid,
        name=f"Test Hospital {hid}",
        lat=lat,
        lon=lon,
        ownership="public_bmc",
        tier=tier,  # type: ignore[arg-type]
        capabilities=caps if caps is not None else {"ed_24x7", "ct_24x7", "stroke_unit", "icu"},
        feed_type=feed_type,  # type: ignore[arg-type]
        provenance=HospitalProvenance(name_coords="simulated", capabilities="simulated"),
        source_ref="test-fixture",
    )


def _make_case(now: datetime, condition: str = "stroke", excluded: list[str] | None = None) -> Case:
    return Case(
        id="case-001",
        created_at=now,
        condition=condition,  # type: ignore[arg-type]
        age_band="adult",
        origin=LatLon(lat=19.01, lon=72.84),
        ambulance_ref="AMB-01",
        excluded_hospital_ids=excluded or [],
    )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_chromium(pw: Any) -> Any:
    try:
        return pw.chromium.launch(headless=True)
    except Exception:
        candidates = glob.glob(str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux*/chrome"))
        if candidates:
            return pw.chromium.launch(headless=True, executable_path=sorted(candidates)[-1])
        raise


# ---------------------------------------------------------------------------
# A1 - A19 Acceptance Tests
# ---------------------------------------------------------------------------

def test_a1_capability_beats_proximity() -> None:
    """A1: Stroke case; nearest hospital lacks stroke_unit; capable one is 8 min further."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    h_near = _make_hospital("H_NEAR", lat=19.0200, lon=72.8400, caps={"ed_24x7", "ct_24x7", "icu"})
    h_cap = _make_hospital("H_CAP", lat=19.0900, lon=72.8800, caps={"ed_24x7", "ct_24x7", "stroke_unit", "icu"})

    router = StubbedDeterministicRouter(eta_map={
        "19.0200,72.8400": (10.0, 12.0),
        "19.0900,72.8800": (18.0, 21.0),
    })
    snaps = {
        "H_CAP": ReadinessSnapshot(
            hospital_id="H_CAP", observed_at=now - timedelta(minutes=2), received_at=now,
            source="feed", ct_available=True, icu_beds_free=3,
            specialists_on_duty=SpecialistsOnDuty(neurology=True),
        ),
        "H_NEAR": ReadinessSnapshot(
            hospital_id="H_NEAR", observed_at=now - timedelta(minutes=2), received_at=now,
            source="feed", ct_available=True, icu_beds_free=3,
        ),
    }

    rec = rank(_make_case(now, "stroke"), [h_near, h_cap], snaps, [], [], clock, _base_config(), router=router)
    assert rec.ranked[0].hospital_id == "H_CAP"
    rej_codes = {r.hospital_id: r.reason_code for r in rec.rejected}
    assert rej_codes["H_NEAR"] == "MISSING_CAPABILITY:stroke_unit"


def test_a1b_worked_example() -> None:
    """A1b: Worked example from Section 11 with kappa=0 -> E(A)=23.4, E(B)=19.7, B ranks first."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    # Use distinct tiers so we can assign exact priors 0.4 and 0.9 with soft_resources=[]
    h_a = _make_hospital("H_A", lat=19.0300, lon=72.8500, tier="secondary", caps={"ed_24x7", "icu"})
    h_b = _make_hospital("H_B", lat=19.0600, lon=72.8600, tier="tertiary", caps={"ed_24x7", "icu"})

    cfg = _base_config()
    cfg["kappa"] = 0.0
    cfg["lambda_soft"] = 0.0
    cfg["condition_requirements"]["other_critical"]["soft_resources"] = []
    cfg["priors"]["secondary"]["weekday_day"]["icu_beds_free"] = 0.4
    cfg["priors"]["tertiary"]["weekday_day"]["icu_beds_free"] = 0.9

    router = StubbedDeterministicRouter(
        eta_map={"19.0300,72.8500": (12.0, 12.0), "19.0600,72.8600": (18.0, 18.0)},
        alt_map={("H_A", "H_B"): 9.0, ("H_B", "H_A"): 7.0},
    )

    rec = rank(_make_case(now, "other_critical"), [h_a, h_b], {}, [], [], clock, cfg, router=router)
    by_id = {r.hospital_id: r for r in rec.ranked}
    assert rec.ranked[0].hospital_id == "H_B"
    assert abs(by_id["H_A"].expected_time_to_care_min - 23.4) <= 0.05
    assert abs(by_id["H_B"].expected_time_to_care_min - 19.7) <= 0.05


def test_a2_fresh_zero_rejects() -> None:
    """A2: Hard resource reported 0 by feed 2 min ago (TTL 10) -> rejected with RESOURCE_UNAVAILABLE."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    h1 = _make_hospital("H1", caps={"ed_24x7", "icu"})
    h2 = _make_hospital("H2", lat=19.08, lon=72.88, caps={"ed_24x7", "icu"})

    snaps = {
        "H1": ReadinessSnapshot(
            hospital_id="H1", observed_at=now - timedelta(minutes=2), received_at=now,
            source="feed", icu_beds_free=0, ed_beds_free=2,
        ),
        "H2": ReadinessSnapshot(
            hospital_id="H2", observed_at=now - timedelta(minutes=2), received_at=now,
            source="feed", icu_beds_free=3, ed_beds_free=2,
        ),
    }

    rec = rank(_make_case(now, "other_critical"), [h1, h2], snaps, [], [], clock, _base_config(), router=StubbedDeterministicRouter())
    assert [r.hospital_id for r in rec.ranked] == ["H2"]
    assert any(r.hospital_id == "H1" and r.reason_code.startswith("RESOURCE_UNAVAILABLE") for r in rec.rejected)


def test_a3_unknown_is_not_zero() -> None:
    """A3: No observation exists -> not rejected, confidence Low, warning 'No live data'."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    h1 = _make_hospital("H1", caps={"ed_24x7", "ct_24x7", "stroke_unit"}, feed_type="none")

    rec = rank(_make_case(now, "stroke"), [h1], {}, [], [], clock, _base_config(), router=StubbedDeterministicRouter())
    assert len(rec.ranked) == 1
    assert rec.ranked[0].hospital_id == "H1"
    assert rec.ranked[0].confidence == "low"
    assert any("No live data" in w for w in rec.ranked[0].warnings)
    assert len(rec.rejected) == 0


def test_a4_staleness_decay() -> None:
    """A4: Ages 0, 1, 2, 4 * TTL move P_ready monotonically toward prior and equal prior at 4*TTL."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    cfg = _base_config()
    cfg["lambda_soft"] = 0.0
    cfg["condition_requirements"]["other_critical"]["soft_resources"] = []
    cfg["priors"]["tertiary"]["weekday_day"]["icu_beds_free"] = 0.5
    ttl = float(cfg["ttl_minutes"]["icu_beds_free"])
    h1 = _make_hospital("H1", tier="tertiary", caps={"ed_24x7", "icu"})

    p_values: list[float] = []
    for mult in (0.0, 1.0, 2.0, 4.0):
        snap = ReadinessSnapshot(
            hospital_id="H1",
            observed_at=now - timedelta(minutes=mult * ttl),
            received_at=now,
            source="feed",
            icu_beds_free=4,
        )
        rec = rank(_make_case(now, "other_critical"), [h1], {"H1": snap}, [], [], clock, cfg, router=StubbedDeterministicRouter())
        p_values.append(rec.ranked[0].p_ready)

    assert p_values[0] > p_values[1] > p_values[2] > p_values[3]
    assert abs(p_values[3] - 0.5) < 1e-6


@given(age_mult=st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False))
@settings(max_examples=50)
def test_a4_staleness_decay_property(age_mult: float) -> None:
    """A4 property test over random ages: P_ready lies monotonically between prior and observed p_obs."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    cfg = _base_config()
    cfg["lambda_soft"] = 0.0
    cfg["condition_requirements"]["other_critical"]["soft_resources"] = []
    prior = 0.5
    cfg["priors"]["tertiary"]["weekday_day"]["icu_beds_free"] = prior
    ttl = float(cfg["ttl_minutes"]["icu_beds_free"])
    h1 = _make_hospital("H1", tier="tertiary", caps={"ed_24x7", "icu"})
    snap = ReadinessSnapshot(
        hospital_id="H1",
        observed_at=now - timedelta(minutes=age_mult * ttl),
        received_at=now,
        source="feed",
        icu_beds_free=4,
    )
    rec = rank(_make_case(now, "other_critical"), [h1], {"H1": snap}, [], [], clock, cfg, router=StubbedDeterministicRouter())
    p = rec.ranked[0].p_ready
    if age_mult > 3.0:
        assert abs(p - prior) < 1e-6
    else:
        assert prior - 1e-9 <= p <= 0.95 + 1e-9


def test_a5_determinism() -> None:
    """A5: Same inputs, clock, and snapshot run 100 times give byte-identical Recommendation JSON."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    cfg = _base_config()
    hospitals = [
        _make_hospital("H1", lat=19.02, lon=72.84),
        _make_hospital("H2", lat=19.06, lon=72.87),
        _make_hospital("H3", lat=19.10, lon=72.89),
    ]
    snaps = {
        "H1": ReadinessSnapshot(hospital_id="H1", observed_at=now - timedelta(minutes=1), received_at=now, source="feed", ct_available=True, icu_beds_free=2),
        "H2": ReadinessSnapshot(hospital_id="H2", observed_at=now - timedelta(minutes=4), received_at=now, source="manual", ct_available=True, icu_beds_free=1),
    }
    router = StubbedDeterministicRouter()
    case = _make_case(now, "stroke")

    baseline_json = rank(case, hospitals, snaps, [], [], clock, cfg, router=router).model_dump_json()
    for _ in range(99):
        assert rank(case, hospitals, snaps, [], [], clock, cfg, router=router).model_dump_json() == baseline_json


def test_a6_diversion() -> None:
    """A6: Hospital H1 sends Cannot accept -> <2s re-rank excludes H1, pre-alerts H2, records crew_report."""
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)

    resp = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "adult",
        "origin": {"lat": 19.0176, "lon": 72.8562},
        "ambulance_ref": "AMB-101",
    })
    assert resp.status_code == 200
    data = resp.json()
    case_id = data["case"]["id"]
    h1_id = data["recommendation"]["ranked"][0]["hospital_id"]

    go_resp = client.post(f"/api/cases/{case_id}/actions", json={"action": "go", "hospital_id": h1_id})
    assert go_resp.status_code == 200

    t0 = time.monotonic()
    div_resp = client.post(
        f"/api/cases/{case_id}/hospital-response",
        headers={"X-Role": "hospital", "X-Hospital-Id": h1_id},
        json={"response": "cannot_accept", "reason_code": "no_icu_bed"},
    )
    elapsed = time.monotonic() - t0
    assert div_resp.status_code == 200
    assert elapsed < 2.0
    div_data = div_resp.json()
    new_rec = div_data["recommendation"]
    ranked_ids = [r["hospital_id"] for r in new_rec["ranked"]]
    assert h1_id not in ranked_ids
    h2_id = ranked_ids[0]

    # Verify new hospital H2 is pre-alerted
    pre = client.get(f"/api/prealerts/{h2_id}", headers={"X-Role": "hospital", "X-Hospital-Id": h2_id})
    assert pre.status_code == 200
    assert any(p["case_ref"] == case_id for p in pre.json()["prealerts"])

    # Second case within 20 minutes should not rank H1 first (unless only capable)
    resp2 = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "adult",
        "origin": {"lat": 19.0176, "lon": 72.8562},
        "ambulance_ref": "AMB-102",
    })
    assert resp2.status_code == 200
    rec2 = resp2.json()["recommendation"]
    if len(rec2["ranked"]) > 1:
        assert rec2["ranked"][0]["hospital_id"] != h1_id


def test_a7_soft_hold() -> None:
    """A7: 1 ICU bed free -> Case 1 Go places hold -> Case 2 lowers H1 P_ready; releases on arrival or 20 min."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    h1 = _make_hospital("H1", caps={"ed_24x7", "icu"})
    snaps = {
        "H1": ReadinessSnapshot(
            hospital_id="H1", observed_at=now - timedelta(minutes=1), received_at=now,
            source="feed", icu_beds_free=1, ed_beds_free=3,
        )
    }
    router = StubbedDeterministicRouter()
    cfg = _base_config()

    rec_before = rank(_make_case(now, "other_critical"), [h1], snaps, [], [], clock, cfg, router=router)
    p_before = rec_before.ranked[0].p_ready

    hold = Hold(hospital_id="H1", case_id="case-001", resource="icu_beds_free", expires_at=now + timedelta(minutes=20))
    rec_during = rank(_make_case(now, "other_critical"), [h1], snaps, [hold], [], clock, cfg, router=router)
    p_during = rec_during.ranked[0].p_ready
    assert p_during < p_before

    # After 20 minutes hold expires
    clock.advance(timedelta(minutes=21))
    snap_fresh = ReadinessSnapshot(
        hospital_id="H1", observed_at=clock.now() - timedelta(minutes=1), received_at=clock.now(),
        source="feed", icu_beds_free=1, ed_beds_free=3,
    )
    rec_after = rank(_make_case(clock.now(), "other_critical"), [h1], {"H1": snap_fresh}, [hold], [], clock, cfg, router=router)
    assert abs(rec_after.ranked[0].p_ready - p_before) < 1e-6


def test_a8_no_capable_hospital() -> None:
    """A8: All capable hospitals rejected -> HTTP 200, degraded=True, nearest_ed present, dispatcher alert."""
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)

    # Create a case where all hospitals are excluded or mark all stroke hospitals unavailable
    h_resp = client.get("/api/hospitals")
    assert h_resp.status_code == 200
    all_ids = [h["id"] for h in h_resp.json()["hospitals"]]

    resp = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "adult",
        "origin": {"lat": 19.0760, "lon": 72.8777},
        "ambulance_ref": "AMB-999",
        "excluded_hospital_ids": all_ids,
    })
    assert resp.status_code == 200
    rec = resp.json()["recommendation"]
    assert rec["degraded"] is True
    assert rec["nearest_ed"] is not None
    assert len(rec["ranked"]) == 0

    audit = client.get("/api/audit").json()
    assert any("DEGRADED" in e["action"] or "NO_CAPABLE" in e["detail_code"] for e in audit["events"])


def test_a9_flood_closure() -> None:
    """A9: Closed zone across base route forces avoidance + higher ETA, or penalty + warning, and restores on deactivation."""
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    cfg = load_matching_config("mumbai")
    router = HybridRouter(config=cfg)

    origin = LatLon(lat=19.000, lon=72.830)
    dest = LatLon(lat=19.020, lon=72.850)

    res_open = router.route(origin, dest, [], clock, monsoon=False)
    # Polygon spanning across the midpoint (19.010, 72.840)
    zone = ClosureZone(
        id="Z_TEST",
        name="Test Flood Closure",
        polygon=[
            [72.835, 19.005],
            [72.845, 19.005],
            [72.845, 19.015],
            [72.835, 19.015],
            [72.835, 19.005],
        ],
        kind="flood",
        level="closed",
    )
    res_closed = router.route(origin, dest, [zone], clock, monsoon=False)
    assert res_closed.eta_p50_min > res_open.eta_p50_min
    # Either avoided (detour geometry) or penalty + warning applied
    if res_closed.crosses_closure:
        assert any("flood-risk zone" in w for w in res_closed.warnings)

    res_restored = router.route(origin, dest, [], clock, monsoon=False)
    assert abs(res_restored.eta_p50_min - res_open.eta_p50_min) < 1e-6


def test_a10_time_of_day() -> None:
    """A10: Same origin/dest at 03:00, 18:30 weekday, and 18:30 weekday+monsoon -> ETA p50 rises & p90 spread widens."""
    cfg = load_matching_config("mumbai")
    router = HybridRouter(config=cfg)
    # Along Western Express Highway corridor
    origin = LatLon(lat=19.070, lon=72.852)
    dest = LatLon(lat=19.180, lon=72.856)

    c_night = SimulatedClock(datetime(2026, 6, 15, 3, 0, tzinfo=timezone.utc))     # Monday 03:00
    c_peak = SimulatedClock(datetime(2026, 6, 15, 18, 30, tzinfo=timezone.utc))     # Monday 18:30

    r_night = router.route(origin, dest, [], c_night, monsoon=False)
    r_peak = router.route(origin, dest, [], c_peak, monsoon=False)
    r_monsoon = router.route(origin, dest, [], c_peak, monsoon=True)

    assert r_night.eta_p50_min < r_peak.eta_p50_min < r_monsoon.eta_p50_min
    spread_night = r_night.eta_p90_min - r_night.eta_p50_min
    spread_peak = r_peak.eta_p90_min - r_peak.eta_p50_min
    spread_monsoon = r_monsoon.eta_p90_min - r_monsoon.eta_p50_min
    assert spread_night < spread_peak < spread_monsoon


@given(
    patient_name=st.sampled_from(["Ramesh Sharma", "Priya Kulkarni", "Aarav Patel"]),
    phone=st.sampled_from(["9820112233", "+91-9876543210"]),
    aadhaar_like=st.from_regex(r"[0-9]{12}", fullmatch=True),
)
@settings(max_examples=20)
def test_a11_privacy_allowlist_and_fuzz(
    patient_name: str,
    phone: str,
    aadhaar_like: str,
) -> None:
    """A11: Pre-alerts match allowlist schema (additionalProperties: false); fuzzed PII never leaks."""
    from backend.api.main import create_app

    class _ListHandler(logging.Handler):
        def __init__(self) -> None:
            super().__init__()
            self.messages: list[str] = []

        def emit(self, record: logging.LogRecord) -> None:
            self.messages.append(self.format(record))

    handler = _ListHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    try:
        app = create_app()
        client = TestClient(app)

        schema = PreAlertPayload.model_json_schema()
        schema["additionalProperties"] = False

        resp = client.post("/api/cases", json={
            "condition": "stroke",
            "age_band": "adult",
            "origin": {"lat": 19.0176, "lon": 72.8562},
            "ambulance_ref": "AMB-777",
            "patient_name": patient_name,
            "phone": phone,
            "aadhaar": aadhaar_like,
            "notes": f"{patient_name} {phone} {aadhaar_like}",
            "onset_band": "0-30m",
        })
        assert resp.status_code == 200
        data = resp.json()
        case_id = data["case"]["id"]
        h1_id = data["recommendation"]["ranked"][0]["hospital_id"]
        family_token = data["family_token"]

        client.post(f"/api/cases/{case_id}/actions", json={"action": "go", "hospital_id": h1_id})

        pre = client.get(f"/api/prealerts/{h1_id}", headers={"X-Role": "hospital", "X-Hospital-Id": h1_id}).json()
        for p in pre["prealerts"]:
            jsonschema.validate(instance=p, schema=schema)
            serialized = str(p)
            assert patient_name not in serialized
            assert phone not in serialized
            assert aadhaar_like not in serialized

        fam = client.get(f"/api/family/{family_token}").text
        assert patient_name not in fam
        assert phone not in fam
        assert aadhaar_like not in fam

        for msg in handler.messages:
            assert patient_name not in msg
            assert phone not in msg
            assert aadhaar_like not in msg
    finally:
        root_logger.removeHandler(handler)


def test_a12_access_control() -> None:
    """A12: Hospital B gets 403/404 for Hospital A's case; family token has >=128-bit entropy, 3 fields only, expires."""
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)

    resp = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "adult",
        "origin": {"lat": 19.0176, "lon": 72.8562},
        "ambulance_ref": "AMB-12",
    })
    data = resp.json()
    case_id = data["case"]["id"]
    ranked = data["recommendation"]["ranked"]
    h_a = ranked[0]["hospital_id"]
    h_b = ranked[1]["hospital_id"] if len(ranked) > 1 else "OTHER_HOSP"
    token = data["family_token"]

    # Entropy >= 128 bits (base64url char ~6 bits; >= 22 chars >= 132 bits)
    assert len(token) >= 22

    client.post(f"/api/cases/{case_id}/actions", json={"action": "go", "hospital_id": h_a})

    # Hospital B requesting Hospital A's prealerts or case
    r_pre = client.get(f"/api/prealerts/{h_a}", headers={"X-Role": "hospital", "X-Hospital-Id": h_b})
    assert r_pre.status_code in (403, 404)

    r_case = client.get(f"/api/cases/{case_id}", headers={"X-Role": "hospital", "X-Hospital-Id": h_b})
    assert r_case.status_code in (403, 404)

    # Family token has strictly 3 fields
    fam_resp = client.get(f"/api/family/{token}")
    assert fam_resp.status_code == 200
    assert set(fam_resp.json().keys()) == {"destination", "eta", "status"}

    # Close case and advance simulated clock > 2 hours
    client.post(f"/api/cases/{case_id}/actions", json={"action": "arrived", "hospital_id": h_a})
    client.post(f"/api/cases/{case_id}/actions", json={"action": "close", "hospital_id": h_a})
    client.post("/api/admin/advance-clock", json={"minutes": 125})

    fam_expired = client.get(f"/api/family/{token}")
    assert fam_expired.status_code in (404, 410)


def test_a13_offline() -> None:
    """A13: Playwright offline test: sync, go offline, cached top 3 + ages shown, Go then Arrived replay once in order."""
    from playwright.sync_api import sync_playwright
    import threading
    import uvicorn
    from backend.api.main import create_app

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.exists(), "web/dist/index.html missing (built in M6/M7)"

    port = _find_free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            try:
                import httpx
                if httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=0.5).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)

        with sync_playwright() as p:
            browser = _launch_chromium(p)
            context = browser.new_context()
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{port}/crew", wait_until="networkidle")

            # 3-tap intake
            page.get_by_role("button", name="Stroke").click()
            page.get_by_role("button", name="Adult").click()
            page.get_by_role("button", name="Use GPS").click()

            page.wait_for_selector("[data-testid='top-recommendation']")

            # Go offline
            context.set_offline(True)
            page.wait_for_selector("text=Offline")
            assert page.locator("[data-testid='recommendation-card']").count() >= 1
            assert page.locator("[data-testid='data-age']").count() >= 1

            # Queue Go, then Arrived offline
            page.get_by_role("button", name="Go").click()
            page.get_by_role("button", name="Arrived").click()

            # Reconnect and verify replay order
            context.set_offline(False)
            page.wait_for_timeout(1500)

            import httpx
            audit = httpx.get(f"http://127.0.0.1:{port}/api/audit").json()["events"]
            crew_actions = [e["action"] for e in audit if e["actor_role"] == "crew" and e["action"] in ("go", "arrived")]
            assert crew_actions == ["go", "arrived"]
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_a14_never_blocking() -> None:
    """A14: Matching failure, routing failure, and 5s DB latency each return nearest-ED list within 3s."""
    from backend.api.main import create_app

    for fault in ("matching_down", "routing_down", "db_slow"):
        app = create_app()
        client = TestClient(app)
        client.post("/api/admin/fault", json={"mode": fault})

        t0 = time.monotonic()
        resp = client.post("/api/cases", json={
            "condition": "stroke",
            "age_band": "adult",
            "origin": {"lat": 19.0176, "lon": 72.8562},
            "ambulance_ref": "AMB-14",
        })
        elapsed = time.monotonic() - t0
        assert resp.status_code == 200
        assert elapsed < 3.0
        rec = resp.json()["recommendation"]
        assert rec["nearest_ed"] is not None
        assert len(rec["nearest_eds"]) >= 1
        if fault in ("matching_down", "db_slow"):
            assert rec["degraded"] is True
            assert "Readiness unavailable: nearest emergency departments shown" in (rec["degraded_reason"] or "")
        else:
            assert rec["backends"]["routing"] == "estimated"


def test_a15_override() -> None:
    """A15: Crew picks a non-top hospital with one reason chip and no confirmation; audit logs reason."""
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)
    resp = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "adult",
        "origin": {"lat": 19.0176, "lon": 72.8562},
        "ambulance_ref": "AMB-15",
    })
    data = resp.json()
    case_id = data["case"]["id"]
    ranked = data["recommendation"]["ranked"]
    assert len(ranked) >= 2
    alt_id = ranked[1]["hospital_id"]

    ov = client.post(f"/api/cases/{case_id}/actions", json={
        "action": "override",
        "hospital_id": alt_id,
        "reason_code": "patient_request",
    })
    assert ov.status_code == 200
    assert ov.json()["case"]["chosen_hospital_id"] == alt_id

    audit = client.get("/api/audit").json()["events"]
    assert any(e["case_ref"] == case_id and e["action"] == "override" and e["detail_code"] == "patient_request" for e in audit)


def test_a16_provenance_labels() -> None:
    """A16: API readiness responses have provenance; every UI readiness view shows 'SIMULATED DATA' badge."""
    from playwright.sync_api import sync_playwright
    import threading
    import uvicorn
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)
    h_resp = client.get("/api/hospitals")
    assert h_resp.status_code == 200
    body = h_resp.json()
    assert body["provenance"] == "simulated"
    for snap in body["readiness"]:
        assert snap["provenance"] == "simulated"

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.exists(), "web/dist/index.html missing (built in M6/M7)"

    port = _find_free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            try:
                import httpx
                if httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=0.5).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)

        with sync_playwright() as p:
            browser = _launch_chromium(p)
            page = browser.new_page()
            for route in ("/crew", "/dispatcher", "/hospital"):
                page.goto(f"http://127.0.0.1:{port}{route}", wait_until="networkidle")
                assert page.locator("text=SIMULATED DATA").first.is_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_a17_city_pack_swap(monkeypatch: pytest.MonkeyPatch) -> None:
    """A17: Load 'tinyville' city pack (>=5 hospitals) via CITY_PACK env var with no code change."""
    monkeypatch.setenv("CITY_PACK", "tinyville")
    from backend.ingest.citypack import load_city_pack

    hospitals, closures = load_city_pack()
    cfg = load_matching_config()
    assert len(hospitals) >= 5

    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    router = StubbedDeterministicRouter()
    # A1 equivalent on tinyville: stroke selects stroke_unit hospital
    case = _make_case(now, "stroke")
    case.origin = LatLon(lat=hospitals[0].lat, lon=hospitals[0].lon)

    snaps = {
        h.id: ReadinessSnapshot(
            hospital_id=h.id, observed_at=now - timedelta(minutes=2), received_at=now,
            source="feed", ct_available=True, icu_beds_free=2,
            specialists_on_duty=SpecialistsOnDuty(neurology=True),
        )
        for h in hospitals
    }
    rec = rank(case, hospitals, snaps, [], closures, clock, cfg, router=router)
    assert len(rec.ranked) >= 1
    assert "stroke_unit" in next(h for h in hospitals if h.id == rec.ranked[0].hospital_id).capabilities

    # A5 equivalent on tinyville: determinism
    rec2 = rank(case, hospitals, snaps, [], closures, clock, cfg, router=router)
    assert rec.model_dump_json() == rec2.model_dump_json()


def test_a18_retention_purge() -> None:
    """A18: After 24h retention window on simulated clock, clinical fields are purged and audit rows remain."""
    from backend.api.main import create_app

    app = create_app()
    client = TestClient(app)

    resp = client.post("/api/cases", json={
        "condition": "stroke",
        "age_band": "older",
        "sex_for_clinical_use": "F",
        "vitals_bands": {"gcs": "9-12", "bp": "140-179", "spo2": "90-94"},
        "onset_band": "30-60m",
        "origin": {"lat": 19.0176, "lon": 72.8562},
        "ambulance_ref": "AMB-18",
    })
    case_id = resp.json()["case"]["id"]
    h1_id = resp.json()["recommendation"]["ranked"][0]["hospital_id"]

    client.post(f"/api/cases/{case_id}/actions", json={"action": "go", "hospital_id": h1_id})
    client.post(f"/api/cases/{case_id}/actions", json={"action": "arrived", "hospital_id": h1_id})
    client.post(f"/api/cases/{case_id}/actions", json={"action": "close", "hospital_id": h1_id})

    # Advance clock 25 hours and run retention purge
    client.post("/api/admin/advance-clock", json={"minutes": 25 * 60})
    purge_resp = client.post("/api/admin/purge")
    assert purge_resp.status_code == 200
    assert purge_resp.json()["purged_cases"] >= 1

    case_after = client.get(f"/api/cases/{case_id}").json()["case"]
    assert case_after["vitals_bands"] is None
    assert case_after["onset_band"] is None
    assert case_after["sex_for_clinical_use"] is None
    assert case_after["purged_at"] is not None

    audit = client.get("/api/audit").json()["events"]
    assert any(e["case_ref"] == case_id for e in audit)


def test_a19_reference_implementation() -> None:
    """A19: Compare engine ranking against independent reference scorer across 1,000 seeded random inputs."""
    rng = random.Random(20261204)
    cfg = _base_config()
    base_now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    conditions = ["stroke", "heart_attack", "major_trauma", "pregnancy_childbirth", "cardiac_arrest", "other_critical"]
    all_caps = ["ed_24x7", "icu", "ventilation", "ct_24x7", "cath_lab", "stroke_unit", "trauma_l1", "trauma_l2", "obstetrics", "blood_bank", "cardiology"]

    for trial in range(1000):
        clock = SimulatedClock(base_now + timedelta(minutes=rng.randint(0, 10000)))
        now = clock.now()
        cond = rng.choice(conditions)
        hospitals: list[Hospital] = []
        snaps: dict[str, list[ReadinessSnapshot]] = {}
        holds: list[Hold] = []

        n_hosp = rng.randint(3, 8)
        for idx in range(n_hosp):
            caps = {"ed_24x7"} | {c for c in all_caps[1:] if rng.random() < 0.75}
            h = _make_hospital(
                f"H_{idx}",
                lat=18.95 + rng.random() * 0.25,
                lon=72.80 + rng.random() * 0.15,
                tier=rng.choice(["primary", "secondary", "tertiary"]),
                caps=caps,
            )
            hospitals.append(h)

            if rng.random() < 0.85:
                age = rng.choice([0, 2, 8, 12, 20, 45, 90])
                src = rng.choice(["feed", "manual"])
                blood = {g: rng.choice([None, "ok", "low", "out"]) for g in BLOOD_GROUPS}
                snaps[h.id] = [ReadinessSnapshot(
                    hospital_id=h.id,
                    observed_at=now - timedelta(minutes=age),
                    received_at=now,
                    source=src,  # type: ignore[arg-type]
                    icu_beds_free=rng.choice([None, 0, 1, 2, 5]),
                    ventilators_free=rng.choice([None, 0, 1, 3]),
                    ed_beds_free=rng.choice([None, 0, 1, 4]),
                    ct_available=rng.choice([None, True, False]),
                    cath_lab_ready=rng.choice([None, True, False]),
                    trauma_team_on_duty=rng.choice([None, True, False]),
                    specialists_on_duty=SpecialistsOnDuty(
                        cardiology=rng.choice([None, True, False]),
                        neurology=rng.choice([None, True, False]),
                        neurosurgery=rng.choice([None, True, False]),
                        obstetrics=rng.choice([None, True, False]),
                        ortho=rng.choice([None, True, False]),
                    ),
                    blood=blood,  # type: ignore[arg-type]
                )]
            if rng.random() < 0.2:
                holds.append(Hold(
                    hospital_id=h.id,
                    case_id=f"other-{trial}",
                    resource=rng.choice(["icu_beds_free", "ventilators_free"]),
                    expires_at=now + timedelta(minutes=rng.choice([-5, 10])),
                ))

        case = Case(
            id=f"trial-{trial}",
            created_at=now,
            condition=cond,  # type: ignore[arg-type]
            age_band="adult",
            origin=LatLon(lat=19.00 + rng.random() * 0.15, lon=72.82 + rng.random() * 0.10),
            ambulance_ref="AMB-REF",
        )
        router = StubbedDeterministicRouter()
        eng_rec = rank(case, hospitals, snaps, holds, [], clock, cfg, router=router)
        ref_rec = reference_rank(case, hospitals, snaps, holds, [], clock, cfg, router=router)

        assert [r.hospital_id for r in eng_rec.ranked] == [r.hospital_id for r in ref_rec.ranked], f"Mismatch on trial {trial}"
        for er, rr in zip(eng_rec.ranked, ref_rec.ranked):
            assert abs(er.expected_time_to_care_min - rr.expected_time_to_care_min) < 1e-6
            assert abs(er.p_ready - rr.p_ready) < 1e-6
