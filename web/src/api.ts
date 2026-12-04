import type {
  AgeBandType,
  CaseBundle,
  ClosureKindType,
  ClosureLevelType,
  ConditionType,
  FamilyTrackerView,
  HospitalsResponse,
  LatLon,
  PreAlertPayload,
  Recommendation,
  SpecialistsOnDuty,
  BloodStatus,
} from "./types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`${resp.status} ${resp.statusText}: ${text}`);
  }
  return (await resp.json()) as T;
}

export function fetchHealth(): Promise<{
  status: string;
  clock: string;
  monsoon: boolean;
  fault_mode: string;
  hospital_count: number;
  provenance: string;
}> {
  return jsonFetch("/api/health");
}

export function fetchHospitals(): Promise<HospitalsResponse> {
  return jsonFetch("/api/hospitals");
}

export function fetchCases(): Promise<{ cases: CaseBundle[] }> {
  return jsonFetch("/api/cases", {
    headers: { "X-Role": "dispatcher" },
  });
}

export function createCase(payload: {
  condition: ConditionType;
  age_band: AgeBandType;
  origin: LatLon;
  ambulance_ref?: string;
  onset_band?: string;
}): Promise<{ case: CaseBundle["case"]; recommendation: Recommendation; family_token: string }> {
  return jsonFetch("/api/cases", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function postCaseAction(
  caseId: string,
  payload: {
    action: "go" | "arrived" | "close" | "override";
    hospital_id?: string | null;
    reason_code?: string | null;
    idempotency_key?: string | null;
  }
): Promise<{ case: CaseBundle["case"]; recommendation: Recommendation | null }> {
  return jsonFetch(`/api/cases/${encodeURIComponent(caseId)}/actions`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchHospitalPrealerts(hospitalId: string): Promise<{ prealerts: PreAlertPayload[] }> {
  return jsonFetch(`/api/prealerts/${encodeURIComponent(hospitalId)}`, {
    headers: { "X-Role": "hospital", "X-Hospital-Id": hospitalId },
  });
}

export function fetchHospitalCases(hospitalId: string): Promise<{ cases: CaseBundle[] }> {
  return jsonFetch("/api/cases", {
    headers: { "X-Role": "hospital", "X-Hospital-Id": hospitalId },
  });
}

export function postHospitalResponse(
  caseId: string,
  hospitalId: string,
  response: "ack" | "accept" | "cannot_accept",
  reasonCode = "capacity_full"
): Promise<{ case: CaseBundle["case"]; recommendation: Recommendation }> {
  return jsonFetch(`/api/cases/${encodeURIComponent(caseId)}/hospital-response`, {
    method: "POST",
    headers: { "X-Role": "hospital", "X-Hospital-Id": hospitalId },
    body: JSON.stringify({ response, reason_code: reasonCode }),
  });
}

export function submitManualReadiness(
  hospitalId: string,
  payload: {
    icu_beds_free: number | null;
    ventilators_free: number | null;
    ed_beds_free: number | null;
    ct_available: boolean | null;
    cath_lab_ready: boolean | null;
    trauma_team_on_duty: boolean | null;
    specialists_on_duty: SpecialistsOnDuty;
    blood: Record<string, BloodStatus | null>;
  }
): Promise<{ status: string }> {
  return jsonFetch(`/api/hospitals/${encodeURIComponent(hospitalId)}/readiness`, {
    method: "POST",
    headers: { "X-Role": "hospital", "X-Hospital-Id": hospitalId },
    body: JSON.stringify(payload),
  });
}

export function toggleMonsoon(enabled: boolean): Promise<{ monsoon: boolean }> {
  return jsonFetch("/api/admin/monsoon", {
    method: "POST",
    body: JSON.stringify({ enabled }),
  });
}

export function stepSimulation(minutes: number): Promise<{ clock: string; emitted_snapshots: number }> {
  return jsonFetch("/api/admin/sim-tick", {
    method: "POST",
    body: JSON.stringify({ minutes }),
  });
}

export function patchClosure(
  closureId: string,
  payload: { active: boolean; level?: ClosureLevelType }
): Promise<{ closure: unknown; active: boolean }> {
  return jsonFetch(`/api/closures/${encodeURIComponent(closureId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function createClosure(payload: {
  name: string;
  polygon: number[][];
  kind: ClosureKindType;
  level: ClosureLevelType;
}): Promise<{ closure: unknown; active: boolean }> {
  return jsonFetch("/api/closures", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchFamilyView(token: string): Promise<FamilyTrackerView> {
  return jsonFetch(`/api/family/${encodeURIComponent(token)}`);
}
