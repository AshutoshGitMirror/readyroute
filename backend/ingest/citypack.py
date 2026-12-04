from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from backend.config import get_city_pack_dir
from backend.models import ClosureZone, Hospital, HospitalProvenance


def load_city_pack(pack_name: str | None = None) -> tuple[list[Hospital], list[ClosureZone]]:
    """Load hospitals.csv and closure_zones.geojson for the selected city pack (CITY_PACK env var)."""
    pack_dir: Path = get_city_pack_dir(pack_name)
    hospitals_path = pack_dir / "hospitals.csv"
    closures_path = pack_dir / "closure_zones.geojson"

    if not hospitals_path.exists():
        raise FileNotFoundError(f"City pack hospitals file not found: {hospitals_path}")

    hospitals: list[Hospital] = []
    with open(hospitals_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            caps = {c.strip() for c in (row.get("capabilities") or "").split("|") if c.strip()}
            hospitals.append(
                Hospital(
                    id=row["id"].strip(),
                    name=row["name"].strip(),
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                    ownership=row["ownership"].strip(),  # type: ignore[arg-type]
                    tier=row["tier"].strip(),  # type: ignore[arg-type]
                    capabilities=caps,
                    feed_type=row["feed_type"].strip(),  # type: ignore[arg-type]
                    provenance=HospitalProvenance(
                        name_coords=row["provenance_name_coords"].strip(),  # type: ignore[arg-type]
                        capabilities=row["provenance_capabilities"].strip(),  # type: ignore[arg-type]
                    ),
                    source_ref=row["source_ref"].strip(),
                )
            )

    closures: list[ClosureZone] = []
    if closures_path.exists():
        data: dict[str, Any] = json.loads(closures_path.read_text(encoding="utf-8"))
        for idx, feat in enumerate(data.get("features", []), 1):
            props = feat.get("properties") or {}
            geom = feat.get("geometry") or {}
            if geom.get("type") != "Polygon":
                continue
            coords = geom.get("coordinates") or []
            outer_ring = coords[0] if coords else []
            closures.append(
                ClosureZone(
                    id=str(props.get("id") or f"FZ_{idx}"),
                    name=str(props.get("name") or f"Closure Zone {idx}"),
                    polygon=[[float(pt[0]), float(pt[1])] for pt in outer_ring],
                    kind=str(props.get("kind") or "flood"),  # type: ignore[arg-type]
                    level=str(props.get("level") or "risk"),  # type: ignore[arg-type]
                )
            )

    return hospitals, closures
