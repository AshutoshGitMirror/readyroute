import React, { useCallback, useEffect, useRef, useState } from "react";
import { createCase, fetchHospitals, postCaseAction } from "../api";
import {
  deleteOutboxAction,
  enqueueOutboxAction,
  listOutboxActions,
  loadCachedCrewState,
  loadCachedHospitals,
  saveCachedCrewState,
  saveCachedHospitals,
} from "../offline/db";
import type { AgeBandType, Case, ConditionType, Hospital, LatLon, Recommendation } from "../types";

const CONDITIONS: Array<{ value: ConditionType; label: string }> = [
  { value: "stroke", label: "Stroke" },
  { value: "heart_attack", label: "Heart Attack" },
  { value: "major_trauma", label: "Major Trauma" },
  { value: "pregnancy_childbirth", label: "Pregnancy / Childbirth" },
  { value: "cardiac_arrest", label: "Cardiac Arrest" },
  { value: "other_critical", label: "Other Critical" },
];

const AGE_BANDS: Array<{ value: AgeBandType; label: string }> = [
  { value: "infant", label: "Infant" },
  { value: "child", label: "Child" },
  { value: "teen", label: "Teen" },
  { value: "adult", label: "Adult" },
  { value: "older", label: "Older" },
];

const OVERRIDE_CHIPS = [
  { code: "patient_request", label: "Patient Request" },
  { code: "hospital_diverted", label: "Hospital Diverted" },
  { code: "clinical_judgement", label: "Clinical Judgement" },
  { code: "traffic_incident", label: "Road Blocked" },
];

const MUMBAI_DEFAULT_ORIGIN: LatLon = { lat: 19.0176, lon: 72.8562 };

function haversineKm(a: LatLon, b: LatLon): number {
  const R = 6371;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLon = ((b.lon - a.lon) * Math.PI) / 180;
  const lat1 = (a.lat * Math.PI) / 180;
  const lat2 = (b.lat * Math.PI) / 180;
  const x =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
  return 2 * R * Math.atan2(Math.sqrt(x), Math.sqrt(1 - x));
}

function buildOfflineNearestFallback(
  hospitals: Hospital[],
  origin: LatLon,
  condition: ConditionType,
  ageBand: AgeBandType
): { caseData: Case; recommendation: Recommendation } {
  const sorted = [...hospitals]
    .map((h) => ({
      hospital: h,
      distKm: haversineKm(origin, { lat: h.lat, lon: h.lon }),
    }))
    .sort((a, b) => a.distKm - b.distKm);

  const nowIso = new Date().toISOString();
  const cid = `OFFLINE-${Date.now()}`;
  const nearestEds = sorted.slice(0, 5).map((item) => ({
    hospital_id: item.hospital.id,
    hospital_name: item.hospital.name,
    eta_p50: Math.max(3, Math.round((item.distKm * 1.4) / 0.5)),
    distance_km: Number(item.distKm.toFixed(2)),
    route_geometry: [
      [origin.lon, origin.lat],
      [item.hospital.lon, item.hospital.lat],
    ],
  }));

  return {
    caseData: {
      id: cid,
      created_at: nowIso,
      condition,
      age_band: ageBand,
      origin,
      ambulance_ref: "AMB-OFFLINE",
      status: "recommended",
      chosen_hospital_id: null,
      override_reason: null,
      excluded_hospital_ids: [],
    },
    recommendation: {
      case_id: cid,
      computed_at: nowIso,
      degraded: true,
      degraded_reason: "Readiness unavailable: nearest emergency departments shown",
      backends: {
        routing: "estimated",
        traffic_model_version: "offline-fallback",
        assumptions_hash: "offline",
        storage_backend: "indexeddb",
        readiness_provenance: "simulated",
      },
      ranked: [],
      rejected: [],
      nearest_ed: nearestEds[0] ?? null,
      nearest_eds: nearestEds,
      provenance: "derived",
    },
  };
}

