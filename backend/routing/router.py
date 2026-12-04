from __future__ import annotations

import math
import os
from typing import Any

import httpx
from shapely.geometry import LineString, Polygon

from backend.interfaces import Clock
from backend.models import ClosureZone, Hospital, LatLon, RouteResult, RoutingBackendType
from backend.routing.eta_model import ResidualETAModel


def _haversine_km(a: LatLon, b: LatLon) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp = math.radians(b.lat - a.lat)
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def _polyline_km(coords: list[list[float]]) -> float:
    total = 0.0
    for i in range(len(coords) - 1):
        p1 = LatLon(lat=coords[i][1], lon=coords[i][0])
        p2 = LatLon(lat=coords[i + 1][1], lon=coords[i + 1][0])
        total += _haversine_km(p1, p2)
    return total


class HybridRouter:
    """
    Hybrid Router implementing Section 12 fallback chain:
      1. Local OSRM (OSRM_URL) if reachable
      2. Public OSRM (if ALLOW_PUBLIC_OSRM=1)
      3. Estimated Mumbai arterial geometry + Shapely flood-closure avoidance + ResidualETAModel
    Zero system-clock calls; uses clock.now() exclusively.
    """

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        osrm_url: str | None = None,
        allow_public_osrm: bool | None = None,
    ) -> None:
        self.config = config or {}
        self.traffic_profile: dict[str, Any] = self.config.get("traffic_profile") or {}
        self.eta_model = ResidualETAModel(self.traffic_profile)
        self.osrm_url = osrm_url if osrm_url is not None else os.environ.get("OSRM_URL", "")
        if allow_public_osrm is not None:
            self.allow_public_osrm = allow_public_osrm
        else:
            self.allow_public_osrm = os.environ.get("ALLOW_PUBLIC_OSRM", "0") == "1"
        self._osrm_local_ok: bool | None = None
        self._poly_cache: dict[tuple[str, int], tuple[Polygon, tuple[float, float, float, float]]] = {}
        self._tt_cache: dict[tuple[Any, ...], float] = {}

    def _get_poly(self, cz: ClosureZone) -> tuple[Polygon, tuple[float, float, float, float]]:
        key = (cz.id, len(cz.polygon))
        cached = self._poly_cache.get(key)
        if cached is None:
            poly = Polygon(cz.polygon)
            cached = (poly, poly.bounds)
            self._poly_cache[key] = cached
        return cached

    def _try_osrm(
        self,
        origin: LatLon,
        destination: LatLon,
        waypoint: LatLon | None = None,
    ) -> tuple[float, float, list[list[float]], RoutingBackendType] | None:
        endpoints: list[tuple[str, RoutingBackendType]] = []
        if self.osrm_url and self._osrm_local_ok is not False:
            endpoints.append((self.osrm_url.rstrip("/"), "osrm"))
        if self.allow_public_osrm:
            endpoints.append(("https://router.project-osrm.org", "osrm_public"))

        if not endpoints:
            return None

        if waypoint is not None:
            coords_str = f"{origin.lon},{origin.lat};{waypoint.lon},{waypoint.lat};{destination.lon},{destination.lat}"
        else:
            coords_str = f"{origin.lon},{origin.lat};{destination.lon},{destination.lat}"

        for base_url, backend_name in endpoints:
            try:
                url = f"{base_url}/route/v1/driving/{coords_str}?overview=full&geometries=geojson"
                with httpx.Client(timeout=1.5) as client:
                    resp = client.get(url)
                    if resp.status_code == 200:
                        data = resp.json()
                        routes = data.get("routes") or []
                        if routes:
                            r0 = routes[0]
                            dur_min = max(1.0, float(r0["duration"]) / 60.0)
                            dist_km = float(r0["distance"]) / 1000.0
                            geom = r0.get("geometry", {}).get("coordinates") or [
                                [origin.lon, origin.lat],
                                [destination.lon, destination.lat],
                            ]
                            if backend_name == "osrm":
                                self._osrm_local_ok = True
                            return dur_min, dist_km, geom, backend_name
            except Exception:
                if backend_name == "osrm":
                    self._osrm_local_ok = False
                continue
        return None

    def _corridor_multiplier(self, origin: LatLon, destination: LatLon, monsoon: bool) -> float:
        mid_lon = (origin.lon + destination.lon) / 2.0
        mid_lat = (origin.lat + destination.lat) / 2.0
        corr_mult = 1.0
        for corr in self.traffic_profile.get("corridors", []):
            bbox = corr.get("bbox")
            if bbox and len(bbox) == 4:
                if bbox[0] <= mid_lon <= bbox[2] and bbox[1] <= mid_lat <= bbox[3]:
                    corr_mult = max(corr_mult, float(corr.get("peak_multiplier", 1.0)))
                    if monsoon:
                        m_mult = float(corr.get("monsoon_multiplier", 1.15))
                        p_mult = max(1.0, float(corr.get("peak_multiplier", 1.0)))
                        corr_mult *= m_mult / p_mult
        return corr_mult

    def _detour_around_polygon(
        self,
        origin: LatLon,
        destination: LatLon,
        poly: Polygon,
    ) -> list[list[float]] | None:
        minx, miny, maxx, maxy = poly.bounds
        pad = 0.004  # ~440m margin around flood box
        candidates = [
            [[origin.lon, origin.lat], [minx - pad, maxy + pad], [destination.lon, destination.lat]],
            [[origin.lon, origin.lat], [maxx + pad, miny - pad], [destination.lon, destination.lat]],
            [[origin.lon, origin.lat], [minx - pad, miny - pad], [destination.lon, destination.lat]],
            [[origin.lon, origin.lat], [maxx + pad, maxy + pad], [destination.lon, destination.lat]],
        ]
        best_geom: list[list[float]] | None = None
        best_km = float("inf")
        for geom in candidates:
            ls = LineString(geom)
            if not ls.intersects(poly):
                km = _polyline_km(geom)
                if km < best_km:
                    best_km = km
                    best_geom = geom
        return best_geom

    def _route_core(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> tuple[float, float, float, list[list[float]], list[str], bool, RoutingBackendType]:
        now = clock.now()
        active_closures: list[tuple[ClosureZone, Polygon, tuple[float, float, float, float]]] = []
        for cz in closures:
            if cz.active_from is not None and now < cz.active_from:
                continue
            if cz.active_until is not None and now > cz.active_until:
                continue
            if len(cz.polygon) >= 3:
                poly, bounds = self._get_poly(cz)
                active_closures.append((cz, poly, bounds))

        osrm_hit = self._try_osrm(origin, destination)
        base_speed = float(self.traffic_profile.get("base_free_flow_speed_kmh", 36.0))
        if osrm_hit is not None:
            base_min, dist_km, geometry, backend_used = osrm_hit
        else:
            backend_used = "estimated"
            straight_km = _haversine_km(origin, destination)
            dist_km = straight_km * 1.28
            base_min = max(1.5, (dist_km / base_speed) * 60.0)
            geometry = [[origin.lon, origin.lat], [destination.lon, destination.lat]]

        warnings: list[str] = []
        crosses_closure = False
        extra_closure_min = 0.0

        if active_closures:
            lons = [pt[0] for pt in geometry]
            lats = [pt[1] for pt in geometry]
            g_minx, g_maxx = min(lons), max(lons)
            g_miny, g_maxy = min(lats), max(lats)
            route_line: LineString | None = None

            for cz, poly, (minx, miny, maxx, maxy) in active_closures:
                if g_maxx < minx or g_minx > maxx or g_maxy < miny or g_miny > maxy:
                    continue
                if route_line is None:
                    route_line = LineString(geometry)
                if route_line.intersects(poly):
                    if cz.level == "closed":
                        detour_geom = self._detour_around_polygon(origin, destination, poly)
                        if detour_geom is not None:
                            detour_line = LineString(detour_geom)
                            hits_other = any(
                                detour_line.intersects(op)
                                for oz, op, _ in active_closures
                                if oz.id != cz.id and oz.level == "closed"
                            )
                            if not hits_other:
                                if backend_used != "estimated":
                                    wp = LatLon(lat=detour_geom[1][1], lon=detour_geom[1][0])
                                    osrm_detour = self._try_osrm(origin, destination, waypoint=wp)
                                    if osrm_detour is not None:
                                        base_min, dist_km, geometry, backend_used = osrm_detour
                                        route_line = LineString(geometry)
                                        extra_closure_min += 1.5
                                        continue
                                geometry = detour_geom
                                route_line = detour_line
                                d_lons = [pt[0] for pt in geometry]
                                d_lats = [pt[1] for pt in geometry]
                                g_minx, g_maxx = min(d_lons), max(d_lons)
                                g_miny, g_maxy = min(d_lats), max(d_lats)
                                detour_km = _polyline_km(geometry) * 1.28
                                dist_km = max(dist_km * 1.15, detour_km)
                                base_min = max(base_min * 1.15, (dist_km / base_speed) * 60.0)
                                extra_closure_min += 2.0
                                continue
                        crosses_closure = True
                        extra_closure_min += 14.0
                        warnings.append(f"Route crosses active flood-risk zone: {cz.name or cz.id}")
                    else:
                        crosses_closure = True
                        extra_closure_min += 4.0
                        warnings.append(f"Route crosses flood-risk zone: {cz.name or cz.id}")

        corr_mult = self._corridor_multiplier(origin, destination, monsoon)
        eta_p50, eta_p90 = self.eta_model.predict(base_min, now, monsoon=monsoon, corr_mult=corr_mult)
        eta_p50 = round(eta_p50 + extra_closure_min, 2)
        eta_p90 = round(eta_p90 + extra_closure_min * 1.25, 2)
        return eta_p50, eta_p90, dist_km, geometry, warnings, crosses_closure, backend_used

    def route(
        self,
        origin: LatLon,
        destination: LatLon,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> RouteResult:
        eta_p50, eta_p90, dist_km, geometry, warnings, crosses_closure, backend_used = self._route_core(
            origin, destination, closures, clock, monsoon=monsoon
        )
        return RouteResult(
            eta_p50_min=eta_p50,
            eta_p90_min=eta_p90,
            distance_km=round(dist_km, 3),
            geometry=geometry,
            warnings=warnings,
            crosses_closure=crosses_closure,
            backend=backend_used,
            traffic_model_version=self.eta_model.version,
            assumptions_hash=str(self.config.get("assumptions_hash", "")),
        )

    def travel_time_between(
        self,
        h1: Hospital,
        h2: Hospital,
        closures: list[ClosureZone],
        clock: Clock,
        monsoon: bool = False,
    ) -> float:
        now = clock.now()
        c_sig = tuple(
            (c.id, c.level)
            for c in closures
            if (c.active_from is None or now >= c.active_from)
            and (c.active_until is None or now <= c.active_until)
        )
        key = (h1.id, h2.id, now.hour, now.minute, now.weekday() >= 5, monsoon, c_sig)
        cached = self._tt_cache.get(key)
        if cached is not None:
            return cached
        eta_p50, *_ = self._route_core(
            LatLon(lat=h1.lat, lon=h1.lon),
            LatLon(lat=h2.lat, lon=h2.lon),
            closures,
            clock,
            monsoon=monsoon,
        )
        self._tt_cache[key] = eta_p50
        return eta_p50
