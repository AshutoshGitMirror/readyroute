from __future__ import annotations

import concurrent.futures
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.clock import SimulatedClock
from backend.config import load_matching_config
from backend.ingest.citypack import load_city_pack
from backend.ingest.store import InMemoryReadinessStore
from backend.matching.engine import rank
from backend.models import (
    BLOOD_GROUPS,
    AgeBandType,
    AuditEvent,
    BackendDisclosure,
    BloodStatus,
    Case,
    ClosureZone,
    ConditionType,
    FamilyTrackerView,
    Hold,
    Hospital,
    LatLon,
    NearestED,
    PreAlertPayload,
    ReadinessSnapshot,
    Recommendation,
    SexClinicalType,
    SpecialistsOnDuty,
)
from backend.prealert.notifier import ConsoleSMSWhatsAppStubNotifier
from backend.routing.router import HybridRouter, _haversine_km
from simulator.world import WorldSimulator


class CaseCreateRequest(BaseModel):
    """Allowlisted case intake schema. Unknown/PII fields are silently ignored & discarded."""

    model_config = ConfigDict(extra="ignore")

    condition: ConditionType
    age_band: AgeBandType
    origin: LatLon
    ambulance_ref: str = Field(default="AMB-001", max_length=32)
    sex_for_clinical_use: SexClinicalType | None = None
    vitals_bands: dict[str, str] | None = None
    onset_band: str | None = None
    excluded_hospital_ids: list[str] = Field(default_factory=list)


class CaseActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["go", "arrived", "close", "override"]
    hospital_id: str | None = None
    reason_code: str | None = None
    idempotency_key: str | None = None


class HospitalResponseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    response: Literal["ack", "accept", "cannot_accept"]
    reason_code: str = "capacity_full"


class ManualReadinessRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    icu_beds_free: int | None = None
    ventilators_free: int | None = None
    ed_beds_free: int | None = None
    ct_available: bool | None = None
    cath_lab_ready: bool | None = None
    trauma_team_on_duty: bool | None = None
    specialists_on_duty: SpecialistsOnDuty | None = None
    blood: dict[str, BloodStatus | None] | None = None
    crew_unavailable_report: bool = False


class ClosureToggleRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    level: Literal["closed", "risk"] | None = None
    active: bool = True


class ClosureCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    name: str
    polygon: list[list[float]]
    kind: Literal["flood", "accident", "event"] = "flood"
    level: Literal["closed", "risk"] = "closed"


class FaultRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["none", "matching_down", "routing_down", "db_slow"]


class AdvanceClockRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    minutes: int = Field(ge=0, le=10080)


class MonsoonRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool


def _nearest_eds_fallback(
    origin: LatLon,
    hospitals: list[Hospital],
    excluded_ids: list[str] | None = None,
    monsoon: bool = False,
) -> list[NearestED]:
    excluded = set(excluded_ids or [])
    speed = 17.0 if monsoon else 24.0
    out: list[NearestED] = []
    for h in hospitals:
        if h.id in excluded:
            continue
        if "ed_24x7" in h.capabilities or not hospitals:
            dist_km = round(_haversine_km(origin, LatLon(lat=h.lat, lon=h.lon)) * 1.28, 3)
            eta = round(max(2.0, (dist_km / speed) * 60.0), 2)
            out.append(
                NearestED(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    eta_p50=eta,
                    distance_km=dist_km,
                    route_geometry=[[origin.lon, origin.lat], [h.lon, h.lat]],
                )
            )
    if not out:
        for h in hospitals:
            dist_km = round(_haversine_km(origin, LatLon(lat=h.lat, lon=h.lon)) * 1.28, 3)
            eta = round(max(2.0, (dist_km / speed) * 60.0), 2)
            out.append(
                NearestED(
                    hospital_id=h.id,
                    hospital_name=h.name,
                    eta_p50=eta,
                    distance_km=dist_km,
                    route_geometry=[[origin.lon, origin.lat], [h.lon, h.lat]],
                )
            )
    out.sort(key=lambda e: (e.distance_km or 0.0, e.hospital_id))
    return out


