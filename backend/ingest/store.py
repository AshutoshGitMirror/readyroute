from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from backend.models import ReadinessSnapshot


class InMemoryReadinessStore:
    """Thread-safe in-memory ReadinessStore keeping latest snapshot per (hospital_id, source)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_hosp_source: dict[tuple[str, str], ReadinessSnapshot] = {}

    def put(self, snapshot: ReadinessSnapshot) -> None:
        with self._lock:
            key = (snapshot.hospital_id, snapshot.source)
            existing = self._by_hosp_source.get(key)
            if existing is None or snapshot.observed_at >= existing.observed_at:
                self._by_hosp_source[key] = snapshot

    def get_latest(self, hospital_id: str) -> list[ReadinessSnapshot]:
        with self._lock:
            items = [
                snap
                for (hid, _), snap in self._by_hosp_source.items()
                if hid == hospital_id
            ]
            return sorted(items, key=lambda s: (s.source, s.observed_at))

    def get_all_latest(self) -> dict[str, list[ReadinessSnapshot]]:
        with self._lock:
            grouped: dict[str, list[ReadinessSnapshot]] = {}
            for (hid, _), snap in self._by_hosp_source.items():
                grouped.setdefault(hid, []).append(snap)
            for hid in grouped:
                grouped[hid].sort(key=lambda s: (s.source, s.observed_at))
            return grouped

    def clear(self) -> None:
        with self._lock:
            self._by_hosp_source.clear()


class SQLiteReadinessStore:
    """SQLite-backed ReadinessStore keeping latest snapshot per (hospital_id, source) plus append-only history."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS readiness_latest (
                    hospital_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (hospital_id, source)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS readiness_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    hospital_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )

    def put(self, snapshot: ReadinessSnapshot) -> None:
        payload_json = snapshot.model_dump_json()
        obs_iso = snapshot.observed_at.isoformat()
        rec_iso = snapshot.received_at.isoformat()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO readiness_history (hospital_id, source, observed_at, received_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (snapshot.hospital_id, snapshot.source, obs_iso, rec_iso, payload_json),
            )
            row = self._conn.execute(
                "SELECT observed_at FROM readiness_latest WHERE hospital_id = ? AND source = ?",
                (snapshot.hospital_id, snapshot.source),
            ).fetchone()
            if row is None or obs_iso >= row[0]:
                self._conn.execute(
                    """
                    INSERT INTO readiness_latest (hospital_id, source, observed_at, payload_json)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(hospital_id, source) DO UPDATE SET
                        observed_at = excluded.observed_at,
                        payload_json = excluded.payload_json
                    """,
                    (snapshot.hospital_id, snapshot.source, obs_iso, payload_json),
                )

    def get_latest(self, hospital_id: str) -> list[ReadinessSnapshot]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM readiness_latest WHERE hospital_id = ? ORDER BY source, observed_at",
                (hospital_id,),
            ).fetchall()
            return [ReadinessSnapshot.model_validate(json.loads(r[0])) for r in rows]

    def get_all_latest(self) -> dict[str, list[ReadinessSnapshot]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT hospital_id, payload_json FROM readiness_latest ORDER BY hospital_id, source, observed_at"
            ).fetchall()
            grouped: dict[str, list[ReadinessSnapshot]] = {}
            for hid, payload_json in rows:
                grouped.setdefault(hid, []).append(
                    ReadinessSnapshot.model_validate(json.loads(payload_json))
                )
            return grouped

    def close(self) -> None:
        with self._lock:
            self._conn.close()
