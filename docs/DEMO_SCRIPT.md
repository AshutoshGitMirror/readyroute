# ReadyRoute Demo Script

> All readiness, traffic, and patient case data displayed during the demo are **SIMULATED DATA** (except real OpenStreetMap Mumbai hospital names/coordinates).

## Launch
```bash
make demo
# Opens local server at http://127.0.0.1:8000 (SQLite + Shapely fallback if Docker/OSRM absent)
```

## 5-Minute Walkthrough
1. **Crew 3-Tap Intake (`/crew`):**
   - Point out the persistent `SIMULATED DATA` badge, Data Sources panel, and clinical disclaimer footer.
   - Tap `Stroke` -> `Adult` -> `Use GPS` (3 taps total). Top-3 capability-matched hospitals render with P50/P90 ETA, confidence badge, data age, and reason bullets.
   - Show the always-available `"Pick Nearest ED (No Form)"` escape hatch (never blocked).
2. **Offline Resilience (`/crew`):**
   - Toggle browser offline (`DevTools -> Network -> Offline`): cached recommendations and data ages remain visible.
   - Tap `Go` then `Arrived` offline (queued in IndexedDB outbox), restore network, and show automatic FIFO replay.
3. **Hospital Pre-Alert & Diversion (`/hospital`):**
   - Select the assigned hospital (`X-Hospital-Id`), verify the incoming zero-PII pre-alert checklist, and demonstrate 10-second bed/equipment stepper updates.
   - Click `Cannot Accept` -> pick a reason chip (`No ICU Bed`): ReadyRoute excludes that hospital and automatically re-ranks & dispatches a new pre-alert in under 2 seconds.
4. **Dispatcher Console & Monsoon/Flood Routing (`/dispatcher`):**
   - Toggle **Monsoon Mode** and toggle/draw a flood closure polygon on the map; re-dispatch a case to show flood avoidance and corridor/monsoon ETA widening.
   - Demonstrate a 1-tap crew/dispatcher override chip (`Patient Request`) logged immediately with no blocking modal.
5. **Family Tracker (`/family/{token}`):**
   - Open the generated Family Link from `/crew` and verify strictly 3 fields are visible (`destination`, `eta`, `status`).