_RANK_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=2)
_PACK_CACHE: dict[str, tuple[list[Hospital], list[ClosureZone], dict[str, Any]]] = {}
_ROUTER_CACHE: dict[str, HybridRouter] = {}


class ReadyRouteState:
    def __init__(self, city_pack: str | None = None, initial_now: datetime | None = None) -> None:
        self.lock = threading.RLock()
        pack_key = city_pack or os.environ.get("CITY_PACK", "mumbai")
        self.city_pack = pack_key
        self.clock = SimulatedClock(initial_now or datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc))
        cached = _PACK_CACHE.get(pack_key)
        if cached is None:
            h_raw, c_raw = load_city_pack(pack_key)
            cfg_raw = load_matching_config(pack_key)
            cached = (h_raw, c_raw, cfg_raw)
            _PACK_CACHE[pack_key] = cached
        self.hospitals = list(cached[0])
        self.closures = [c.model_copy() for c in cached[1]]
        self.config = cached[2]
        self.hospital_map: dict[str, Hospital] = {h.id: h for h in self.hospitals}
        self.store = InMemoryReadinessStore()
        self.sim = WorldSimulator(self.hospitals, self.closures, self.config, self.clock, self.store, seed=2026)
        self.sim.step(1)
        router = _ROUTER_CACHE.get(pack_key)
        if router is None:
            router = HybridRouter(config=self.config)
            _ROUTER_CACHE[pack_key] = router
        self.router = router
        self.notifier = ConsoleSMSWhatsAppStubNotifier()
        self.monsoon = False
        self.fault_mode: Literal["none", "matching_down", "routing_down", "db_slow"] = "none"

        self.cases: dict[str, Case] = {}
        self.recommendations: dict[str, Recommendation] = {}
        self.holds: list[Hold] = []
        self.family_tokens: dict[str, str] = {}
        self.case_tokens: dict[str, str] = {}
        self.prealerts: dict[str, list[PreAlertPayload]] = {}
        self.hospital_acks: dict[str, dict[str, Any]] = {}
        self.audit_events: list[AuditEvent] = []
        self.processed_idempotency_keys: dict[str, dict[str, Any]] = {}
        self.inactive_closure_ids: set[str] = set()

        self.dispatcher_ws: set[WebSocket] = set()
        self.hospital_ws: dict[str, set[WebSocket]] = {}

    def active_closures(self) -> list[ClosureZone]:
        return [c for c in self.closures if c.id not in self.inactive_closure_ids]

    def active_holds(self) -> list[Hold]:
        now = self.clock.now()
        self.holds = [h for h in self.holds if h.expires_at > now]
        return list(self.holds)

    def add_audit(self, actor_role: str, action: str, case_ref: str, detail_code: str = "") -> AuditEvent:
        ev = AuditEvent(
            id=f"AUD-{len(self.audit_events) + 1:05d}",
            ts=self.clock.now(),
            actor_role=actor_role,
            action=action,
            case_ref=case_ref,
            detail_code=detail_code,
        )
        self.audit_events.append(ev)
        return ev

    def build_requirements_list(self, condition: ConditionType) -> list[str]:
        req_cfg = (self.config.get("condition_requirements") or {}).get(condition) or {}
        reqs: list[str] = []
        for item in req_cfg.get("hard_capabilities", []):
            reqs.append("|".join(item) if isinstance(item, list) else str(item))
        return reqs

    def compute_recommendation(self, case: Case) -> Recommendation:
        now = self.clock.now()
        if self.fault_mode in ("matching_down", "db_slow"):
            eds = _nearest_eds_fallback(case.origin, self.hospitals, case.excluded_hospital_ids, monsoon=self.monsoon)
            return Recommendation(
                case_id=case.id,
                computed_at=now,
                degraded=True,
                degraded_reason="Readiness unavailable: nearest emergency departments shown",
                backends=BackendDisclosure(
                    routing="estimated",
                    traffic_model_version=self.router.eta_model.version,
                    assumptions_hash=str(self.config.get("assumptions_hash", "")),
                ),
                ranked=[],
                rejected=[],
                nearest_ed=eds[0] if eds else None,
                nearest_eds=eds,
                provenance="derived",
            )

        active_router = None if self.fault_mode == "routing_down" else self.router

        def _run_rank() -> Recommendation:
            return rank(
                case=case,
                hospitals=self.hospitals,
                snapshots=self.store.get_all_latest(),
                holds=self.active_holds(),
                closures=self.active_closures(),
                clock=self.clock,
                config=self.config,
                router=active_router,
                monsoon=self.monsoon,
            )

        try:
            if self.fault_mode == "none":
                return _run_rank()
            fut = _RANK_POOL.submit(_run_rank)
            rec = fut.result(timeout=2.2)
            if self.fault_mode == "routing_down":
                rec.backends.routing = "estimated"
            return rec
        except Exception:
            eds = _nearest_eds_fallback(case.origin, self.hospitals, case.excluded_hospital_ids, monsoon=self.monsoon)
            return Recommendation(
                case_id=case.id,
                computed_at=now,
                degraded=True,
                degraded_reason="Readiness unavailable: nearest emergency departments shown",
                backends=BackendDisclosure(
                    routing="estimated",
                    traffic_model_version=self.router.eta_model.version,
                    assumptions_hash=str(self.config.get("assumptions_hash", "")),
                ),
                ranked=[],
                rejected=[],
                nearest_ed=eds[0] if eds else None,
                nearest_eds=eds,
                provenance="derived",
            )

    def send_allowlisted_prealert(
        self,
        case: Case,
        hospital_id: str,
        status: Literal["en_route", "arriving", "arrived", "diverted"],
        eta_p50_min: float = 12.0,
        eta_p90_min: float = 18.0,
    ) -> PreAlertPayload:
        payload = PreAlertPayload(
            case_ref=case.id,
            condition=case.condition,
            requirements=self.build_requirements_list(case.condition),
            age_band=case.age_band,
            sex_for_clinical_use=case.sex_for_clinical_use,
            vitals_bands=case.vitals_bands,
            onset_band=case.onset_band,
            eta_p50_min=max(1, int(round(eta_p50_min))),
            eta_p90_min=max(1, int(round(eta_p90_min))),
            ambulance_ref=case.ambulance_ref,
            status=status,
            updated_at=self.clock.now(),
        )
        self.notifier.send_prealert(hospital_id, payload)
        return payload

    def place_hold_for_case(self, case: Case, hospital_id: str) -> None:
        res = "ed_beds_free" if case.condition == "pregnancy_childbirth" else "icu_beds_free"
        self.holds = [h for h in self.holds if not (h.case_id == case.id and h.hospital_id == hospital_id)]
        self.holds.append(
            Hold(
                hospital_id=hospital_id,
                case_id=case.id,
                resource=res,
                expires_at=self.clock.now() + timedelta(minutes=20),
            )
        )


