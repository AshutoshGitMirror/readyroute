import React, { useEffect, useState } from "react";
import { fetchFamilyView } from "../api";
import type { FamilyTrackerView } from "../types";

interface FamilyTrackerProps {
  token: string;
}

export const FamilyTracker: React.FC<FamilyTrackerProps> = ({ token }) => {
  const [view, setView] = useState<FamilyTrackerView | null>(null);
  const [error, setError] = useState<string>("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const data = await fetchFamilyView(token);
        if (active) {
          setView(data);
          setError("");
        }
      } catch {
        if (active) {
          setError("This tracking link has expired or is not valid.");
        }
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token]);

  return (
    <div style={{ maxWidth: 460, margin: "40px auto", padding: 16 }}>
      <div className="card" data-testid="family-tracker-card">
        <div className="card-title">
          <span>Ambulance Transfer Status</span>
          <span className="pill">Read-Only</span>
        </div>

        {error && <div className="banner-offline">{error}</div>}

        {view && (
          <div style={{ display: "grid", gap: 12 }}>
            <div>
              <div className="muted">Destination</div>
              <div style={{ fontSize: 18, fontWeight: 700 }} data-testid="family-destination">
                {view.destination}
              </div>
            </div>
            <div>
              <div className="muted">Estimated Arrival</div>
              <div style={{ fontSize: 18, fontWeight: 700 }} data-testid="family-eta">
                {view.eta}
              </div>
            </div>
            <div>
              <div className="muted">Status</div>
              <div style={{ fontSize: 16, fontWeight: 700 }} data-testid="family-status">
                {view.status}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
