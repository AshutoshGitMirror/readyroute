from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from backend.models import (
    ClosureZone,
    Hospital,
    LatLon,
    PreAlertPayload,
    ReadinessSnapshot,
    RouteResult,
)


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...


@runtime_checkable
class ReadinessStore(Protocol):
    def get_latest(self, hospital_id: str) -> list[ReadinessSnapshot]: ...
    def get_all_latest(self) -> dict[str, list[ReadinessSnapshot]]: ...
    def put(self, snapshot: ReadinessSnapshot) -> None: ...


@runtime_checkable
class Router(Protocol):
    def route(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> RouteResult: ...

    def travel_time_between(
        self,
        h1: Hospital,
        h2: Hospital,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> float: ...


@runtime_checkable
class Notifier(Protocol):
    def send_prealert(self, hospital_id: str, payload: PreAlertPayload) -> str: ...
    def send_sms_fallback(self, hospital_id: str, case_ref: str, reason: str) -> None: ...