def _lookup_eta_for_hospital(rec: Recommendation | None, hospital_id: str) -> tuple[float, float]:
    if rec is not None:
        for r in rec.ranked:
            if r.hospital_id == hospital_id:
                return r.eta_p50, r.eta_p90
        for e in rec.nearest_eds:
            if e.hospital_id == hospital_id:
                return e.eta_p50, round(e.eta_p50 * 1.25, 1)
    return 12.0, 18.0


async def _broadcast_dispatcher(state: ReadyRouteState, event: dict[str, Any]) -> None:
    if not state.dispatcher_ws:
        return
    dead: list[WebSocket] = []
    for ws in list(state.dispatcher_ws):
        try:
            await ws.send_json(event)
        except Exception:
            dead.append(ws)
    for ws in dead:
        state.dispatcher_ws.discard(ws)


async def _broadcast_hospital(state: ReadyRouteState, hospital_id: str, event: dict[str, Any]) -> None:
    sockets = state.hospital_ws.get(hospital_id)
    if not sockets:
        return
    dead: list[WebSocket] = []
    for ws in list(sockets):
        try:
            await ws.send_json(event)
        except Exception:
            dead.append(ws)
    for ws in dead:
        sockets.discard(ws)


_ROUTER = APIRouter()
_WEB_DIST = Path(__file__).resolve().parent.parent.parent / "web" / "dist"


