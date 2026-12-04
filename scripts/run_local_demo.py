#!/usr/bin/env python3
"""Local SQLite + Shapely fallback launcher for `make demo` when Docker is unavailable."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    port = int(os.environ.get("PORT", "8000"))
    city_pack = os.environ.get("CITY_PACK", "mumbai")
    print(f"Starting ReadyRoute local demo (city_pack={city_pack}, SQLite+Shapely fallback) on http://127.0.0.1:{port}")
    print("  Crew PWA:           http://127.0.0.1:{}/crew".format(port))
    print("  Dispatcher Console: http://127.0.0.1:{}/dispatcher".format(port))
    print("  Hospital Dashboard: http://127.0.0.1:{}/hospital".format(port))
    print("  NOTE: Readiness, traffic, and case feeds are SIMULATED DATA.")
    uvicorn.run("backend.api.main:app", host="127.0.0.1", port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
