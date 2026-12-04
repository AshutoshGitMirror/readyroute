from __future__ import annotations

from datetime import datetime
from typing import Any


class SimulatedClock:
    def __init__(self, initial: datetime) -> None:
        self._now = initial

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: Any) -> datetime:
        self._now = self._now + delta
        return self._now

    def set(self, ts: datetime) -> None:
        self._now = ts
