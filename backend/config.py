from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any
import yaml


ROOT_DIR = Path(__file__).resolve().parent.parent


def load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_city_pack_name() -> str:
    return os.environ.get("CITY_PACK", "mumbai")


def get_city_pack_dir(pack_name: str | None = None) -> Path:
    name = pack_name or get_city_pack_name()
    return ROOT_DIR / "citypacks" / name


def load_matching_config(pack_name: str | None = None) -> dict[str, Any]:
    matching = load_yaml(ROOT_DIR / "config" / "matching.yaml")
    ttl = load_yaml(ROOT_DIR / "config" / "ttl.yaml")
    pack_dir = get_city_pack_dir(pack_name)

    cond_reqs_path = pack_dir / "condition_requirements.yaml"
    priors_path = pack_dir / "priors.yaml"
    traffic_path = pack_dir / "traffic_profile.yaml"

    cond_reqs = load_yaml(cond_reqs_path) if cond_reqs_path.exists() else {}
    priors = load_yaml(priors_path) if priors_path.exists() else {}
    traffic = load_yaml(traffic_path) if traffic_path.exists() else {}

    combined = {
        **matching,
        **ttl,
        "condition_requirements": cond_reqs.get("conditions", cond_reqs),
        "priors": priors.get("priors", priors),
        "traffic_profile": traffic,
    }
    digest = hashlib.sha256(
        yaml.safe_dump(combined, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    combined["assumptions_hash"] = digest
    return combined
