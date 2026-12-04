from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


OwnershipType = Literal["public_bmc", "public_other", "private", "trust"]
TierType = Literal["primary", "secondary", "tertiary"]
FeedType = Literal["automated", "manual", "none"]
ProvenanceType = Literal["real", "simulated", "derived"]
SnapshotSourceType = Literal["feed", "manual", "crew_report", "inferred"]
BloodStatus = Literal["ok", "low", "out"]

ConditionType = Literal[
    "stroke",
    "heart_attack",
    "major_trauma",
    "pregnancy_childbirth",
    "cardiac_arrest",
    "other_critical",
]

AgeBandType = Literal["infant", "child", "teen", "adult", "older"]
SexClinicalType = Literal["M", "F", "unknown"]
CaseStatusType = Literal["created", "recommended", "en_route", "diverted", "arrived", "closed"]
ConfidenceType = Literal["high", "medium", "low"]
RoutingBackendType = Literal["osrm", "osrm_public", "estimated"]
ClosureKindType = Literal["flood", "accident", "event"]
ClosureLevelType = Literal["closed", "risk"]

BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-")

CAPABILITY_ENUM = {
    "ed_24x7",
    "icu",
    "ventilation",
    "ct_24x7",
    "mri",
    "cath_lab",
    "stroke_unit",
    "trauma_l1",
    "trauma_l2",
    "nicu",
    "obstetrics",
    "blood_bank",
    "neurosurgery",
    "ortho_trauma",
    "cardiology",
}


class LatLon(BaseModel):
    lat: float
    lon: float


class HospitalProvenance(BaseModel):
    name_coords: ProvenanceType = "real"
    capabilities: ProvenanceType = "simulated"


class Hospital(BaseModel):
    id: str
    name: str
    lat: float
    lon: float
    ownership: OwnershipType
    tier: TierType
    capabilities: set[str] = Field(default_factory=set)
    feed_type: FeedType = "none"
    provenance: HospitalProvenance = Field(default_factory=HospitalProvenance)
    source_ref: str = ""


class SpecialistsOnDuty(BaseModel):
    cardiology: bool | None = None
    neurology: bool | None = None
    neurosurgery: bool | None = None
    obstetrics: bool | None = None
    ortho: bool | None = None


class ReadinessSnapshot(BaseModel):
    hospital_id: str
    observed_at: datetime
    received_at: datetime
    source: SnapshotSourceType
    icu_beds_free: int | None = None
    ventilators_free: int | None = None
    ed_beds_free: int | None = None
    ct_available: bool | None = None
    cath_lab_ready: bool | None = None
    trauma_team_on_duty: bool | None = None
    specialists_on_duty: SpecialistsOnDuty = Field(default_factory=SpecialistsOnDuty)
    blood: dict[str, BloodStatus | None] = Field(
        default_factory=lambda: {g: None for g in BLOOD_GROUPS}
    )
    crew_unavailable_report: bool = False
    provenance: ProvenanceType = "simulated"


class Case(BaseModel):
    id: str
    created_at: datetime
    condition: ConditionType
    age_band: AgeBandType
    origin: LatLon
    ambulance_ref: str
    status: CaseStatusType = "created"
    chosen_hospital_id: str | None = None
    override_reason: str | None = None
    excluded_hospital_ids: list[str] = Field(default_factory=list)
    sex_for_clinical_use: SexClinicalType | None = None
    vitals_bands: dict[str, str] | None = None
    onset_band: str | None = None
    closed_at: datetime | None = None
    purged_at: datetime | None = None


class BackendDisclosure(BaseModel):
    routing: RoutingBackendType = "estimated"
    traffic_model_version: str = "0.1.0"
    assumptions_hash: str = ""
    storage_backend: str = "sqlite"
    readiness_provenance: ProvenanceType = "simulated"


class RankedHospital(BaseModel):
    hospital_id: str
    hospital_name: str = ""
    expected_time_to_care_min: float
    eta_p50: float
    eta_p90: float
    p_ready: float
    confidence: ConfidenceType
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    route_geometry: list[list[float]] = Field(default_factory=list)
    data_age_min: float | None = None
    feed_type: FeedType = "none"
    provenance: ProvenanceType = "simulated"


class RejectedHospital(BaseModel):
    hospital_id: str
    hospital_name: str = ""
    reason_code: str
    detail: str = ""


class NearestED(BaseModel):
    hospital_id: str
    hospital_name: str = ""
    eta_p50: float
    distance_km: float | None = None
    route_geometry: list[list[float]] = Field(default_factory=list)


class Recommendation(BaseModel):
    case_id: str
    computed_at: datetime
    degraded: bool = False
    degraded_reason: str | None = None
    backends: BackendDisclosure = Field(default_factory=BackendDisclosure)
    ranked: list[RankedHospital] = Field(default_factory=list)
    rejected: list[RejectedHospital] = Field(default_factory=list)
    nearest_ed: NearestED | None = None
    nearest_eds: list[NearestED] = Field(default_factory=list)
    provenance: ProvenanceType = "derived"


class ClosureZone(BaseModel):
    id: str
    name: str = ""
    polygon: list[list[float]]  # list of [lon, lat] pairs
    kind: ClosureKindType = "flood"
    level: ClosureLevelType = "risk"
    active_from: datetime | None = None
    active_until: datetime | None = None


class AuditEvent(BaseModel):
    id: str | None = None
    ts: datetime
    actor_role: str
    action: str
    case_ref: str
    detail_code: str = ""


class Hold(BaseModel):
    hospital_id: str
    case_id: str
    resource: str
    expires_at: datetime


class PreAlertPayload(BaseModel):
    """Strict allowlist payload per Section 13. Never add fields without owner approval."""

    model_config = ConfigDict(extra="forbid")

    case_ref: str
    condition: ConditionType
    requirements: list[str] = Field(default_factory=list)
    age_band: AgeBandType
    sex_for_clinical_use: SexClinicalType | None = None
    vitals_bands: dict[str, str] | None = None
    onset_band: str | None = None
    eta_p50_min: int
    eta_p90_min: int
    ambulance_ref: str
    status: Literal["en_route", "arriving", "arrived", "diverted"]
    updated_at: datetime


class FamilyTrackerView(BaseModel):
    """Strict 3-field family tracker response per Section 7 & A12."""

    model_config = ConfigDict(extra="forbid")

    destination: str
    eta: str
    status: str


class RouteResult(BaseModel):
    eta_p50_min: float
    eta_p90_min: float
    distance_km: float
    geometry: list[list[float]] = Field(default_factory=list)  # [[lon, lat], ...]
    warnings: list[str] = Field(default_factory=list)
    crosses_closure: bool = False
    backend: RoutingBackendType = "estimated"
    traffic_model_version: str = "0.1.0"
    assumptions_hash: str = ""
