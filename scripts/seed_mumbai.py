#!/usr/bin/env python3
"""
Seed Mumbai hospital city pack from OpenStreetMap Overpass API.
Records query URL, Overpass QL, retrieval timestamp, and rule-based capability derivation
in citypacks/mumbai/SOURCES.md. Supports --anonymise (DECISIONS.md D2).
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
CITYPACK_DIR = ROOT / "citypacks" / "mumbai"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
MUMBAI_BBOX = (18.89, 72.77, 19.28, 72.99)  # (south, west, north, east)

OVERPASS_QUERY = f"""
[out:json][timeout:45];
(
  node["amenity"="hospital"]({MUMBAI_BBOX[0]},{MUMBAI_BBOX[1]},{MUMBAI_BBOX[2]},{MUMBAI_BBOX[3]});
  way["amenity"="hospital"]({MUMBAI_BBOX[0]},{MUMBAI_BBOX[1]},{MUMBAI_BBOX[2]},{MUMBAI_BBOX[3]});
  relation["amenity"="hospital"]({MUMBAI_BBOX[0]},{MUMBAI_BBOX[1]},{MUMBAI_BBOX[2]},{MUMBAI_BBOX[3]});
);
out center tags;
""".strip()

EXCLUDE_KEYWORDS = (
    "eye", "ophthalm", "dental", "dentist", "vet", "veterinary", "animal",
    "ayurved", "homeopath", "homoeopath", "unani", "cosmetic", "skin",
    "physiotherapy", "diagnostic", "pathology", "pharmacy", "dialysis",
    "psychiatric", "mental", "ent ", "ent hospital", "plastic surgery",
    "fertility", "ivf", "blood bank", "cancer",
)

MAJOR_PUBLIC_KEYWORDS = (
    "kem", "k.e.m", "king edward", "lokmanya tilak", "ltmg", "sion hospital", "nair hospital",
    "b.y.l. nair", "byl nair", "cooper", "jj hospital", "j.j. hospital", "sir j.j",
    "grant medical", "st. george", "cama", "gokuldas tejpal", "gt hospital",
    "rajawadi", "shatabdi", "bhagwati", "balasaheb thackeray trauma", "balasaheb thackerey trauma",
    "bhabha", "v.n. desai", "vn desai", "mt agarwal", "mulund general", "esic", "railway hospital",
)

MAJOR_PRIVATE_TRUST_KEYWORDS = (
    "lilavati", "kokilaben", "hinduja", "nanavati", "jaslok", "breach candy",
    "bombay hospital", "saifee", "h.n. reliance", "hn reliance", "reliance foundation",
    "fortis", "hiranandani", "holy family", "holy spirit", "kohinoor",
    "wockhardt", "seven hills", "sevenhills", "jupiter", "s.l. raheja", "raheja",
    "global hospital", "gleneagles", "bhatia", "masina",
)


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _slug_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())[:16]


def _classify_hospital(tags: dict[str, str], name: str, idx_rank: int) -> tuple[str, str, set[str], str]:
    """Rule-based simulated ownership, tier, capabilities, and feed_type derivation."""
    lname = name.lower()
    op_type = (tags.get("operator:type") or tags.get("ownership") or "").lower()
    operator = (tags.get("operator") or "").lower()
    spec = (tags.get("healthcare:speciality") or "").lower()
    emergency = (tags.get("emergency") or "").lower()

    # Ownership heuristic
    if any(k in lname or k in operator for k in ("bmc", "mcgm", "municipal", "kem", "k.e.m", "king edward", "lokmanya tilak", "ltmg", "sion", "nair", "cooper", "rajawadi", "bhagwati", "shatabdi", "bhabha", "kasturba", "desai", "thackeray trauma", "thackerey trauma")):
        ownership = "public_bmc"
    elif any(k in lname or k in operator for k in ("jj ", "j.j.", "st. george", "cama", "gokuldas", "gt ", "esic", "government", "railway")) or op_type == "government":
        ownership = "public_other"
    elif any(k in lname or k in operator for k in ("trust", "mission", "holy", "lilavati", "hinduja", "jaslok", "bombay hospital", "saifee", "masina", "wadia", "raheja", "bhatia")) or op_type == "ngo":
        ownership = "trust"
    else:
        ownership = "private"

    # Tier heuristic
    is_major_pub = any(k in lname for k in MAJOR_PUBLIC_KEYWORDS)
    is_major_priv = any(k in lname for k in MAJOR_PRIVATE_TRUST_KEYWORDS)
    beds_str = tags.get("beds") or ""
    beds_num = int(beds_str) if beds_str.isdigit() else 0

    if is_major_pub or is_major_priv or beds_num >= 150 or "medical college" in lname:
        tier = "tertiary"
    elif "maternity" in lname or "nursing" in lname or "polyclinic" in lname or "children" in lname:
        tier = "primary"
    elif emergency == "yes" or beds_num >= 40 or idx_rank < 28:
        tier = "secondary"
    else:
        tier = "primary"

    # Simulated capabilities (explicitly tagged provenance_capabilities=simulated)
    caps: set[str] = {"ed_24x7"}
    if tier == "tertiary":
        caps.update({"icu", "ventilation", "ct_24x7", "blood_bank", "cardiology", "obstetrics"})
        if any(k in lname for k in ("kem", "k.e.m", "king edward", "lokmanya tilak", "sion", "nair", "cooper", "jj", "j.j.", "lilavati", "kokilaben", "hinduja", "nanavati", "jaslok", "bombay", "saifee", "reliance", "fortis", "hiranandani", "wockhardt", "global", "gleneagles", "seven")):
            caps.update({"cath_lab", "stroke_unit", "trauma_l1"})
        else:
            caps.update({"trauma_l2"})
        if "trauma" in lname:
            caps.add("trauma_l1")
    elif tier == "secondary":
        caps.update({"icu", "ventilation", "obstetrics", "blood_bank"})
        if "maternity" not in lname:
            caps.update({"ct_24x7", "trauma_l2"})
        if any(k in lname or k in spec for k in ("heart", "cardiac", "cardio", "multi", "apex", "criticare")):
            caps.update({"cardiology", "cath_lab"})
    else:
        if emergency == "yes":
            caps.add("icu")
        if "maternity" in lname:
            caps.add("obstetrics")

    # Feed type mix across Mumbai hospitals (reflects automated / manual / none)
    if tier == "tertiary":
        feed_type = "automated" if idx_rank % 3 != 2 else "manual"
    elif tier == "secondary":
        feed_type = "manual" if idx_rank % 3 != 0 else "automated"
    else:
        feed_type = "none" if idx_rank % 2 == 1 else "manual"

    return ownership, tier, caps, feed_type


OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]


def fetch_overpass() -> tuple[list[dict[str, Any]], int, str]:
    headers = {
        "User-Agent": "ReadyRoute-CityPackSeed/0.1 (research prototype)",
        "Accept": "application/json, text/plain, */*",
    }
    last_err: Exception | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            with httpx.Client(timeout=60.0, headers=headers) as client:
                resp = client.post(endpoint, data={"data": OVERPASS_QUERY})
                resp.raise_for_status()
                payload = resp.json()
                return payload.get("elements", []), resp.status_code, endpoint
        except Exception as exc:
            last_err = exc
            print(f"Warning: {endpoint} failed ({exc}); trying next mirror...", file=sys.stderr)
    raise RuntimeError(f"All Overpass endpoints failed; last error: {last_err}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed Mumbai city pack from Overpass API.")
    parser.add_argument("--anonymise", action="store_true", help="Anonymise hospital names while keeping real coordinates (DECISIONS.md D2).")
    parser.add_argument("--target-count", type=int, default=36, help="Target number of hospitals (>=25).")
    args = parser.parse_args()

    CITYPACK_DIR.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc)
    retrieved_date = retrieved_at.strftime("%Y-%m-%d")

    print("Querying Overpass API for Mumbai hospitals...")
    elements, status_code, endpoint_used = fetch_overpass()
    print(f"Overpass ({endpoint_used}) returned {len(elements)} raw elements (HTTP {status_code}).")

    candidates: list[dict[str, Any]] = []
    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("name:en") or "").strip()
        if not name:
            continue
        lname = name.lower()
        if any(bad in lname for bad in EXCLUDE_KEYWORDS):
            continue

        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lon is None:
            continue
        lat_f, lon_f = float(lat), float(lon)

        score = 0
        if any(k in lname for k in MAJOR_PUBLIC_KEYWORDS):
            score += 100
        if any(k in lname for k in MAJOR_PRIVATE_TRUST_KEYWORDS):
            score += 90
        if tags.get("emergency") == "yes":
            score += 25
        if tags.get("beds"):
            score += 20
        if tags.get("wikidata") or tags.get("wikipedia"):
            score += 15
        if el.get("type") in ("way", "relation"):
            score += 5
        if "hospital" in lname:
            score += 5

        candidates.append({
            "osm_type": el.get("type"),
            "osm_id": el.get("id"),
            "name": name,
            "lat": round(lat_f, 6),
            "lon": round(lon_f, 6),
            "tags": tags,
            "score": score,
        })

    # Deduplicate across all candidates (higher score wins)
    candidates.sort(key=lambda c: (-c["score"], c["name"], c["osm_id"]))
    deduped: list[dict[str, Any]] = []
    for cand in candidates:
        dup = False
        c_slug = _slug_key(cand["name"])
        for ex in deduped:
            dist = _haversine_m(cand["lat"], cand["lon"], ex["lat"], ex["lon"])
            if dist < 220.0:
                dup = True
                break
            if c_slug[:10] and c_slug[:10] == _slug_key(ex["name"])[:10] and dist < 1200.0:
                dup = True
                break
        if not dup:
            deduped.append(cand)

    # Ensure tier diversity: take up to 20 tertiary, 10 secondary, 6 primary from deduped
    tertiary_cands = [c for c in deduped if _classify_hospital(c["tags"], c["name"], 0)[1] == "tertiary"][:20]
    secondary_cands = [c for c in deduped if _classify_hospital(c["tags"], c["name"], 22)[1] == "secondary"][:10]
    primary_cands = [c for c in deduped if _classify_hospital(c["tags"], c["name"], 32)[1] == "primary"][:6]
    selected = (tertiary_cands + secondary_cands + primary_cands)[: max(25, args.target_count)]
    if len(selected) < max(25, args.target_count):
        seen_ids = {(c["osm_type"], c["osm_id"]) for c in selected}
        for c in deduped:
            if (c["osm_type"], c["osm_id"]) not in seen_ids:
                selected.append(c)
                if len(selected) >= max(25, args.target_count):
                    break

    if len(selected) < 25:
        print(f"ERROR: Only {len(selected)} hospitals selected (<25 minimum).", file=sys.stderr)
        return 1

    rows: list[dict[str, str]] = []
    for idx, cand in enumerate(selected, 1):
        hid = f"MUM_{idx:03d}"
        display_name = f"Mumbai Hospital #{idx:02d}" if args.anonymise else cand["name"]
        ownership, tier, caps, feed_type = _classify_hospital(cand["tags"], cand["name"], idx - 1)
        rows.append({
            "id": hid,
            "name": display_name,
            "lat": f"{cand['lat']:.6f}",
            "lon": f"{cand['lon']:.6f}",
            "ownership": ownership,
            "tier": tier,
            "capabilities": "|".join(sorted(caps)),
            "feed_type": feed_type,
            "provenance_name_coords": "real",
            "provenance_capabilities": "simulated",
            "source_ref": f"osm:{cand['osm_type']}/{cand['osm_id']} (retrieved {retrieved_date})",
        })

    csv_path = CITYPACK_DIR / "hospitals.csv"
    fieldnames = [
        "id", "name", "lat", "lon", "ownership", "tier", "capabilities",
        "feed_type", "provenance_name_coords", "provenance_capabilities", "source_ref",
    ]
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    tier_counts = {t: sum(1 for r in rows if r["tier"] == t) for t in ("tertiary", "secondary", "primary")}
    feed_counts = {ft: sum(1 for r in rows if r["feed_type"] == ft) for ft in ("automated", "manual", "none")}

    sources_md = f"""# Mumbai City Pack Sources & Provenance

