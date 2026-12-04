from __future__ import annotations

from typing import Any

from backend.interfaces import Clock
from backend.models import ClosureZone, Hospital, LatLon, RouteResult


class HybridRouter:
    def __init__(self, config: dict[str, Any] | None = None, osrm_url: str | None = None) -> None:
        self.config = config or {}
        self.osrm_url = osrm_url

    def route(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> RouteResult:
        raise NotImplementedError("M4: routing layer is not implemented yet")

    def travel_time_between(
        self,
        h1: Hospital,
        h2: Hospital,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> float:
        raise NotImplementedError("M4: routing layer is not implemented yet")
