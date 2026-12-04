import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchHospitalCases,
  fetchHospitalPrealerts,
  fetchHospitals,
  postHospitalResponse,
  submitManualReadiness,
} from "../api";
import { DataSourcesPanel } from "../components/DataSourcesPanel";
import type { BloodStatus, CaseBundle, Hospital, PreAlertPayload, ReadinessSnapshot, SpecialistsOnDuty } from "../types";

const CANNOT_ACCEPT_REASONS = [
  { code: "icu_full", label: "ICU Full" },
  { code: "ct_down", label: "CT Down" },
  { code: "specialist_unavailable", label: "Specialist Off-Duty" },
  { code: "blood_shortage", label: "Blood Shortage" },
  { code: "diverting_er", label: "ED Diverting" },
];

export const HospitalDashboard: React.FC = () => {
  const [hospitals, setHospitals] = useState<Hospital[]>([]);
  const [readiness, setReadiness] = useState<ReadinessSnapshot[]>([]);
  const [clock, setClock] = useState<string>("");
  const [monsoon, setMonsoon] = useState<boolean>(false);
  const [selectedId, setSelectedId] = useState<string>("");
  const [prealerts, setPrealerts] = useState<PreAlertPayload[]>([]);
  const [cases, setCases] = useState<CaseBundle[]>([]);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [rejectCaseId, setRejectCaseId] = useState<string | null>(null);

  // 10-second manual readiness form state (null = unknown)
  const [icuBeds, setIcuBeds] = useState<number>(2);
  const [ventBeds, setVentBeds] = useState<number>(2);
  const [edBeds, setEdBeds] = useState<number>(4);
  const [ctAvail, setCtAvail] = useState<boolean>(true);
  const [cathReady, setCathReady] = useState<boolean>(true);
  const [traumaOn, setTraumaOn] = useState<boolean>(true);
  const [specs, setSpecs] = useState<SpecialistsOnDuty>({
    cardiology: true,
    neurology: true,
    neurosurgery: true,
    obstetrics: true,
    ortho: true,
  });
  const [bloodOPlus, setBloodOPlus] = useState<BloodStatus>("ok");
  const [bloodONeg, setBloodONeg] = useState<BloodStatus>("ok");

  const loadData = useCallback(async (hid?: string) => {
    const hData = await fetchHospitals();
    setHospitals(hData.hospitals);
    setReadiness(hData.readiness);
    setClock(hData.clock);
    setMonsoon(hData.monsoon);

    const activeId = hid || selectedId || hData.hospitals[0]?.id || "";
    if (!activeId) return;
    if (!selectedId) setSelectedId(activeId);

    const [pre, cData] = await Promise.all([
      fetchHospitalPrealerts(activeId),
      fetchHospitalCases(activeId),
    ]);
    setPrealerts(pre.prealerts);
    setCases(cData.cases);
  }, [selectedId]);

  useEffect(() => {
    void loadData();
    const timer = window.setInterval(() => {
      void loadData();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadData]);

  useEffect(() => {
    if (!selectedId) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/hospital/${encodeURIComponent(selectedId)}`);
    ws.onmessage = () => {
      void loadData(selectedId);
    };
    return () => ws.close();
  }, [selectedId, loadData]);

  const currentHospital = useMemo(
    () => hospitals.find((h) => h.id === selectedId) ?? null,
    [hospitals, selectedId]
  );

  const latestSnap = useMemo(() => {
    const matches = readiness.filter((r) => r.hospital_id === selectedId);
    return matches[matches.length - 1] ?? null;
  }, [readiness, selectedId]);

  useEffect(() => {
    if (!latestSnap) return;
    if (latestSnap.icu_beds_free !== null) setIcuBeds(latestSnap.icu_beds_free);
    if (latestSnap.ventilators_free !== null) setVentBeds(latestSnap.ventilators_free);
    if (latestSnap.ed_beds_free !== null) setEdBeds(latestSnap.ed_beds_free);
    if (latestSnap.ct_available !== null) setCtAvail(latestSnap.ct_available);
    if (latestSnap.cath_lab_ready !== null) setCathReady(latestSnap.cath_lab_ready);
    if (latestSnap.trauma_team_on_duty !== null) setTraumaOn(latestSnap.trauma_team_on_duty);
    setSpecs(latestSnap.specialists_on_duty);
    if (latestSnap.blood["O+"]) setBloodOPlus(latestSnap.blood["O+"]);
    if (latestSnap.blood["O-"]) setBloodONeg(latestSnap.blood["O-"]);
  }, [latestSnap]);

  async function handleSaveReadiness() {
    if (!selectedId) return;
    await submitManualReadiness(selectedId, {
      icu_beds_free: icuBeds,
      ventilators_free: ventBeds,
      ed_beds_free: edBeds,
      ct_available: ctAvail,
      cath_lab_ready: cathReady,
      trauma_team_on_duty: traumaOn,
      specialists_on_duty: specs,
      blood: {
        "O+": bloodOPlus,
        "O-": bloodONeg,
        "A+": "ok",
        "B+": "ok",
      },
    });
    setStatusMsg(`Saved simulated readiness for ${currentHospital?.name ?? selectedId}`);
    await loadData(selectedId);
  }

  async function handleCaseResponse(caseId: string, resp: "ack" | "accept" | "cannot_accept", reason = "ok") {
    if (!selectedId) return;
    await postHospitalResponse(caseId, selectedId, resp, reason);
    setRejectCaseId(null);
    setStatusMsg(
      resp === "cannot_accept"
        ? `Case ${caseId} diverted (${reason}); re-ranked automatically.`
        : `Sent ${resp.toUpperCase()} for ${caseId}.`
    );
    await loadData(selectedId);
  }

  const ageMinutes = useMemo(() => {
    if (!latestSnap || !clock) return null;
    const diff = (new Date(clock).getTime() - new Date(latestSnap.observed_at).getTime()) / 60000;
    return Math.max(0, Math.round(diff * 10) / 10);
  }, [latestSnap, clock]);

  return (
    <div>
      <div className="card" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Hospital Emergency Readiness &amp; Pre-Alert Desk</h2>
          <div className="muted">
            Role header: <code>X-Role: hospital</code> | Active hospital: <code>{selectedId || "—"}</code>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <label htmlFor="hospital-select" style={{ fontWeight: 600 }}>Hospital:</label>
          <select
            id="hospital-select"
            data-testid="hospital-selector"
            value={selectedId}
            onChange={(e) => {
              setSelectedId(e.target.value);
              void loadData(e.target.value);
            }}
          >
            {hospitals.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name} ({h.tier} / {h.feed_type})
              </option>
            ))}
          </select>
        </div>
      </div>

      {statusMsg && (
        <div className="card" style={{ background: "#f0f9ff", borderColor: "#38bdf8", fontWeight: 600 }}>
          {statusMsg}
        </div>
      )}

      <div className="grid-2col">
        {/* Left: Incoming Pre-Alerts & Preparation Checklist */}
        <div>
          <div className="card" data-testid="prealert-inbox">
            <div className="card-title">
              <span>Incoming Ambulance Pre-Alerts ({prealerts.length})</span>
              <span className="pill">Zero PII Allowlist</span>
            </div>

            {cases.length === 0 && prealerts.length === 0 && (
              <div className="muted">No active incoming cases assigned to this hospital yet.</div>
            )}

            {cases.map((bundle) => {
              const c = bundle.case;
              const latestPre = [...prealerts].reverse().find((p) => p.case_ref === c.id);
              const ack = bundle.hospital_ack;
              return (
                <div
                  key={c.id}
                  data-testid={`hospital-case-${c.id}`}
                  style={{
                    border: "1px solid #cbd5e1",
                    borderRadius: 8,
                    padding: 12,
                    marginBottom: 10,
                    background: "#f8fafc",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                    <strong>
                      {c.id} — {c.condition.replace("_", " ").toUpperCase()} ({c.age_band})
                    </strong>
                    <span className={`pill ${c.status === "arrived" ? "ok" : "warn"}`}>
                      {latestPre?.status ?? c.status} | ETA {latestPre ? `${latestPre.eta_p50_min}-${latestPre.eta_p90_min}m` : "—"}
                    </span>
                  </div>
                  <div className="muted" style={{ marginTop: 4 }}>
                    Ambulance: <strong>{c.ambulance_ref}</strong>
                    {c.onset_band ? ` | Onset: ${c.onset_band}` : ""}
                    {c.sex_for_clinical_use ? ` | Sex: ${c.sex_for_clinical_use}` : ""}
                  </div>

                  {latestPre && latestPre.requirements.length > 0 && (
                    <div style={{ marginTop: 8 }}>
                      <div className="muted" style={{ fontWeight: 600 }}>Prep Checklist:</div>
                      <div className="checklist">
                        {latestPre.requirements.map((req) => (
                          <span key={req} className="req-tag">
                            [ ] {req}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {ack && (
                    <div className="muted" style={{ marginTop: 4 }}>
                      Last response: <strong>{ack.response}</strong> ({ack.reason_code})
                    </div>
                  )}

                  <div className="chip-row" style={{ marginTop: 10 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void handleCaseResponse(c.id, "ack", "acknowledged")}
                    >
                      Acknowledge
                    </button>
                    <button
                      type="button"
                      className="btn btn-ok btn-sm"
                      onClick={() => void handleCaseResponse(c.id, "accept", "team_ready")}
                    >
                      Accept Patient
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => setRejectCaseId(rejectCaseId === c.id ? null : c.id)}
                    >
                      Cannot Accept (Divert)
                    </button>
                  </div>

                  {rejectCaseId === c.id && (
                    <div style={{ marginTop: 8, padding: 8, background: "#fee2e2", borderRadius: 6 }}>
                      <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 6 }}>
                        Select diversion reason (immediate &lt;2s re-rank):
                      </div>
                      <div className="chip-row">
                        {CANNOT_ACCEPT_REASONS.map((r) => (
                          <button
                            key={r.code}
                            type="button"
                            className="chip"
                            onClick={() => void handleCaseResponse(c.id, "cannot_accept", r.code)}
                          >
                            {r.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}

            {prealerts
              .filter((p) => !cases.some((b) => b.case.id === p.case_ref))
              .map((p, idx) => (
                <div
                  key={`${p.case_ref}-${idx}`}
                  style={{ border: "1px dashed #cbd5e1", borderRadius: 8, padding: 10, marginBottom: 8 }}
                >
                  <strong>{p.case_ref}</strong> ({p.condition}, {p.age_band}) — {p.status} | ETA {p.eta_p50_min}-{p.eta_p90_min}m
                </div>
              ))}
          </div>

          <DataSourcesPanel monsoon={monsoon} clock={clock} />
        </div>

        {/* Right: 10-Second Readiness Form */}
        <div className="card" data-testid="readiness-form">
          <div className="card-title">
            <span>10-Second Readiness Update</span>
            <span className="pill warn">
              {latestSnap ? `${latestSnap.source} (${ageMinutes ?? 0}m ago)` : "unobserved"}
            </span>
          </div>

          <div style={{ display: "grid", gap: 10 }}>
            <div className="stepper">
              <span><strong>ICU Beds Free</strong></span>
              <div className="stepper-controls">
                <button type="button" className="btn btn-sm" aria-label="Decrease ICU beds" onClick={() => setIcuBeds((v) => Math.max(0, v - 1))}>-</button>
                <span className="stepper-val" data-testid="icu-beds-val">{icuBeds}</span>
                <button type="button" className="btn btn-sm" aria-label="Increase ICU beds" onClick={() => setIcuBeds((v) => v + 1)}>+</button>
              </div>
            </div>

            <div className="stepper">
              <span><strong>Ventilators Free</strong></span>
              <div className="stepper-controls">
                <button type="button" className="btn btn-sm" aria-label="Decrease ventilators" onClick={() => setVentBeds((v) => Math.max(0, v - 1))}>-</button>
                <span className="stepper-val" data-testid="vent-beds-val">{ventBeds}</span>
                <button type="button" className="btn btn-sm" aria-label="Increase ventilators" onClick={() => setVentBeds((v) => v + 1)}>+</button>
              </div>
            </div>

            <div className="stepper">
              <span><strong>ED Beds Free</strong></span>
              <div className="stepper-controls">
                <button type="button" className="btn btn-sm" aria-label="Decrease ED beds" onClick={() => setEdBeds((v) => Math.max(0, v - 1))}>-</button>
                <span className="stepper-val" data-testid="ed-beds-val">{edBeds}</span>
                <button type="button" className="btn btn-sm" aria-label="Increase ED beds" onClick={() => setEdBeds((v) => v + 1)}>+</button>
              </div>
            </div>

            <div>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>Equipment &amp; On-Duty Specialists</div>
              <div className="chip-row">
                <button type="button" className={`chip ${ctAvail ? "selected" : ""}`} onClick={() => setCtAvail((v) => !v)}>
                  CT Available: {ctAvail ? "YES" : "NO"}
                </button>
                <button type="button" className={`chip ${cathReady ? "selected" : ""}`} onClick={() => setCathReady((v) => !v)}>
                  Cath Lab: {cathReady ? "READY" : "DOWN"}
                </button>
                <button type="button" className={`chip ${traumaOn ? "selected" : ""}`} onClick={() => setTraumaOn((v) => !v)}>
                  Trauma Team: {traumaOn ? "ON" : "OFF"}
                </button>
                <button
                  type="button"
                  className={`chip ${specs.neurology ? "selected" : ""}`}
                  onClick={() => setSpecs((s) => ({ ...s, neurology: !s.neurology }))}
                >
                  Neurology: {specs.neurology ? "ON" : "OFF"}
                </button>
                <button
                  type="button"
                  className={`chip ${specs.cardiology ? "selected" : ""}`}
                  onClick={() => setSpecs((s) => ({ ...s, cardiology: !s.cardiology }))}
                >
                  Cardiology: {specs.cardiology ? "ON" : "OFF"}
                </button>
                <button
                  type="button"
                  className={`chip ${specs.obstetrics ? "selected" : ""}`}
                  onClick={() => setSpecs((s) => ({ ...s, obstetrics: !s.obstetrics }))}
                >
                  OB/GYN: {specs.obstetrics ? "ON" : "OFF"}
                </button>
              </div>
            </div>

            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              <div>
                <label htmlFor="blood-op" style={{ fontWeight: 600, marginRight: 6 }}>O+ Blood:</label>
                <select id="blood-op" value={bloodOPlus} onChange={(e) => setBloodOPlus(e.target.value as BloodStatus)}>
                  <option value="ok">ok</option>
                  <option value="low">low</option>
                  <option value="out">out</option>
                </select>
              </div>
              <div>
                <label htmlFor="blood-on" style={{ fontWeight: 600, marginRight: 6 }}>O- Blood:</label>
                <select id="blood-on" value={bloodONeg} onChange={(e) => setBloodONeg(e.target.value as BloodStatus)}>
                  <option value="ok">ok</option>
                  <option value="low">low</option>
                  <option value="out">out</option>
                </select>
              </div>
            </div>

            <button
              type="button"
              className="btn btn-primary"
              data-testid="save-readiness-btn"
              onClick={() => void handleSaveReadiness()}
            >
              Save Readiness (10s Manual Feed)
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