- **Retrieved at (UTC):** `{retrieved_at.isoformat()}`
- **Overpass endpoint:** `{endpoint_used}`
- **HTTP status:** `{status_code}`
- **Bounding box:** `{MUMBAI_BBOX}` (South, West, North, East covering Greater Mumbai)
- **Raw elements returned:** `{len(elements)}`
- **Filtered & deduplicated hospitals written:** `{len(rows)}` (`citypacks/mumbai/hospitals.csv`)
- **Anonymised mode:** `{args.anonymise}`

## Overpass Query
```overpassql
{OVERPASS_QUERY}
```

## Provenance Breakdown
- **`provenance_name_coords = real`:** All {len(rows)} hospital names (unless `--anonymise` is used), coordinates (`lat`, `lon`), and `source_ref` (`osm:node|way|relation/<id>`) come directly from the OpenStreetMap Overpass query above.
- **`provenance_capabilities = simulated`:** Capability tags (`ed_24x7`, `icu`, `ventilation`, `ct_24x7`, `cath_lab`, `stroke_unit`, `trauma_l1`, `trauma_l2`, `obstetrics`, `blood_bank`, `cardiology`), `tier`, `ownership`, and `feed_type` are **rule-based simulated values** derived from OSM tags (`operator:type`, `emergency`, `beds`, `healthcare:speciality`) and hospital name heuristics. They have NOT been clinically verified against BMC/state registries.
- **Tier distribution (simulated):** {tier_counts}
- **Feed-type distribution (simulated):** {feed_counts}
- **Other pack files:** `condition_requirements.yaml` (clinical review pending), `priors.yaml` (simulated baseline priors), `traffic_profile.yaml` (simulated Mumbai arterial speed multipliers), `closure_zones.geojson` (4 chronic BMC waterlogging zones defaulted to `risk` level for demo).
"""
    (CITYPACK_DIR / "SOURCES.md").write_text(sources_md, encoding="utf-8")
    print(f"Wrote {len(rows)} hospitals to {csv_path} and documented provenance in {CITYPACK_DIR / 'SOURCES.md'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
