import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  createCase,
  createClosure,
  fetchCases,
  fetchHospitals,
  patchClosure,
  postCaseAction,
  stepSimulation,
  toggleMonsoon,
} from "../api";
import { DataSourcesPanel } from "../components/DataSourcesPanel";
import { HospitalMap } from "../components/HospitalMap";
import type { CaseBundle, ClosureZone, ConditionType, Hospital, ReadinessSnapshot } from "../types";

const OVERRIDE_REASONS = [
  { code: "patient_request", label: "Patient Request" },
  { code: "hospital_diverted", label: "Hospital Diverted" },
  { code: "clinical_judgement", label: "Clinical Judgement" },
  { code: "traffic_incident", label: "Road Blocked" },
];

export const DispatcherConsole: React.FC = () => {
  const [hospitals, setHospitals] = useState<Hospital[]>([]);
  const [readiness, setReadiness] = useState<ReadinessSnapshot[]>([]);
  const [closures, setClosures] = useState<ClosureZone[]>([]);
  const [cases, setCases] = useState<CaseBundle[]>([]);
  const [monsoon, setMonsoon] = useState(false);
  const [clock, setClock] = useState("");
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [selectedHospitalId, setSelectedHospitalId] = useState<string | null>(null);
  const [overrideTarget, setOverrideTarget] = useState<{ caseId: string; hospitalId: string } | null>(null);

  // Quick dispatch simulation bar
  const [simCondition, setSimCondition] = useState<ConditionType>("stroke");
  const [simLat, setSimLat] = useState(19.0176);
  const [simLon, setSimLon] = useState(72.8562);

  // New flood closure zone editor
  const [zoneName, setZoneName] = useState("Dadar TT Emergency Closure");
  const [zoneLat, setZoneLat] = useState(19.018);
  const [zoneLon, setZoneLon] = useState(72.845);
  const [zoneLevel, setZoneLevel] = useState<"closed" | "risk">("closed");

  const refresh = useCallback(async () => {
    const [hData, cData] = await Promise.all([fetchHospitals(), fetchCases()]);
    setHospitals(hData.hospitals);
    setReadiness(hData.readiness);
    setClosures(hData.all_closures);
    setMonsoon(hData.monsoon);
    setClock(hData.clock);
    setCases(cData.cases);
    if (!selectedCaseId && cData.cases.length > 0) {
      setSelectedCaseId(cData.cases[0].case.id);
    }
  }, [selectedCaseId]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/dispatcher`);
    ws.onmessage = () => {
      void refresh();
    };
    return () => ws.close();
  }, [refresh]);

  const activeCase = useMemo(
    () => cases.find((b) => b.case.id === selectedCaseId) ?? cases[0] ?? null,
    [cases, selectedCaseId]
  );

  const activeRouteGeometry = useMemo(() => {
    const rec = activeCase?.recommendation;
    if (!rec) return null;
    const chosenId = activeCase?.case.chosen_hospital_id ?? rec.ranked[0]?.hospital_id;
    const rankedMatch = rec.ranked.find((r) => r.hospital_id === chosenId) ?? rec.ranked[0];
    if (rankedMatch?.route_geometry?.length) return rankedMatch.route_geometry;
    return rec.nearest_ed?.route_geometry ?? null;
  }, [activeCase]);

  const selectedHospital = useMemo(
    () => hospitals.find((h) => h.id === selectedHospitalId) ?? null,
    [hospitals, selectedHospitalId]
  );

  const selectedHospitalSnap = useMemo(() => {
    if (!selectedHospitalId) return null;
    const snaps = readiness.filter((r) => r.hospital_id === selectedHospitalId);
    return snaps[snaps.length - 1] ?? null;
  }, [readiness, selectedHospitalId]);

  async function handleMonsoonToggle() {
    await toggleMonsoon(!monsoon);
    await refresh();
  }

  async function handleSimTick() {
    await stepSimulation(5);
    await refresh();
  }

  async function handleCreateDemoCase() {
    const created = await createCase({
      condition: simCondition,
      age_band: "adult",
      origin: { lat: simLat, lon: simLon },
      ambulance_ref: `AMB-${Math.floor(100 + Math.random() * 899)}`,
    });
    setSelectedCaseId(created.case.id);
    await refresh();
  }

  async function handleToggleClosure(cz: ClosureZone) {
    await patchClosure(cz.id, { active: cz.active === false, level: cz.level });
    await refresh();
  }

  async function handleFlipClosureLevel(cz: ClosureZone) {
    await patchClosure(cz.id, { active: cz.active !== false, level: cz.level === "closed" ? "risk" : "closed" });
    await refresh();
  }

  async function handleAddClosure() {
    const d = 0.004;
    await createClosure({
      name: zoneName || "Custom Flood Polygon",
      kind: "flood",
      level: zoneLevel,
      polygon: [
        [zoneLon - d, zoneLat - d],
        [zoneLon + d, zoneLat - d],
        [zoneLon + d, zoneLat + d],
        [zoneLon - d, zoneLat + d],
        [zoneLon - d, zoneLat - d],
      ],
    });
    await refresh();
  }

  async function handleDispatcherOverride(caseId: string, hospitalId: string, reasonCode: string) {
    await postCaseAction(caseId, {
      action: "override",
      hospital_id: hospitalId,
      reason_code: reasonCode,
    });
    setOverrideTarget(null);
    await refresh();
  }

  return (
    <div>
      <div className="card" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Mumbai Dispatch &amp; Flood Operations Console</h2>
          <div className="muted">
            {hospitals.length} OSM Hospitals | Active Closures: {closures.filter((c) => c.active !== false).length} | Sim Clock: {clock || "—"}
          </div>
        </div>
        <div className="chip-row">
          <button
            type="button"
            data-testid="monsoon-toggle"
            className={`btn ${monsoon ? "btn-warn" : ""}`}
            onClick={() => void handleMonsoonToggle()}
          >
            Monsoon Mode: {monsoon ? "ON" : "OFF"}
          </button>
          <button type="button" className="btn" data-testid="sim-tick-btn" onClick={() => void handleSimTick()}>
            Advance Sim +5m
          </button>
        </div>
      </div>

      <div className="grid-2col">
        {/* Left: Live Map + Selected Hospital Inspection + Data Sources */}
        <div>
          <div className="card">
            <HospitalMap
              hospitals={hospitals}
              readiness={readiness}
              closures={closures}
              selectedHospitalId={selectedHospitalId}
              routeGeometry={activeRouteGeometry}
              onSelectHospital={(id) => setSelectedHospitalId(id)}
              onMapClickCoord={(lat, lon) => {
                setZoneLat(lat);
                setZoneLon(lon);
              }}
            />
            {selectedHospital && (
              <div style={{ marginTop: 10, padding: 10, background: "#f8fafc", borderRadius: 6, border: "1px solid #cbd5e1" }}>
                <strong>{selectedHospital.name}</strong> ({selectedHospital.tier} | {selectedHospital.ownership} | feed: {selectedHospital.feed_type})
                <div className="muted">
                  Provenance: coords={selectedHospital.provenance.name_coords}, readiness={selectedHospitalSnap?.provenance ?? "unobserved"} |
                  ICU free: {selectedHospitalSnap?.icu_beds_free ?? "unknown"} | CT: {selectedHospitalSnap?.ct_available === null || selectedHospitalSnap?.ct_available === undefined ? "unknown" : selectedHospitalSnap.ct_available ? "yes" : "no"}
                </div>
              </div>
            )}
          </div>

          <DataSourcesPanel
            backends={activeCase?.recommendation?.backends ?? null}
            monsoon={monsoon}
            clock={clock}
          />
        </div>

        {/* Right: Cases + Dispatch Demo + Flood Zone Editor */}
        <div>
          <div className="card">
            <div className="card-title">
              <span>Simulate / Dispatch Case</span>
              <span className="pill warn">Synthetic</span>
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
              <select
                aria-label="Dispatch condition"
                value={simCondition}
                onChange={(e) => setSimCondition(e.target.value as ConditionType)}
              >
                <option value="stroke">Stroke</option>
                <option value="heart_attack">Heart Attack</option>
                <option value="major_trauma">Major Trauma</option>
                <option value="pregnancy_childbirth">Pregnancy / Childbirth</option>
                <option value="cardiac_arrest">Cardiac Arrest</option>
                <option value="other_critical">Other Critical</option>
              </select>
              <input
                type="number"
                step="0.005"
                value={simLat}
                onChange={(e) => setSimLat(Number(e.target.value))}
                style={{ width: 96 }}
                aria-label="Origin latitude"
              />
              <input
                type="number"
                step="0.005"
                value={simLon}
                onChange={(e) => setSimLon(Number(e.target.value))}
                style={{ width: 96 }}
                aria-label="Origin longitude"
              />
              <button
                type="button"
                className="btn btn-primary"
                data-testid="create-demo-case-btn"
                onClick={() => void handleCreateDemoCase()}
              >
                Dispatch Case
              </button>
            </div>
          </div>

          <div className="card" data-testid="dispatcher-cases">
            <div className="card-title">
              <span>Active Cases ({cases.length})</span>
            </div>
            {cases.length === 0 && (
              <div className="muted">No cases dispatched yet. Create one above or from /crew.</div>
            )}
            {cases.map((bundle) => {
              const c = bundle.case;
              const rec = bundle.recommendation;
              const top = rec?.ranked[0];
              return (
                <div
                  key={c.id}
                  onClick={() => setSelectedCaseId(c.id)}
                  style={{
                    border: c.id === activeCase?.case.id ? "2px solid #0284c7" : "1px solid #cbd5e1",
                    borderRadius: 8,
                    padding: 10,
                    marginBottom: 8,
                    cursor: "pointer",
                    background: "#f8fafc",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <strong>{c.id}: {c.condition} ({c.age_band})</strong>
                    <span className="pill">{c.status}</span>
                  </div>
                  {rec?.degraded && (
                    <div className="banner-degraded" style={{ marginTop: 6, marginBottom: 4 }}>
                      {rec.degraded_reason ?? "Readiness unavailable: nearest emergency departments shown"}
                    </div>
                  )}
                  <div className="muted">
                    Assigned: <strong>{c.chosen_hospital_id ?? top?.hospital_name ?? rec?.nearest_ed?.hospital_name ?? "pending"}</strong>
                    {top ? ` | ETA ${top.eta_p50}-${top.eta_p90}m | P_ready ${Math.round(top.p_ready * 100)}%` : ""}
                  </div>
                  {rec && rec.ranked.length >= 2 && (
                    <div style={{ marginTop: 6 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          setOverrideTarget(
                            overrideTarget?.caseId === c.id ? null : { caseId: c.id, hospitalId: rec.ranked[1].hospital_id }
                          );
                        }}
                      >
                        Override to #2 ({rec.ranked[1].hospital_name.slice(0, 22)})
                      </button>
                      {overrideTarget?.caseId === c.id && (
                        <div className="chip-row" style={{ marginTop: 6 }} onClick={(e) => e.stopPropagation()}>
                          {OVERRIDE_REASONS.map((r) => (
                            <button
                              key={r.code}
                              type="button"
                              className="chip"
                              onClick={() => void handleDispatcherOverride(c.id, overrideTarget.hospitalId, r.code)}
                            >
                              {r.label}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div className="card" data-testid="closure-editor">
            <div className="card-title">
              <span>Flood &amp; Road Closure Zones ({closures.length})</span>
            </div>
            <div style={{ display: "grid", gap: 6, marginBottom: 10 }}>
              {closures.map((cz) => (
                <div
                  key={cz.id}
                  data-testid={`closure-row-${cz.id}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    padding: "6px 8px",
                    border: "1px solid #cbd5e1",
                    borderRadius: 6,
                    background: cz.active === false ? "#f1f5f9" : "#ffffff",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{cz.name || cz.id}</div>
                    <div className="muted">{cz.kind} | level: {cz.level} | {cz.active === false ? "inactive" : "ACTIVE"}</div>
                  </div>
                  <div className="chip-row">
                    <button type="button" className="btn btn-sm" onClick={() => void handleFlipClosureLevel(cz)}>
                      {cz.level === "closed" ? "Set Risk" : "Set Closed"}
                    </button>
                    <button
                      type="button"
                      className={`btn btn-sm ${cz.active === false ? "btn-primary" : "btn-danger"}`}
                      onClick={() => void handleToggleClosure(cz)}
                    >
                      {cz.active === false ? "Activate" : "Disable"}
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div style={{ borderTop: "1px solid #cbd5e1", paddingTop: 10 }}>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>Add Flood Closure Polygon (click map to set center)</div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                <input
                  type="text"
                  value={zoneName}
                  onChange={(e) => setZoneName(e.target.value)}
                  placeholder="Zone name"
                  aria-label="New closure zone name"
                  style={{ flex: "1 1 160px" }}
                />
                <select aria-label="New closure level" value={zoneLevel} onChange={(e) => setZoneLevel(e.target.value as "closed" | "risk")}>
                  <option value="closed">closed</option>
                  <option value="risk">risk</option>
                </select>
                <button type="button" className="btn btn-primary btn-sm" data-testid="add-closure-btn" onClick={() => void handleAddClosure()}>
                  Add Zone
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