def _get_state(request: Request) -> ReadyRouteState:
    return request.app.state.rr  # type: ignore[no-any-return]


@_ROUTER.get("/api/health")
def health(request: Request) -> dict[str, Any]:
    state = _get_state(request)
    return {
        "status": "ok",
        "clock": state.clock.now().isoformat(),
        "monsoon": state.monsoon,
        "fault_mode": state.fault_mode,
        "hospital_count": len(state.hospitals),
        "provenance": "simulated",
    }


@_ROUTER.get("/api/hospitals")
def list_hospitals(request: Request) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        snaps_flat: list[dict[str, Any]] = []
        for h in state.hospitals:
            for s in state.store.get_latest(h.id):
                snaps_flat.append(s.model_dump(mode="json"))
        return {
            "provenance": "simulated",
            "clock": state.clock.now().isoformat(),
            "monsoon": state.monsoon,
            "hospitals": [h.model_dump(mode="json") for h in state.hospitals],
            "readiness": snaps_flat,
            "closures": [c.model_dump(mode="json") for c in state.active_closures()],
            "all_closures": [
                {**c.model_dump(mode="json"), "active": c.id not in state.inactive_closure_ids}
                for c in state.closures
            ],
            "holds": [h.model_dump(mode="json") for h in state.active_holds()],
        }