export const CrewPWA: React.FC = () => {
  const [condition, setCondition] = useState<ConditionType | null>(null);
  const [ageBand, setAgeBand] = useState<AgeBandType | null>(null);
  const [origin, setOrigin] = useState<LatLon | null>(null);
  const [originNote, setOriginNote] = useState<string>("");
  const [caseData, setCaseData] = useState<Case | null>(null);
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null);
  const [familyToken, setFamilyToken] = useState<string | null>(null);
  const [hospitals, setHospitals] = useState<Hospital[]>([]);
  const [online, setOnline] = useState<boolean>(navigator.onLine);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [overrideHospitalId, setOverrideHospitalId] = useState<string | null>(null);
  const [showAllEds, setShowAllEds] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [actionMsg, setActionMsg] = useState<string>("");

  const flushingRef = useRef(false);

  const refreshOutboxCount = useCallback(async () => {
    const items = await listOutboxActions();
    setPendingCount(items.length);
  }, []);

  const flushOutbox = useCallback(async () => {
    if (!navigator.onLine || flushingRef.current) return;
    flushingRef.current = true;
    try {
      const items = await listOutboxActions();
      for (const item of items) {
        if (!navigator.onLine) break;
        const resp = await postCaseAction(item.caseId, {
          action: item.action,
          hospital_id: item.hospital_id ?? undefined,
          reason_code: item.reason_code ?? undefined,
          idempotency_key: item.idempotency_key,
        });
        if (item.id !== undefined) {
          await deleteOutboxAction(item.id);
        }
        setCaseData(resp.case);
        if (resp.recommendation) {
          setRecommendation(resp.recommendation);
        }
      }
      await refreshOutboxCount();
    } catch {
      // Remain queued on transient error
    } finally {
      flushingRef.current = false;
    }
  }, [refreshOutboxCount]);

  useEffect(() => {
    void (async () => {
      const [cachedCrew, cachedHosp] = await Promise.all([
        loadCachedCrewState(),
        loadCachedHospitals(),
      ]);
      if (cachedHosp) setHospitals(cachedHosp.hospitals);
      if (cachedCrew) {
        setCaseData(cachedCrew.caseData);
        setRecommendation(cachedCrew.recommendation);
        setFamilyToken(cachedCrew.familyToken ?? null);
      }
      await refreshOutboxCount();
      if (navigator.onLine) {
        try {
          const fresh = await fetchHospitals();
          setHospitals(fresh.hospitals);
          void saveCachedHospitals(fresh);
        } catch {
          // ignore if offline
        }
        void flushOutbox();
      }
    })();

    const onOnline = () => {
      setOnline(true);
      void flushOutbox();
    };
    const onOffline = () => setOnline(false);

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    const interval = window.setInterval(() => {
      if (navigator.onLine) {
        void flushOutbox();
      }
    }, 250);

    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      window.clearInterval(interval);
    };
  }, [flushOutbox, refreshOutboxCount]);

  const dispatchIntake = useCallback(
    async (cond: ConditionType, age: AgeBandType, orig: LatLon) => {
      setLoading(true);
      setActionMsg("");
      try {
        const res = await createCase({
          condition: cond,
          age_band: age,
          origin: orig,
          ambulance_ref: "AMB-101",
        });
        setCaseData(res.case);
        setRecommendation(res.recommendation);
        setFamilyToken(res.family_token);
        await saveCachedCrewState({
          caseData: res.case,
          recommendation: res.recommendation,
          familyToken: res.family_token,
          cachedAt: new Date().toISOString(),
        });
      } catch {
        // Never block driving: fall back to locally cached hospitals nearest-ED list within <100ms
        const cached = hospitals.length ? hospitals : (await loadCachedHospitals())?.hospitals ?? [];
        const fallback = buildOfflineNearestFallback(cached, orig, cond, age);
        setCaseData(fallback.caseData);
        setRecommendation(fallback.recommendation);
      } finally {
        setLoading(false);
      }
    },
    [hospitals]
  );

  function resolveGpsAndSubmit(nextCond: ConditionType | null, nextAge: AgeBandType | null) {
    const cond = nextCond ?? "other_critical";
    const age = nextAge ?? "adult";
    if (!nextCond) setCondition(cond);
    if (!nextAge) setAgeBand(age);

    const finalizeOrigin = (loc: LatLon, note: string) => {
      setOrigin(loc);
      setOriginNote(note);
      void dispatchIntake(cond, age, loc);
    };

    if (!("geolocation" in navigator)) {
      finalizeOrigin(MUMBAI_DEFAULT_ORIGIN, "Mumbai Central fallback (19.0176, 72.8562)");
      return;
    }

    let settled = false;
    const timer = window.setTimeout(() => {
      if (!settled) {
        settled = true;
        finalizeOrigin(MUMBAI_DEFAULT_ORIGIN, "GPS timed out; using Mumbai Dadar origin");
      }
    }, 350);

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        finalizeOrigin(
          { lat: Number(pos.coords.latitude.toFixed(5)), lon: Number(pos.coords.longitude.toFixed(5)) },
          `GPS (${pos.coords.latitude.toFixed(4)}, ${pos.coords.longitude.toFixed(4)})`
        );
      },
      () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        finalizeOrigin(MUMBAI_DEFAULT_ORIGIN, "GPS unavailable; using Mumbai Dadar origin");
      },
      { timeout: 300, maximumAge: 60000 }
    );
  }

  function handleConditionTap(val: ConditionType) {
    setCondition(val);
    if (ageBand && origin) {
      void dispatchIntake(val, ageBand, origin);
    }
  }

  function handleAgeTap(val: AgeBandType) {
    setAgeBand(val);
    if (condition && origin) {
      void dispatchIntake(condition, val, origin);
    }
  }

  async function sendOrQueueAction(
    action: "go" | "arrived" | "override",
    hospitalId: string,
    reasonCode?: string
  ) {
    if (!caseData) return;

    const idemKey = `${caseData.id}-${action}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const optimisticStatus =
      action === "go" ? "en_route" : action === "arrived" ? "arrived" : caseData.status;
    const updatedLocal: Case = {
      ...caseData,
      status: optimisticStatus,
      chosen_hospital_id: hospitalId,
      override_reason: reasonCode ?? caseData.override_reason,
    };
    setCaseData(updatedLocal);
    if (recommendation) {
      void saveCachedCrewState({
        caseData: updatedLocal,
        recommendation,
        familyToken,
        cachedAt: new Date().toISOString(),
      });
    }

    if (!navigator.onLine) {
      await enqueueOutboxAction({
        caseId: caseData.id,
        action,
        hospital_id: hospitalId,
        reason_code: reasonCode ?? null,
        idempotency_key: idemKey,
        created_at: new Date().toISOString(),
      });
      await refreshOutboxCount();
      setActionMsg(`Queued offline: ${action.toUpperCase()} -> ${hospitalId}`);
      return;
    }

    try {
      const resp = await postCaseAction(caseData.id, {
        action,
        hospital_id: hospitalId,
        reason_code: reasonCode ?? null,
        idempotency_key: idemKey,
      });
      setCaseData(resp.case);
      if (resp.recommendation) setRecommendation(resp.recommendation);
      setActionMsg(`Confirmed: ${action.toUpperCase()}`);
    } catch {
      await enqueueOutboxAction({
        caseId: caseData.id,
        action,
        hospital_id: hospitalId,
        reason_code: reasonCode ?? null,
        idempotency_key: idemKey,
        created_at: new Date().toISOString(),
      });
      await refreshOutboxCount();
      setActionMsg(`Network error — queued offline: ${action.toUpperCase()}`);
    }
  }

  const top3 = recommendation?.ranked.slice(0, 3) ?? [];
  const primaryHospitalId =
    caseData?.chosen_hospital_id ?? top3[0]?.hospital_id ?? recommendation?.nearest_ed?.hospital_id ?? "";

  return (
    <div>
      {!online && (
        <div className="banner-offline" data-testid="offline-banner">
          Offline Mode — Using cached recommendations &amp; local outbox queue ({pendingCount} pending)
        </div>
      )}

      {online && pendingCount > 0 && (
        <div className="card" style={{ background: "#f0f9ff", borderColor: "#38bdf8" }}>
          Syncing {pendingCount} queued offline action(s)...
        </div>
      )}

      {/* 3-Tap Intake */}
      <div className="card" data-testid="crew-intake">
        <div className="card-title">
          <span>3-Tap Emergency Intake</span>
          {originNote && <span className="pill">{originNote}</span>}
        </div>

        <div style={{ marginBottom: 10 }}>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>1. Condition</div>
          <div className="chip-row">
            {CONDITIONS.map((c) => (
              <button
                key={c.value}
                type="button"
                className={`btn btn-sm ${condition === c.value ? "btn-primary" : ""}`}
                onClick={() => handleConditionTap(c.value)}
              >
                {c.label}
              </button>
            ))}
          </div>
        </div>

        <div style={{ marginBottom: 10 }}>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>2. Age Band</div>
          <div className="chip-row">
            {AGE_BANDS.map((a) => (
              <button
                key={a.value}
                type="button"
                className={`btn btn-sm ${ageBand === a.value ? "btn-primary" : ""}`}
                onClick={() => handleAgeTap(a.value)}
              >
                {a.label}
              </button>
            ))}
          </div>
        </div>

        <div>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>3. Location</div>
          <div className="chip-row">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => resolveGpsAndSubmit(condition, ageBand)}
            >
              Use GPS
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                const loc = { lat: 19.076, lon: 72.8777 };
                setOrigin(loc);
                setOriginNote("Kurla / BKC preset");
                void dispatchIntake(condition ?? "other_critical", ageBand ?? "adult", loc);
              }}
            >
              Kurla / BKC
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setShowAllEds((v) => !v)}
            >
              {showAllEds ? "Hide Nearest EDs" : "Pick Nearest ED (No Form)"}
            </button>
          </div>
        </div>
      </div>

      {loading && (
        <div className="card">Computing time-to-care recommendation...</div>
      )}

      {actionMsg && (
        <div className="card" style={{ background: "#dcfce7", borderColor: "#16a34a", fontWeight: 600 }}>
          {actionMsg}
        </div>
      )}

      {/* Degraded / Nearest ED Fallback Banner */}
      {recommendation?.degraded && (
        <div className="banner-degraded" data-testid="degraded-banner">
          {recommendation.degraded_reason ?? "Readiness unavailable: nearest emergency departments shown"}
        </div>
      )}

      {/* Top 3 Recommendations */}
      {recommendation && (
        <div className="card" data-testid="top-recommendation">
          <div className="card-title">
            <span>
              Recommended Hospitals ({caseData?.id}) — Status: {caseData?.status}
            </span>
            {familyToken && (
              <a className="pill" href={`/family/${familyToken}`} target="_blank" rel="noreferrer">
                Family Link
              </a>
            )}
          </div>

          {top3.length > 0 ? (
            <div style={{ display: "grid", gap: 10 }}>
              {top3.map((rec, idx) => {
                const isPrimary = idx === 0;
                const isChosen = caseData?.chosen_hospital_id === rec.hospital_id;
                return (
                  <div
                    key={rec.hospital_id}
                    data-testid="recommendation-card"
                    style={{
                      border: isPrimary || isChosen ? "2px solid #0284c7" : "1px solid #cbd5e1",
                      borderRadius: 8,
                      padding: 12,
                      background: isPrimary ? "#f0f9ff" : "#f8fafc",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                      <strong>
                        #{idx + 1} {rec.hospital_name}
                      </strong>
                      <div className="chip-row">
                        <span className="pill ok">
                          ETA {Math.round(rec.eta_p50)}–{Math.round(rec.eta_p90)}m
                        </span>
                        <span className="pill">
                          P_ready {Math.round(rec.p_ready * 100)}% ({rec.confidence})
                        </span>
                        <span className="pill warn" data-testid="data-age">
                          {rec.data_age_min !== null && rec.data_age_min !== undefined
                            ? `Data age: ${Math.round(rec.data_age_min)}m`
                            : "Data age: unobserved"}
                        </span>
                      </div>
                    </div>

                    <div className="muted" style={{ marginTop: 6 }}>
                      Expected time to care: <strong>{rec.expected_time_to_care_min.toFixed(1)} min</strong> | Provenance: {rec.provenance}
                    </div>

                    {rec.reasons.length > 0 && (
                      <div className="checklist">
                        {rec.reasons.map((r, i) => (
                          <span key={i} className="req-tag">{r}</span>
                        ))}
                      </div>
                    )}
                    {rec.warnings.length > 0 && (
                      <div className="muted" style={{ color: "#b45309", fontWeight: 600 }}>
                        Warnings: {rec.warnings.join(" • ")}
                      </div>
                    )}

                    <div className="chip-row" style={{ marginTop: 10 }}>
                      {isPrimary ? (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => void sendOrQueueAction("go", rec.hospital_id)}
                          >
                            Go
                          </button>
                          <button
                            type="button"
                            className="btn btn-ok"
                            onClick={() => void sendOrQueueAction("arrived", primaryHospitalId || rec.hospital_id)}
                          >
                            Arrived
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() =>
                            setOverrideHospitalId(
                              overrideHospitalId === rec.hospital_id ? null : rec.hospital_id
                            )
                          }
                        >
                          Select / Override to #{idx + 1}
                        </button>
                      )}
                    </div>

                    {overrideHospitalId === rec.hospital_id && (
                      <div style={{ marginTop: 8, padding: 8, background: "#fef3c7", borderRadius: 6 }}>
                        <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 4 }}>
                          Tap reason to switch immediately (no confirmation):
                        </div>
                        <div className="chip-row">
                          {OVERRIDE_CHIPS.map((chip) => (
                            <button
                              key={chip.code}
                              type="button"
                              className="chip"
                              onClick={() => {
                                setOverrideHospitalId(null);
                                void sendOrQueueAction("override", rec.hospital_id, chip.code);
                              }}
                            >
                              {chip.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {(recommendation.nearest_eds ?? []).map((ed) => (
                <div
                  key={ed.hospital_id}
                  data-testid="recommendation-card"
                  style={{ border: "1px solid #cbd5e1", borderRadius: 8, padding: 10 }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <strong>{ed.hospital_name}</strong>
                    <span className="pill" data-testid="data-age">Data age: unavailable</span>
                  </div>
                  <div className="muted">Nearest ED | ETA ~{Math.round(ed.eta_p50)}m</div>
                  <div className="chip-row" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => void sendOrQueueAction("go", ed.hospital_id)}
                    >
                      Go
                    </button>
                    <button
                      type="button"
                      className="btn btn-ok btn-sm"
                      onClick={() => void sendOrQueueAction("arrived", ed.hospital_id)}
                    >
                      Arrived
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Always-available Nearest ED Quick List (<=2 taps at any time, even before intake) */}
      {(showAllEds || !recommendation) && hospitals.length > 0 && (
        <div className="card" data-testid="nearest-ed-panel">
          <div className="card-title">
            <span>Anytime Nearest Emergency Departments (No Form Required)</span>
          </div>
          <div style={{ display: "grid", gap: 6 }}>
            {hospitals
              .map((h) => ({
                h,
                km: haversineKm(origin ?? MUMBAI_DEFAULT_ORIGIN, { lat: h.lat, lon: h.lon }),
              }))
              .sort((a, b) => a.km - b.km)
              .slice(0, 5)
              .map(({ h, km }) => (
                <div
                  key={h.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "6px 10px",
                    border: "1px solid #cbd5e1",
                    borderRadius: 6,
                  }}
                >
                  <div>
                    <strong>{h.name}</strong> ({h.tier}) — ~{km.toFixed(1)} km
                  </div>
                  {caseData && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void sendOrQueueAction("override", h.id, "clinical_judgement")}
                    >
                      Route Here
                    </button>
                  )}
                </div>
              ))}
          </div>
        </div>
      )}
    </div>
  );
};
