# Mumbai City Pack Sources & Provenance

- **Retrieved at (UTC):** `2026-12-04T15:41:25.559822+00:00`
- **Overpass endpoint:** `https://maps.mail.ru/osm/tools/overpass/api/interpreter`
- **HTTP status:** `200`
- **Bounding box:** `(18.89, 72.77, 19.28, 72.99)` (South, West, North, East covering Greater Mumbai)
- **Raw elements returned:** `1087`
- **Filtered & deduplicated hospitals written:** `36` (`citypacks/mumbai/hospitals.csv`)
- **Anonymised mode:** `False`

## Overpass Query
```overpassql
[out:json][timeout:45];
(
  node["amenity"="hospital"](18.89,72.77,19.28,72.99);
  way["amenity"="hospital"](18.89,72.77,19.28,72.99);
  relation["amenity"="hospital"](18.89,72.77,19.28,72.99);
);
out center tags;
```

## Provenance Breakdown
- **`provenance_name_coords = real`:** All 36 hospital names (unless `--anonymise` is used), coordinates (`lat`, `lon`), and `source_ref` (`osm:node|way|relation/<id>`) come directly from the OpenStreetMap Overpass query above.
- **`provenance_capabilities = simulated`:** Capability tags (`ed_24x7`, `icu`, `ventilation`, `ct_24x7`, `cath_lab`, `stroke_unit`, `trauma_l1`, `trauma_l2`, `obstetrics`, `blood_bank`, `cardiology`), `tier`, `ownership`, and `feed_type` are **rule-based simulated values** derived from OSM tags (`operator:type`, `emergency`, `beds`, `healthcare:speciality`) and hospital name heuristics. They have NOT been clinically verified against BMC/state registries.
- **Tier distribution (simulated):** {'tertiary': 20, 'secondary': 10, 'primary': 6}
- **Feed-type distribution (simulated):** {'automated': 17, 'manual': 16, 'none': 3}
- **Other pack files:** `condition_requirements.yaml` (clinical review pending), `priors.yaml` (simulated baseline priors), `traffic_profile.yaml` (simulated Mumbai arterial speed multipliers), `closure_zones.geojson` (4 chronic BMC waterlogging zones defaulted to `risk` level for demo).
