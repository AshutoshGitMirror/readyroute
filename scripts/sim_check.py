#!/usr/bin/env python3
"""Verify M2 WorldSimulator and ReadinessStore (`make sim-check`)."""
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
from backend.ingest.store import InMemoryReadinessStore, SQLiteReadinessStore
from backend.models import LatLon
from simulator.world import WorldSimulator


def main() -> int:
    hospitals, closures = load_city_pack("mumbai")
    cfg = load_matching_config("mumbai")
    start = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)

    # Run 1
    clock1 = SimulatedClock(start)
    store1 = InMemoryReadinessStore()
    sim1 = WorldSimulator(hospitals, closures, cfg, clock1, store1, seed=2026, monsoon=False)
    sim1.step(240)

    # Run 2 (determinism check)
    clock2 = SimulatedClock(start)
    store2 = InMemoryReadinessStore()
    sim2 = WorldSimulator(hospitals, closures, cfg, clock2, store2, seed=2026, monsoon=False)
    sim2.step(240)

    now = clock1.now()
    all_1 = store1.get_all_latest()
    all_2 = store2.get_all_latest()
    assert list(all_1.keys()) == list(all_2.keys()), "Determinism failed on hospital keys"
    for hid in all_1:
        assert [s.model_dump_json() for s in all_1[hid]] == [s.model_dump_json() for s in all_2[hid]], f"Determinism failed for {hid}"

    tier_a_ages: list[float] = []
    tier_b_ages: list[float] = []
    tier_c_count = 0

    for h in hospitals:
        truth = sim1.get_truth(h.id)
        assert 0 <= truth.icu_beds_free <= truth.icu_beds_cap
        assert 0 <= truth.ventilators_free <= truth.ventilators_cap
        assert 0 <= truth.ed_beds_free <= truth.ed_beds_cap

        snaps = store1.get_latest(h.id)
        if h.feed_type == "automated":
            assert snaps, f"Tier A hospital {h.id} missing snapshot"
            tier_a_ages.append((now - snaps[0].observed_at).total_seconds() / 60.0)
        elif h.feed_type == "manual":
            assert snaps, f"Tier B hospital {h.id} missing snapshot"
            tier_b_ages.append((now - snaps[0].observed_at).total_seconds() / 60.0)
        else:
            assert len(snaps) == 0, f"Tier C hospital {h.id} should not emit feed snapshots"
            tier_c_count += 1

    # SQLite round-trip check
    sql_store = SQLiteReadinessStore(":memory:")
    for snaps in all_1.values():
        for s in snaps:
            sql_store.put(s)
    assert len(sql_store.get_all_latest()) == len(all_1)
    sql_store.close()

    # Traffic perturbation & monsoon check
    o = LatLon(lat=19.0176, lon=72.8562)
    d = LatLon(lat=19.1313, lon=72.8246)
    t_dry = sim1.true_travel_time_min(o, d, datetime(2026, 6, 15, 3, 0, tzinfo=timezone.utc), monsoon=False)
    t_peak = sim1.true_travel_time_min(o, d, datetime(2026, 6, 15, 13, 0, tzinfo=timezone.utc), monsoon=False)  # 18:30 IST
    t_monsoon = sim1.true_travel_time_min(o, d, datetime(2026, 6, 15, 13, 0, tzinfo=timezone.utc), monsoon=True)
    assert t_peak > t_dry and t_monsoon > t_peak, f"Expected t_monsoon({t_monsoon}) > t_peak({t_peak}) > t_dry({t_dry})"

    print(
        f"SIM_CHECK PASSED: hospitals={len(hospitals)}, "
        f"TierA_median_age={statistics.median(tier_a_ages):.1f}m (n={len(tier_a_ages)}), "
        f"TierB_median_age={statistics.median(tier_b_ages):.1f}m (n={len(tier_b_ages)}), "
        f"TierC_unobserved={tier_c_count}, "
        f"travel_dry={t_dry}m, travel_peak={t_peak}m, travel_monsoon={t_monsoon}m, "
        f"determinism=OK, sqlite_store=OK."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
