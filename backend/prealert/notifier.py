from __future__ import annotations

import logging
import threading
from collections import defaultdict

from backend.models import PreAlertPayload

logger = logging.getLogger("readyroute.prealert")


class ConsoleSMSWhatsAppStubNotifier:
    """
    In-memory + console stub notifier implementing Section 13 allowlisted pre-alerts
    (simulating SMS/WhatsApp dispatch without external network dependencies).
    NEVER logs or accepts fields outside PreAlertPayload.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_hospital: dict[str, list[PreAlertPayload]] = defaultdict(list)

    def send_prealert(self, hospital_id: str, payload: PreAlertPayload) -> None:
        validated = PreAlertPayload.model_validate(payload.model_dump())
        with self._lock:
            self._by_hospital[hospital_id].append(validated)
        # Emit structured console stub with strictly allowlisted summary only
        logger.info(
            "PREALERT_STUB hospital=%s case_ref=%s condition=%s status=%s eta_p50=%d",
            hospital_id,
            validated.case_ref,
            validated.condition,
            validated.status,
            validated.eta_p50_min,
        )

    def get_prealerts(self, hospital_id: str) -> list[PreAlertPayload]:
        with self._lock:
            return list(self._by_hospital.get(hospital_id, []))
