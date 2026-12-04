from __future__ import annotations

from datetime import datetime, timezone

from backend.clock import SimulatedClock
from backend.config import load_matching_config
from backend.matching.engine import rank
from backend.models import Case, Hospital, LatLon


def test_rank_degraded_when_no_capable_hospital() -> None:
    now = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    clock = SimulatedClock(now)
    cfg = load_matching_config("mumbai")
    h1 = Hospital(
        id="ED_ONLY_1",
        name="Primary ED",
        lat=19.02,
        lon=72.84,
        ownership="public_bmc",
        tier="primary",
        capabilities={"ed_24x7"},
        feed_type="none",
    )
    case = Case(
        id="c-deg-1",
        created_at=now,
        condition="stroke",
        age_band="adult",
        origin=LatLon(lat=19.01, lon=72.83),
        ambulance_ref="AMB-01",
    )
    rec = rank(case, [h1], {}, [], [], clock, cfg)
    assert rec.degraded is True
    assert rec.degraded_reason == "NO_CAPABLE_HOSPITAL"
    assert rec.ranked == []
    assert rec.nearest_ed is not None
    assert rec.nearest_ed.hospital_id == "ED_ONLY_1"
    assert len(rec.nearest_eds) == 1
