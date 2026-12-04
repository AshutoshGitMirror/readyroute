from __future__ import annotations

from typing import Any

from backend.interfaces import Clock, Router
from backend.models import Case, ClosureZone, Hold, Hospital, ReadinessSnapshot, Recommendation


def rank(
    case: Case,
    hospitals: list[Hospital],
    snapshots: dict[str, list[ReadinessSnapshot]] | dict[str, ReadinessSnapshot] | list[ReadinessSnapshot],
    holds: list[Hold],
    closures: list[ClosureZone],
    clock: Clock,
    config: dict[str, Any],
    router: Router | None = None,
    monsoon: bool = False,
) -> Recommendation:
    raise NotImplementedError("M3: matching engine rank() is not implemented yet")
