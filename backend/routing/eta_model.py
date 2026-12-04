from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import numpy as np
from sklearn.linear_model import Ridge


_MODEL_CACHE: dict[str, tuple[list[float], float, list[float], float]] = {}


class ResidualETAModel:
    """
    Lightweight scikit-learn residual ETA & quantile spread model trained deterministically
    on synthetic Mumbai corridor travel-time samples (provenance: simulated).
    Zero system-clock calls; purely deterministic given config and timestamp.
    """

    def __init__(self, traffic_profile: dict[str, Any]) -> None:
        self.traffic_profile = traffic_profile
        self.version = str(traffic_profile.get("version", "mumbai-traffic-0.1"))
        cache_key = f"{self.version}:{sorted((traffic_profile.get('hourly_multipliers') or {}).items())}"
        cached = _MODEL_CACHE.get(cache_key)
        if cached is not None:
            self._res_coef, self._res_intercept, self._spread_coef, self._spread_intercept = cached
            return
        self._p50_res_model = Ridge(alpha=1.0)
        self._spread_model = Ridge(alpha=1.0)
        self._fit_deterministic()
        _MODEL_CACHE[cache_key] = (
            self._res_coef,
            self._res_intercept,
            self._spread_coef,
            self._spread_intercept,
        )

    def _features(self, base_min: float, hour_float: float, is_weekend: float, monsoon: float, corr_mult: float) -> list[float]:
        angle = 2.0 * math.pi * (hour_float / 24.0)
        return [
            base_min,
            math.sin(angle),
            math.cos(angle),
            is_weekend,
            monsoon,
            corr_mult,
            base_min * monsoon,
        ]

    def _fit_deterministic(self) -> None:
        rng = np.random.default_rng(202604)
        hourly = self.traffic_profile.get("hourly_multipliers") or {}
        X_rows: list[list[float]] = []
        y_res: list[float] = []
        y_spread: list[float] = []

        for _ in range(400):
            base_min = float(rng.uniform(3.0, 45.0))
            hour_f = float(rng.uniform(0.0, 24.0))
            is_wknd = float(rng.random() < (2.0 / 7.0))
            monsoon = float(rng.random() < 0.30)
            corr_mult = float(rng.uniform(1.0, 1.32))
            h_mult = float(hourly.get(str(int(hour_f) % 24), 1.3))
            # Synthetic residual correction around analytical base & congestion spread
            res = 0.04 * base_min * (h_mult - 1.0) + 1.2 * monsoon + float(rng.normal(0.0, 0.25))
            spread = base_min * (0.14 + 0.08 * max(0.0, h_mult - 1.0) + 0.16 * monsoon) + 0.6 * corr_mult
            X_rows.append(self._features(base_min, hour_f, is_wknd, monsoon, corr_mult))
            y_res.append(res)
            y_spread.append(max(1.0, spread))

        X = np.asarray(X_rows, dtype=float)
        self._p50_res_model.fit(X, np.asarray(y_res, dtype=float))
        self._spread_model.fit(X, np.asarray(y_spread, dtype=float))
        self._res_coef = [float(v) for v in self._p50_res_model.coef_]
        self._res_intercept = float(self._p50_res_model.intercept_)
        self._spread_coef = [float(v) for v in self._spread_model.coef_]
        self._spread_intercept = float(self._spread_model.intercept_)

    def predict(
        self,
        base_min: float,
        now: datetime,
        monsoon: bool,
        corr_mult: float,
    ) -> tuple[float, float]:
        """Return (eta_p50_min, eta_p90_min) using analytical multiplier + ML residual & spread."""
        hourly = self.traffic_profile.get("hourly_multipliers") or {}
        hour_f = now.hour + now.minute / 60.0
        hour_mult = float(hourly.get(str(now.hour), hourly.get(now.hour, 1.25)))
        is_wknd = 1.0 if now.weekday() >= 5 else 0.0
        if is_wknd:
            hour_mult *= float(self.traffic_profile.get("weekend_discount", 0.84))

        monsoon_mult = float(self.traffic_profile.get("monsoon_factor_default", 1.38)) if monsoon else 1.0
        analytical_p50 = base_min * hour_mult * corr_mult * monsoon_mult

        feats = self._features(base_min, hour_f, is_wknd, 1.0 if monsoon else 0.0, corr_mult)
        residual = self._res_intercept + sum(c * f for c, f in zip(self._res_coef, feats))
        # Clamp residual smoothly so time-of-day monotonicity is always preserved
        residual_clamped = max(-0.08 * analytical_p50, min(0.15 * analytical_p50, residual))
        eta_p50 = max(1.5, analytical_p50 + max(0.0, residual_clamped))

        ml_spread = max(1.0, self._spread_intercept + sum(c * f for c, f in zip(self._spread_coef, feats)))
        spread_scale = (0.12 + 0.14 * max(0.0, hour_mult - 0.88)) * (
            float(self.traffic_profile.get("monsoon_spread_factor", 1.55)) if monsoon else 1.0
        )
        spread = max(1.0, 0.5 * ml_spread + 0.5 * (eta_p50 * spread_scale))
        if monsoon:
            spread = max(spread * 1.15, eta_p50 * 0.28)
        eta_p90 = eta_p50 + spread
        return round(eta_p50, 2), round(eta_p90, 2)
