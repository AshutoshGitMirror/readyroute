<img src="assets/icon.svg" width="64" height="64" alt="ReadyRoute">

# ReadyRoute — Golden-Hour Ambulance Routing & Hospital Pre-Alert

> [!NOTE]
> **Transparency Disclosure:** This project is **heavily AI-assisted** across architecture, backend/frontend implementation, evaluation scripts, and presentation assets. All hospital coordinates and names (`citypacks/mumbai/`) come from OpenStreetMap Overpass API, while live hospital readiness, monsoon flood polygons, GPS/traffic feeds, and SMS/WhatsApp dispatches are **simulated** for prototype demonstration (see [`STUBS.md`](STUBS.md) and [`LIMITATIONS.md`](docs/LIMITATIONS.md)).

ReadyRoute (`PS-01 · Healthcare & Smart Mobility · Mumbai`) routes emergency ambulances by **Expected Time-to-Care ($E[\text{TTC}]$)** rather than raw road distance, pairing a capability-aware readiness ranker and flood-aware router with zero-PII hospital WebSocket pre-alerts (`< 2s` auto-diversion) and a 3-field family status link.

---

## Core Surfaces
- **Crew PWA (`/crew`):** 3-tap intake (`Condition → Age Band → GPS`), Top-3 ranked hospitals with confidence & ETA intervals (`P50–P90`), 20-minute soft bed hold, 1-tap override, and offline IndexedDB action outbox.
- **Hospital ER Dashboard (`/hospital`):** Zero-PII incoming pre-alerts (`11`-field allowlist) with prep checklist, `10s` capacity steppers, and `Cannot Accept (Divert)` `< 2s` automatic reranking.
- **Dispatcher Console (`/dispatcher`):** Live Mumbai MapLibre GL map across `36` OSM hospitals, monsoon mode toggle, and flood/road-closure polygons.
- **Family Tracker (`/family/{token}`):** Strict 3-field live status (`Destination`, `ETA`, `Status`).

---

## Benchmark Summary (Seeded Synthetic Mumbai Suite, $n = 2{,}000$)
- **Baseline B0 (Nearest ED):** `41.9%` mismatch rate, `23.46 min` mean TTC
- **ReadyRoute:** `0.7%` mismatch rate, `17.17 min` mean TTC (`-6.29 min` vs B0; `0.4%–0.6%` mismatch under adverse stale/surge/monsoon scenarios)
- Full ablation, caveats, and reproducibility scripts: [`eval/RESULTS.md`](eval/RESULTS.md) · [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md)

---

## Quick Start (Local)
```bash
make demo        # Starts FastAPI + WebSockets + built React/Vite bundle on http://127.0.0.1:8000
make audit       # Verifies frozen test hashes, provenance, and zero clock leaks
```

## Free Deployment (Render Blueprint)
ReadyRoute includes [`Dockerfile`](Dockerfile) and [`render.yaml`](render.yaml) configured for a single **Render Free Web Service** (`plan: free`, `healthCheckPath: /api/health`, `CITY_PACK=mumbai`).

1. Open [Render Blueprints](https://dashboard.render.com/blueprints) and connect this repository.
2. Click **Apply** to build and serve the React PWA + FastAPI + WebSockets on a free `*.onrender.com` HTTPS domain.

---

## Documentation
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — System design, 7-step $E[\text{TTC}]$ matching, and WebSocket flows
- [`docs/PRIVACY.md`](docs/PRIVACY.md) — DPDP Act 2023 alignment, RBAC isolation, and 24h auto-purge
- [`STATUS.md`](STATUS.md) · [`DECISIONS.md`](DECISIONS.md) · [`STUBS.md`](STUBS.md)
