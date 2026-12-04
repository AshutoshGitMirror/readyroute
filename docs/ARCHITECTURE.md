# ReadyRoute Architecture

## Overview
ReadyRoute is a golden-hour ambulance destination decision-support and hospital pre-alert prototype built around a deterministic 7-step matching core, hybrid traffic/flood-aware routing, real-time WebSocket dispatch/hospital workflows, and an offline-capable Crew PWA.

```
[Crew PWA (/crew)] <───REST / Offline IndexedDB Queue───┐
[Hospital Dashboard (/hospital)] <──WS /ws/hospital/{id}─┼──> [FastAPI App (backend/api/main.py)]
[Dispatcher Console (/dispatcher)] <──WS /ws/dispatcher──┤        ├── Matching Engine (backend/matching/engine.py)
[Family Tracker (/family/{token})] <──3-field GET────────┘        ├── Hybrid Router (backend/routing/router.py)
                                                                  ├── Residual ETA Model (backend/routing/eta_model.py)
                                                                  ├── Allowlisted Pre-Alert (backend/prealert/notifier.py)
                                                                  └── Readiness Store + WorldSimulator (simulator/world.py)
```

## Key Components
- **`backend/matching/engine.py`:** Pure deterministic `rank()` function combining hard capability gates, freshness/TTL-decayed readiness scores, soft-hold awareness, crew unavailability feedback, expected mismatch penalty (`P_ready * ETA + (1 - P_ready) * (ETA + D + ETA_alt)`), and uncertainty tie-breaking (`kappa * sigma`). Never reads system time directly (`Clock` injected).
- **`backend/routing/router.py` & `eta_model.py`:** `HybridRouter` attempts local OSRM (`OSRM_URL`), optional public OSRM (`ALLOW_PUBLIC_OSRM=1`), and defaults cleanly to a Shapely flood-polygon-avoiding arterial circuity estimator (`1.4x`) adjusted by `ResidualETAModel` (Ridge regression trained on simulated Mumbai corridor profiles).
- **`backend/api/main.py`:** FastAPI REST + WebSocket server enforcing `X-Role`/`X-Hospital-Id` isolation, pre-alert allowlist validation (`PreAlertPayload`), `<2s` hospital diversion re-ranking, fault-injection fallback (`"Readiness unavailable: nearest emergency departments shown"`), and 24h retention purge (`POST /api/admin/purge-expired`).
- **`web/` (React + TypeScript + Vite + MapLibre GL):** Offline-capable Crew PWA (`/crew` with Service Worker `sw.js` + FIFO IndexedDB `action_outbox`), Hospital Dashboard (`/hospital`), Dispatcher Console (`/dispatcher`), and read-only Family Tracker (`/family/{token}`).
- **`citypacks/`:** Zero-code city portability (`mumbai` default, `tinyville` verification pack) switched via `CITY_PACK`.