@_ROUTER.post("/api/hospitals/{hospital_id}/readiness")
async def submit_readiness(request: Request, hospital_id: str, body: ManualReadinessRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        if hospital_id not in state.hospital_map:
            raise HTTPException(status_code=404, detail="Unknown hospital")
        now = state.clock.now()
        existing = state.store.get_latest(hospital_id)
        prev = existing[-1] if existing else None
        blood_val: dict[str, BloodStatus | None] = (
            dict(body.blood)
            if body.blood is not None
            else (dict(prev.blood) if prev else {g: "ok" for g in BLOOD_GROUPS})
        )
        snap = ReadinessSnapshot(
            hospital_id=hospital_id,
            observed_at=now,
            received_at=now,
            source="manual",
            icu_beds_free=body.icu_beds_free if body.icu_beds_free is not None else (prev.icu_beds_free if prev else 2),
            ventilators_free=body.ventilators_free if body.ventilators_free is not None else (prev.ventilators_free if prev else 2),
            ed_beds_free=body.ed_beds_free if body.ed_beds_free is not None else (prev.ed_beds_free if prev else 4),
            ct_available=body.ct_available if body.ct_available is not None else (prev.ct_available if prev else True),
            cath_lab_ready=body.cath_lab_ready if body.cath_lab_ready is not None else (prev.cath_lab_ready if prev else True),
            trauma_team_on_duty=body.trauma_team_on_duty if body.trauma_team_on_duty is not None else (prev.trauma_team_on_duty if prev else True),
            specialists_on_duty=body.specialists_on_duty or (prev.specialists_on_duty if prev else SpecialistsOnDuty()),
            blood=blood_val,
            crew_unavailable_report=body.crew_unavailable_report,
            provenance="simulated",
        )
        state.store.put(snap)
        state.add_audit("hospital", "readiness_update", hospital_id, "manual")
    await _broadcast_dispatcher(state, {"type": "readiness_updated", "hospital_id": hospital_id})
    await _broadcast_hospital(state, hospital_id, {"type": "readiness_updated", "hospital_id": hospital_id})
    return {"status": "ok", "snapshot": snap.model_dump(mode="json")}


@_ROUTER.get("/api/closures")
def get_closures(request: Request) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        return {
            "closures": [
                {**c.model_dump(mode="json"), "active": c.id not in state.inactive_closure_ids}
                for c in state.closures
            ]
        }


@_ROUTER.post("/api/closures")
async def create_closure(request: Request, body: ClosureCreateRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        cid = body.id or f"CZ-{len(state.closures) + 1:03d}"
        cz = ClosureZone(id=cid, name=body.name, polygon=body.polygon, kind=body.kind, level=body.level)
        state.closures.append(cz)
        state.inactive_closure_ids.discard(cid)
        state.add_audit("dispatcher", "closure_created", cid, body.level)
    await _broadcast_dispatcher(state, {"type": "closure_updated", "closure_id": cid})
    return {"closure": cz.model_dump(mode="json"), "active": True}


@_ROUTER.patch("/api/closures/{closure_id}")
async def update_closure(request: Request, closure_id: str, body: ClosureToggleRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        found: ClosureZone | None = next((c for c in state.closures if c.id == closure_id), None)
        if found is None:
            raise HTTPException(status_code=404, detail="Closure zone not found")
        if body.level is not None:
            found.level = body.level
        if body.active:
            state.inactive_closure_ids.discard(closure_id)
        else:
            state.inactive_closure_ids.add(closure_id)
        state.add_audit("dispatcher", "closure_updated", closure_id, f"active={body.active}")
    await _broadcast_dispatcher(state, {"type": "closure_updated", "closure_id": closure_id})
    return {"closure": found.model_dump(mode="json"), "active": closure_id not in state.inactive_closure_ids}


@_ROUTER.post("/api/admin/monsoon")
async def set_monsoon(request: Request, body: MonsoonRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        state.monsoon = body.enabled
        state.add_audit("dispatcher", "monsoon_toggled", "SYSTEM", str(body.enabled).lower())
    await _broadcast_dispatcher(state, {"type": "monsoon_updated", "enabled": body.enabled})
    return {"monsoon": state.monsoon}


@_ROUTER.post("/api/admin/sim-tick")
async def sim_tick(request: Request, body: AdvanceClockRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        emitted = state.sim.step(body.minutes)
    await _broadcast_dispatcher(state, {"type": "readiness_tick", "emitted": len(emitted), "clock": state.clock.now().isoformat()})
    return {"clock": state.clock.now().isoformat(), "emitted_snapshots": len(emitted)}


@_ROUTER.post("/api/admin/advance-clock")
def advance_clock(request: Request, body: AdvanceClockRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        state.clock.advance(timedelta(minutes=body.minutes))
        return {"clock": state.clock.now().isoformat()}


@_ROUTER.post("/api/admin/fault")
def set_fault(request: Request, body: FaultRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        state.fault_mode = body.mode
        return {"fault_mode": state.fault_mode}


@_ROUTER.post("/api/admin/purge")
def run_retention_purge(request: Request) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        now = state.clock.now()
        purged_cases = 0
        for c in state.cases.values():
            if c.closed_at is not None and c.purged_at is None and now >= c.closed_at + timedelta(hours=24):
                c.vitals_bands = None
                c.onset_band = None
                c.sex_for_clinical_use = None
                c.purged_at = now
                purged_cases += 1
                state.add_audit("system", "retention_purge", c.id, "24h_ttl")
        expired_tokens = [
            tok
            for tok, cid in state.family_tokens.items()
            if (case := state.cases.get(cid)) is not None
            and case.closed_at is not None
            and now >= case.closed_at + timedelta(hours=2)
        ]
        for tok in expired_tokens:
            state.family_tokens.pop(tok, None)
        return {"purged_cases": purged_cases, "expired_tokens": len(expired_tokens)}


@_ROUTER.post("/api/cases")
async def create_case(request: Request, body: CaseCreateRequest) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        case_id = f"CASE-{len(state.cases) + 1:04d}"
        case = Case(
            id=case_id,
            created_at=state.clock.now(),
            condition=body.condition,
            age_band=body.age_band,
            origin=body.origin,
            ambulance_ref=body.ambulance_ref,
            status="created",
            excluded_hospital_ids=list(body.excluded_hospital_ids),
            sex_for_clinical_use=body.sex_for_clinical_use,
            vitals_bands=body.vitals_bands,
            onset_band=body.onset_band,
        )
        rec = state.compute_recommendation(case)
        token = secrets.token_urlsafe(24)
        state.cases[case_id] = case
        state.recommendations[case_id] = rec
        state.family_tokens[token] = case_id
        state.case_tokens[case_id] = token

        state.add_audit("crew", "case_created", case_id, body.condition)
        if rec.degraded:
            state.add_audit("system", "DEGRADED_ALERT", case_id, rec.degraded_reason or "NO_CAPABLE_HOSPITAL")

    await _broadcast_dispatcher(state, {"type": "case_created", "case_id": case_id, "degraded": rec.degraded})
    return {
        "case": case.model_dump(mode="json"),
        "recommendation": rec.model_dump(mode="json"),
        "family_token": token,
    }


@_ROUTER.get("/api/cases")
def list_cases(
    request: Request,
    x_role: str | None = Header(default="dispatcher"),
    x_hospital_id: str | None = Header(default=None),
) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        items: list[dict[str, Any]] = []
        for cid, c in state.cases.items():
            if x_role == "hospital" and c.chosen_hospital_id != x_hospital_id:
                continue
            rec = state.recommendations.get(cid)
            items.append(
                {
                    "case": c.model_dump(mode="json"),
                    "recommendation": rec.model_dump(mode="json") if rec else None,
                    "hospital_ack": state.hospital_acks.get(cid),
                    "family_token": state.case_tokens.get(cid) if x_role != "hospital" else None,
                }
            )
        return {"cases": items}


@_ROUTER.get("/api/cases/{case_id}")
def get_case(
    request: Request,
    case_id: str,
    x_role: str | None = Header(default="dispatcher"),
    x_hospital_id: str | None = Header(default=None),
) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        case = state.cases.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        if x_role == "hospital" and case.chosen_hospital_id != x_hospital_id:
            raise HTTPException(status_code=403, detail="Access restricted to assigned hospital")
        rec = state.recommendations.get(case_id)
        return {
            "case": case.model_dump(mode="json"),
            "recommendation": rec.model_dump(mode="json") if rec else None,
            "hospital_ack": state.hospital_acks.get(case_id),
        }


@_ROUTER.post("/api/cases/{case_id}/actions")
async def case_action(request: Request, case_id: str, body: CaseActionRequest) -> dict[str, Any]:
    state = _get_state(request)
    prealert_target: str | None = None
    prealert_obj: PreAlertPayload | None = None
    with state.lock:
        if body.idempotency_key and body.idempotency_key in state.processed_idempotency_keys:
            return state.processed_idempotency_keys[body.idempotency_key]
        case = state.cases.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        rec = state.recommendations.get(case_id)
        target_hosp = body.hospital_id or case.chosen_hospital_id
        if target_hosp is None and rec and rec.ranked:
            target_hosp = rec.ranked[0].hospital_id
        if target_hosp is None and rec and rec.nearest_ed:
            target_hosp = rec.nearest_ed.hospital_id

        if body.action in ("go", "override"):
            if target_hosp is None:
                raise HTTPException(status_code=400, detail="No hospital specified")
            case.chosen_hospital_id = target_hosp
            case.status = "en_route"
            if body.action == "override":
                case.override_reason = body.reason_code or "clinical_judgement"
            state.place_hold_for_case(case, target_hosp)
            eta50, eta90 = _lookup_eta_for_hospital(rec, target_hosp)
            prealert_obj = state.send_allowlisted_prealert(case, target_hosp, "en_route", eta50, eta90)
            prealert_target = target_hosp
            state.add_audit("crew", body.action, case_id, body.reason_code or target_hosp)
        elif body.action == "arrived":
            case.status = "arrived"
            state.holds = [h for h in state.holds if h.case_id != case_id]
            if target_hosp is not None:
                eta50, eta90 = _lookup_eta_for_hospital(rec, target_hosp)
                prealert_obj = state.send_allowlisted_prealert(case, target_hosp, "arrived", eta50, eta90)
                prealert_target = target_hosp
            state.add_audit("crew", "arrived", case_id, target_hosp or "")
        elif body.action == "close":
            case.status = "closed"
            case.closed_at = state.clock.now()
            state.holds = [h for h in state.holds if h.case_id != case_id]
            state.add_audit("crew", "close", case_id, target_hosp or "")

        result_payload = {
            "case": case.model_dump(mode="json"),
            "recommendation": rec.model_dump(mode="json") if rec else None,
        }
        if body.idempotency_key:
            state.processed_idempotency_keys[body.idempotency_key] = result_payload

    await _broadcast_dispatcher(state, {"type": "case_updated", "case_id": case_id, "action": body.action})
    if prealert_target and prealert_obj:
        await _broadcast_hospital(
            state,
            prealert_target,
            {"type": "prealert", "prealert": prealert_obj.model_dump(mode="json")},
        )
    return result_payload


@_ROUTER.post("/api/cases/{case_id}/hospital-response")
async def hospital_response(
    request: Request,
    case_id: str,
    body: HospitalResponseRequest,
    x_role: str | None = Header(default="hospital"),
    x_hospital_id: str | None = Header(default=None),
) -> dict[str, Any]:
    state = _get_state(request)
    new_prealert_target: str | None = None
    new_prealert_obj: PreAlertPayload | None = None
    with state.lock:
        case = state.cases.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        hid = x_hospital_id or case.chosen_hospital_id
        if not hid:
            raise HTTPException(status_code=400, detail="Missing X-Hospital-Id")
        if x_role == "hospital" and case.chosen_hospital_id is not None and case.chosen_hospital_id != hid:
            raise HTTPException(status_code=403, detail="Hospital not assigned to this case")

        state.hospital_acks[case_id] = {
            "hospital_id": hid,
            "response": body.response,
            "reason_code": body.reason_code,
            "updated_at": state.clock.now().isoformat(),
        }
        state.add_audit("hospital", f"hospital_{body.response}", case_id, body.reason_code)

        if body.response == "cannot_accept":
            if hid not in case.excluded_hospital_ids:
                case.excluded_hospital_ids.append(hid)
            state.holds = [h for h in state.holds if not (h.case_id == case_id and h.hospital_id == hid)]
            now = state.clock.now()
            state.store.put(
                ReadinessSnapshot(
                    hospital_id=hid,
                    observed_at=now,
                    received_at=now,
                    source="crew_report",
                    crew_unavailable_report=True,
                    provenance="simulated",
                )
            )
            state.send_allowlisted_prealert(case, hid, "diverted", 1, 1)
            new_rec = state.compute_recommendation(case)
            state.recommendations[case_id] = new_rec
            if new_rec.ranked:
                h2_id = new_rec.ranked[0].hospital_id
                case.chosen_hospital_id = h2_id
                case.status = "diverted"
                state.place_hold_for_case(case, h2_id)
                new_prealert_obj = state.send_allowlisted_prealert(
                    case,
                    h2_id,
                    "en_route",
                    new_rec.ranked[0].eta_p50,
                    new_rec.ranked[0].eta_p90,
                )
                new_prealert_target = h2_id
            else:
                case.chosen_hospital_id = None
                case.status = "diverted"
                state.add_audit("system", "DEGRADED_DIVERSION", case_id, "NO_CAPABLE_HOSPITAL")
        else:
            new_rec = state.recommendations[case_id]

    await _broadcast_dispatcher(state, {"type": "hospital_response", "case_id": case_id, "response": body.response})
    if new_prealert_target and new_prealert_obj:
        await _broadcast_hospital(
            state,
            new_prealert_target,
            {"type": "prealert", "prealert": new_prealert_obj.model_dump(mode="json")},
        )
    return {
        "case": case.model_dump(mode="json"),
        "recommendation": new_rec.model_dump(mode="json"),
    }


@_ROUTER.get("/api/prealerts/{hospital_id}")
def get_prealerts(
    request: Request,
    hospital_id: str,
    x_role: str | None = Header(default="hospital"),
    x_hospital_id: str | None = Header(default=None),
) -> dict[str, Any]:
    if x_role == "hospital" and x_hospital_id != hospital_id:
        raise HTTPException(status_code=403, detail="Access denied for another hospital's prealerts")
    state = _get_state(request)
    with state.lock:
        items = [p.model_dump(mode="json") for p in state.notifier.get_prealerts(hospital_id)]
        return {"prealerts": items}


@_ROUTER.get("/api/family/{token}")
def get_family_view(request: Request, token: str) -> JSONResponse:
    state = _get_state(request)
    with state.lock:
        case_id = state.family_tokens.get(token)
        if case_id is None:
            raise HTTPException(status_code=404, detail="Tracking token not found")
        case = state.cases.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        now = state.clock.now()
        if case.closed_at is not None and now >= case.closed_at + timedelta(hours=2):
            raise HTTPException(status_code=410, detail="Tracking link expired")

        rec = state.recommendations.get(case_id)
        dest_id = case.chosen_hospital_id
        if dest_id is None and rec and rec.ranked:
            dest_id = rec.ranked[0].hospital_id
        if dest_id is None and rec and rec.nearest_ed:
            dest_id = rec.nearest_ed.hospital_id

        dest_name = state.hospital_map[dest_id].name if dest_id and dest_id in state.hospital_map else "Assigned Emergency Department"
        eta50, eta90 = _lookup_eta_for_hospital(rec, dest_id or "")
        eta_str = f"{int(round(eta50))}-{int(round(eta90))} min" if case.status not in ("arrived", "closed") else "Arrived"
        view = FamilyTrackerView(destination=dest_name, eta=eta_str, status=case.status)
        return JSONResponse(content=view.model_dump(mode="json"))


@_ROUTER.get("/api/audit")
def get_audit(request: Request) -> dict[str, Any]:
    state = _get_state(request)
    with state.lock:
        return {"events": [e.model_dump(mode="json") for e in state.audit_events]}


@_ROUTER.websocket("/ws/dispatcher")
async def ws_dispatcher(ws: WebSocket) -> None:
    state: ReadyRouteState = ws.app.state.rr
    await ws.accept()
    state.dispatcher_ws.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        state.dispatcher_ws.discard(ws)


@_ROUTER.websocket("/ws/hospital/{hospital_id}")
async def ws_hospital(ws: WebSocket, hospital_id: str) -> None:
    state: ReadyRouteState = ws.app.state.rr
    await ws.accept()
    state.hospital_ws.setdefault(hospital_id, set()).add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        state.hospital_ws.get(hospital_id, set()).discard(ws)


def _serve_spa() -> FileResponse:
    index = _WEB_DIST / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="Frontend build not found (run npm run build in web/)")
    return FileResponse(str(index))


@_ROUTER.get("/")
@_ROUTER.get("/crew")
@_ROUTER.get("/dispatcher")
@_ROUTER.get("/hospital")
@_ROUTER.get("/family/{token}")
def spa_routes(token: str | None = None) -> FileResponse:
    return _serve_spa()


@_ROUTER.get("/sw.js")
def service_worker() -> FileResponse:
    sw = _WEB_DIST / "sw.js"
    if not sw.exists():
        raise HTTPException(status_code=404, detail="sw.js not built")
    return FileResponse(str(sw), media_type="application/javascript")


@_ROUTER.get("/manifest.webmanifest")
def webmanifest() -> FileResponse:
    mf = _WEB_DIST / "manifest.webmanifest"
    if not mf.exists():
        raise HTTPException(status_code=404, detail="manifest not built")
    return FileResponse(str(mf), media_type="application/manifest+json")


_BASE_APP = FastAPI(title="ReadyRoute Prototype API", version="0.1.0")
_BASE_APP.include_router(_ROUTER)
_COMPILED_ROUTES = list(_BASE_APP.router.routes)


def create_app(city_pack: str | None = None, initial_now: datetime | None = None) -> FastAPI:
    app = FastAPI(title="ReadyRoute Prototype API", version="0.1.0")
    app.state.rr = ReadyRouteState(city_pack=city_pack, initial_now=initial_now)
    app.router.routes.extend(_COMPILED_ROUTES)
    if (_WEB_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(_WEB_DIST / "assets")), name="assets")
    return app


app = create_app()
