import React, { useEffect, useState } from "react";
import { DispatcherConsole } from "./pages/DispatcherConsole";
import { HospitalDashboard } from "./pages/HospitalDashboard";

function getRoute(): string {
  const p = window.location.pathname || "/";
  if (p === "/" || p === "") return "/dispatcher";
  return p;
}

export const App: React.FC = () => {
  const [route, setRoute] = useState<string>(getRoute);
  const [online, setOnline] = useState<boolean>(navigator.onLine);

  useEffect(() => {
    const onPop = () => setRoute(getRoute());
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener("popstate", onPop);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  function navigate(path: string) {
    window.history.pushState({}, "", path);
    setRoute(path);
  }

  if (route.startsWith("/family/")) {
    return (
      <div className="main-wrap">
        <div className="card">
          <h2>Family Ambulance Tracker</h2>
          <div className="muted">Full Family Tracker view implemented in M7.</div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <header className="topbar">
        <div className="brand-row">
          <span className="brand-title">ReadyRoute</span>
          <span className="sim-badge" data-testid="simulated-data-badge">
            SIMULATED DATA
          </span>
        </div>

        <nav className="nav-tabs" aria-label="Role Navigation">
          <button
            type="button"
            className={`nav-tab ${route.startsWith("/crew") ? "active" : ""}`}
            onClick={() => navigate("/crew")}
          >
            Crew PWA
          </button>
          <button
            type="button"
            className={`nav-tab ${route.startsWith("/dispatcher") ? "active" : ""}`}
            onClick={() => navigate("/dispatcher")}
          >
            Dispatcher Console
          </button>
          <button
            type="button"
            className={`nav-tab ${route.startsWith("/hospital") ? "active" : ""}`}
            onClick={() => navigate("/hospital")}
          >
            Hospital Dashboard
          </button>
        </nav>

        <div className="status-pills">
          <span className={`pill ${online ? "ok" : "warn"}`}>
            {online ? "Online" : "Offline"}
          </span>
        </div>
      </header>

      <main className="main-wrap">
        {route.startsWith("/hospital") && <HospitalDashboard />}
        {route.startsWith("/dispatcher") && <DispatcherConsole />}
        {route.startsWith("/crew") && (
          <div className="card">
            <h2>Ambulance Crew Intake (PWA)</h2>
            <p className="muted">3-tap intake and offline IndexedDB action queue scheduled for M7.</p>
          </div>
        )}

        <footer className="footer-disclaimer">
          <span>Decision support only. Not a substitute for clinical judgement.</span>
          <span>Coordinates: real (OSM) | Readiness &amp; simulation: synthetic data</span>
        </footer>
      </main>
    </div>
  );
};
