export type OwnershipType = "public_bmc" | "public_other" | "private" | "trust";
export type TierType = "primary" | "secondary" | "tertiary";
export type FeedType = "automated" | "manual" | "none";
export type ProvenanceType = "real" | "simulated" | "derived";
export type SnapshotSourceType = "feed" | "manual" | "crew_report" | "inferred";
export type BloodStatus = "ok" | "low" | "out";

export type ConditionType =
  | "stroke"
  | "heart_attack"
  | "major_trauma"
  | "pregnancy_childbirth"
  | "cardiac_arrest"
  | "other_critical";

export type AgeBandType = "infant" | "child" | "teen" | "adult" | "older";
export type SexClinicalType = "M" | "F" | "unknown";
export type CaseStatusType = "created" | "recommended" | "en_route" | "diverted" | "arrived" | "closed";
export type ConfidenceType = "high" | "medium" | "low";
export type RoutingBackendType = "osrm" | "osrm_public" | "estimated";
export type ClosureKindType = "flood" | "accident" | "event";
export type ClosureLevelType = "closed" | "risk";

export interface LatLon {
  lat: number;
  lon: number;
}

export interface Hospital {
  id: string;
  name: string;
  lat: number;
  lon: number;
  ownership: OwnershipType;
  tier: TierType;
  capabilities: string[];
  feed_type: FeedType;
  provenance: {
    name_coords: ProvenanceType;
    capabilities: ProvenanceType;
  };
  source_ref: string;
}

export interface SpecialistsOnDuty {
  cardiology: boolean | null;
  neurology: boolean | null;
  neurosurgery: boolean | null;
  obstetrics: boolean | null;
  ortho: boolean | null;
}

export interface ReadinessSnapshot {
  hospital_id: string;
  observed_at: string;
  received_at: string;
  source: SnapshotSourceType;
  icu_beds_free: number | null;
  ventilators_free: number | null;
  ed_beds_free: number | null;
  ct_available: boolean | null;
  cath_lab_ready: boolean | null;
  trauma_team_on_duty: boolean | null;
  specialists_on_duty: SpecialistsOnDuty;
  blood: Record<string, BloodStatus | null>;
  crew_unavailable_report: boolean;
  provenance: ProvenanceType;
}

export interface ClosureZone {
  id: string;
  name: string;
  polygon: number[][];
  kind: ClosureKindType;
  level: ClosureLevelType;
  active?: boolean;
  active_from?: string | null;
  active_until?: string | null;
}

export interface BackendDisclosure {
  routing: RoutingBackendType;
  traffic_model_version: string;
  assumptions_hash: string;
  storage_backend: string;
  readiness_provenance: ProvenanceType;
}

export interface RankedHospital {
  hospital_id: string;
  hospital_name: string;
  expected_time_to_care_min: number;
  eta_p50: number;
  eta_p90: number;
  p_ready: number;
  confidence: ConfidenceType;
  reasons: string[];
  warnings: string[];
  route_geometry: number[][];
  data_age_min: number | null;
  feed_type: FeedType;
  provenance: ProvenanceType;
}

export interface RejectedHospital {
  hospital_id: string;
  hospital_name: string;
  reason_code: string;
  detail: string;
}

export interface NearestED {
  hospital_id: string;
  hospital_name: string;
  eta_p50: number;
  distance_km: number | null;
  route_geometry: number[][];
}

export interface Recommendation {
  case_id: string;
  computed_at: string;
  degraded: boolean;
  degraded_reason: string | null;
  backends: BackendDisclosure;
  ranked: RankedHospital[];
  rejected: RejectedHospital[];
  nearest_ed: NearestED | null;
  nearest_eds: NearestED[];
  provenance: ProvenanceType;
}

export interface Case {
  id: string;
  created_at: string;
  condition: ConditionType;
  age_band: AgeBandType;
  origin: LatLon;
  ambulance_ref: string;
  status: CaseStatusType;
  chosen_hospital_id: string | null;
  override_reason: string | null;
  excluded_hospital_ids: string[];
  sex_for_clinical_use?: SexClinicalType | null;
  vitals_bands?: Record<string, string> | null;
  onset_band?: string | null;
  closed_at?: string | null;
}

export interface CaseBundle {
  case: Case;
  recommendation: Recommendation | null;
  hospital_ack: {
    hospital_id: string;
    response: "ack" | "accept" | "cannot_accept";
    reason_code: string;
    updated_at: string;
  } | null;
  family_token?: string | null;
}

export interface PreAlertPayload {
  case_ref: string;
  condition: ConditionType;
  requirements: string[];
  age_band: AgeBandType;
  sex_for_clinical_use: SexClinicalType | null;
  vitals_bands: Record<string, string> | null;
  onset_band: string | null;
  eta_p50_min: number;
  eta_p90_min: number;
  ambulance_ref: string;
  status: "en_route" | "arriving" | "arrived" | "diverted";
  updated_at: string;
}

export interface HospitalsResponse {
  provenance: ProvenanceType;
  clock: string;
  monsoon: boolean;
  hospitals: Hospital[];
  readiness: ReadinessSnapshot[];
  closures: ClosureZone[];
  all_closures: ClosureZone[];
  holds: Array<{ hospital_id: string; case_id: string; resource: string; expires_at: string }>;
}

export interface FamilyTrackerView {
  destination: string;
  eta: string;
  status: string;
}
