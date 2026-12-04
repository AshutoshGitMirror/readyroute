# ReadyRoute Stubs & Stand-Ins

Every stand-in component replacing a real-world integration or unavailable infrastructure dependency is listed here.

| Component | What is stubbed | How the UI labels it | What real system would replace it |
| --- | --- | --- | --- |
| Hospital readiness feed (`simulator/`) | Simulated HL7/API bed, ventilator, specialist, equipment, and blood availability streams | Persistent `SIMULATED DATA` badge on all readiness views + tier badge (`Tier A simulated feed` / `Tier B manual` / `Tier C priors`) | Hospital Information System (HIS) / ABDM-linked live bed & roster APIs |
| Pre-alert SMS / WhatsApp notifier (`backend/prealert/notifier.py`) | Logs structured notification events to console and audit store instead of sending real messages | Labelled `Demo notification stub (console log only)` in dispatcher/hospital panels | Hospital paging gateway, WhatsApp Business API, or 108 SMS gateway |
| Click-to-call hospital link (`web/` dispatcher console) | `tel:` demo action that logs a simulated call event rather than placing a VoIP call | Labelled `Demo call action` | 108 / hospital telephony / SIP bridge |
| Traffic & Monsoon congestion (`citypacks/*/traffic_profile.yaml`) | Hand-authored corridor multipliers, spreads, and Monsoon mode flag instead of live traffic | Data sources panel shows `traffic_model_version` and `Simulated traffic profile` | Licensed live traffic API (Google/HERE/TomTom/Mumbai Traffic Police feed) |
| ML ETA correction (`backend/routing/ml_model.py`) | Gradient-boosted residual model trained on simulator-generated trips (circular validation) | Data sources panel and `docs/MODEL_CARD.md` state `Trained on synthetic trips` | Model trained on anonymised historical 108 ambulance GPS trip logs |
| Ambulance GPS telemetry (`simulator/`) | Simulated position ticks along candidate route polyline every 15 seconds | Labelled `Simulated ambulance GPS` | In-vehicle AVL / MDT GPS hardware or mobile crew telemetry |
| Local database & cache (when Docker unavailable) | SQLite + Shapely + in-process `ReadinessStore` behind repository interfaces | Data sources panel shows active storage backend (`sqlite` vs `postgis`) | Managed PostgreSQL with PostGIS + Redis |
| Routing backend fallback (when local OSRM container unavailable) | Straight-line Haversine * 1.4 circuity (`estimated`) or public OSRM demo (`osrm_public`) | Data sources panel displays `routing_backend: estimated` or `osrm_public` | Self-hosted `osrm-routed` with Mumbai-region OSM `.pbf` extract |
