# Privacy & Data Protection Design

ReadyRoute **follows the data-minimisation, purpose-limitation and storage-limitation principles of India's Digital Personal Data Protection Act, 2023** (no legal compliance or certification is claimed).

## Core Safeguards
1. **Strict Pre-Alert Allowlist (`PreAlertPayload`, `extra="forbid"`, JSON Schema `additionalProperties: false`):**
   - Outbound hospital pre-alerts contain **only**: `case_ref`, `eta_p50`, `eta_p90`, `condition`, `age_band`, `sex_for_clinical_use`, `vitals_bands` (categorical bands only), `onset_band`, `ambulance_ref`, `status`, `provenance`.
   - Patient names, phone numbers, home addresses, Aadhaar/government IDs, photos, exact GPS origin coordinates, and free-text clinical notes are strictly rejected by schema validation and property-based fuzz testing (`test_a11_privacy_allowlist_and_fuzz`).
2. **Role & Hospital Isolation (`test_a12_access_control`):**
   - Requests with `X-Role: hospital` and `X-Hospital-Id` can read only cases assigned to their own hospital; accessing other hospitals' cases or pre-alerts returns `HTTP 403`.
3. **Minimal Read-Only Family Tracker (`/family/{token}`):**
   - Exposes strictly 3 fields: `destination`, `eta`, and `status`—zero clinical condition, vitals, age, or location data.
4. **24-Hour Storage Limitation (`POST /api/admin/purge-expired`, `test_a18_retention_purge`):**
   - After 24 hours past case closure on the simulated clock, clinical case fields (`condition`, `age_band`, `vitals_bands`, `origin`) are purged while anonymized operational audit events remain intact.
5. **No External Telemetry:** SMS/WhatsApp notifications are stubbed to local in-memory/stdout logs (`STUBS.md`); zero third-party analytics or patient-data egress occurs.
