#!/usr/bin/env python3
"""Verify M4 HybridRouter & ResidualETAModel calibration (`make routing-check`)."""
from __future__ import annotations

import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.clock import SimulatedClock
from backend.config import load_matching_config
from backend.ingest.citypack import load_city_pack
from backend.ingest.store import InMemoryReadinessStore
from backend.models import LatLon
from backend.routing.router import HybridRouter
from simulator.world import WorldSimulator


def main() -> int:
    hospitals, closures = load_city_pack("mumbai")
    cfg = load_matching_config("mumbai")
    router = HybridRouter(config=cfg)

    # Compare router ETA estimates against simulator's perturbed true travel times across Mumbai pairs
    base_dt = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(base_dt)
    sim = WorldSimulator(hospitals, closures, cfg, clock, InMemoryReadinessStore(), seed=2026)

    errors: list[float] = []
    p90_covered = 0
    total = 0
    origins = [
        LatLon(lat=19.0176, lon=72.8562),  # Dadar
        LatLon(lat=19.1197, lon=72.8464),  # Andheri
        LatLon(lat=18.9388, lon=72.8354),  # Fort / South Mumbai
        LatLon(lat=19.0760, lon=72.9080),  # Ghatkopar
    ]

    for hour in (3, 11, 18, 22):
        for monsoon in (False, True):
            c = SimulatedClock(datetime(2026, 6, 15, hour, 0, tzinfo=timezone.utc))
            for orig in origins:
                for hosp in hospitals[:10]:
                    dest = LatLon(lat=hosp.lat, lon=hosp.lon)
                    rr = router.route(orig, dest, [], c, monsoon=monsoon)
                    true_t = sim.true_travel_time_min(orig, dest, now=c.now(), monsoon=monsoon)
                    errors.append(abs(rr.eta_p50_min - true_t))
                    if true_t <= rr.eta_p90_min:
                        p90_covered += 1
                    total += 1

    mae = statistics.mean(errors)
    p90_cov = p90_covered / total
    assert mae < 12.0, f"Routing MAE too high: {mae:.2f} min"
    assert p90_cov >= 0.70, f"p90 coverage too low: {p90_cov:.2%}"

    print(
        f"ROUTING_CHECK PASSED: samples={total}, backend={router.route(origins[0], LatLon(lat=hospitals[0].lat, lon=hospitals[0].lon), [], clock).backend}, "
        f"MAE={mae:.2f}m, p90_coverage={p90_cov:.1%}, model_version={router.eta_model.version}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
