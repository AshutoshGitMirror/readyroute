import React, { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { ClosureZone, Hospital, ReadinessSnapshot } from "../types";

interface HospitalMapProps {
  hospitals: Hospital[];
  readiness: ReadinessSnapshot[];
  closures: ClosureZone[];
  selectedHospitalId?: string | null;
  routeGeometry?: number[][] | null;
  onSelectHospital?: (id: string) => void;
  onMapClickCoord?: (lat: number, lon: number) => void;
}

function getLatestByHospital(readiness: ReadinessSnapshot[]): Record<string, ReadinessSnapshot> {
  const map: Record<string, ReadinessSnapshot> = {};
  for (const snap of readiness) {
    const prev = map[snap.hospital_id];
    if (!prev || snap.observed_at >= prev.observed_at) {
      map[snap.hospital_id] = snap;
    }
  }
  return map;
}

export const HospitalMap: React.FC<HospitalMapProps> = ({
  hospitals,
  readiness,
  closures,
  selectedHospitalId,
  routeGeometry,
  onSelectHospital,
  onMapClickCoord,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [mapFailed, setMapFailed] = useState(false);

  const onSelectRef = useRef(onSelectHospital);
  onSelectRef.current = onSelectHospital;
  const onClickCoordRef = useRef(onMapClickCoord);
  onClickCoordRef.current = onMapClickCoord;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    try {
      const map = new maplibregl.Map({
        container: containerRef.current,
        style: {
          version: 8,
          sources: {
            osm: {
              type: "raster",
              tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
              tileSize: 256,
              attribution: "© OpenStreetMap contributors",
            },
          },
          layers: [
            {
              id: "osm-tiles",
              type: "raster",
              source: "osm",
              minzoom: 0,
              maxzoom: 19,
            },
          ],
        },
        center: [72.86, 19.07],
        zoom: 11,
      });

      map.on("error", () => {
        // Tile fetch may fail when offline; never crash UI
      });

      map.on("load", () => {
        map.addSource("closures-src", {
          type: "geojson",
          data: { type: "FeatureCollection", features: [] },
        });
        map.addLayer({
          id: "closures-fill",
          type: "fill",
          source: "closures-src",
          paint: {
            "fill-color": [
              "case",
              ["==", ["get", "active"], false],
              "#94a3b8",
              ["==", ["get", "level"], "closed"],
              "#dc2626",
              "#f59e0b",
            ],
            "fill-opacity": ["case", ["==", ["get", "active"], false], 0.12, 0.35],
          },
        });
        map.addLayer({
          id: "closures-outline",
          type: "line",
          source: "closures-src",
          paint: {
            "line-color": [
              "case",
              ["==", ["get", "active"], false],
              "#64748b",
              ["==", ["get", "level"], "closed"],
              "#991b1b",
              "#b45309",
            ],
            "line-width": 2,
          },
        });

        map.addSource("route-src", {
          type: "geojson",
          data: { type: "FeatureCollection", features: [] },
        });
        map.addLayer({
          id: "route-line",
          type: "line",
          source: "route-src",
          paint: {
            "line-color": "#0284c7",
            "line-width": 4,
          },
        });

        map.addSource("hospitals-src", {
          type: "geojson",
          data: { type: "FeatureCollection", features: [] },
        });
        map.addLayer({
          id: "hospitals-circle",
          type: "circle",
          source: "hospitals-src",
          paint: {
            "circle-radius": ["case", ["==", ["get", "selected"], true], 10, 7],
            "circle-color": ["get", "color"],
            "circle-stroke-width": 2,
            "circle-stroke-color": "#ffffff",
          },
        });

        map.on("click", "hospitals-circle", (ev) => {
          const feat = ev.features?.[0];
          const hid = feat?.properties?.id;
          if (typeof hid === "string" && onSelectRef.current) {
            onSelectRef.current(hid);
          }
        });

        map.on("click", (ev) => {
          if (onClickCoordRef.current) {
            onClickCoordRef.current(Number(ev.lngLat.lat.toFixed(5)), Number(ev.lngLat.lng.toFixed(5)));
          }
        });

        setMapReady(true);
      });

      mapRef.current = map;
      return () => {
        map.remove();
        mapRef.current = null;
      };
    } catch {
      setMapFailed(true);
    }
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const latestMap = getLatestByHospital(readiness);

    const hospFeatures = hospitals.map((h) => {
      const snap = latestMap[h.id];
      let color = "#64748b"; // Tier C / unobserved
      if (snap) {
        if (snap.crew_unavailable_report || snap.icu_beds_free === 0) {
          color = "#dc2626";
        } else if ((snap.icu_beds_free ?? 0) >= 1 || (snap.ed_beds_free ?? 0) >= 1) {
          color = "#16a34a";
        } else {
          color = "#f59e0b";
        }
      }
      return {
        type: "Feature" as const,
        geometry: {
          type: "Point" as const,
          coordinates: [h.lon, h.lat],
        },
        properties: {
          id: h.id,
          name: h.name,
          tier: h.tier,
          color,
          selected: h.id === selectedHospitalId,
        },
      };
    });

    const hSrc = map.getSource("hospitals-src") as maplibregl.GeoJSONSource | undefined;
    hSrc?.setData({ type: "FeatureCollection", features: hospFeatures });

    const closureFeatures = closures
      .filter((c) => c.polygon.length >= 3)
      .map((c) => {
        const ring = [...c.polygon];
        const first = ring[0];
        const last = ring[ring.length - 1];
        if (first[0] !== last[0] || first[1] !== last[1]) {
          ring.push(first);
        }
        return {
          type: "Feature" as const,
          geometry: {
            type: "Polygon" as const,
            coordinates: [ring],
          },
          properties: {
            id: c.id,
            name: c.name,
            level: c.level,
            active: c.active !== false,
          },
        };
      });

    const cSrc = map.getSource("closures-src") as maplibregl.GeoJSONSource | undefined;
    cSrc?.setData({ type: "FeatureCollection", features: closureFeatures });

    const rSrc = map.getSource("route-src") as maplibregl.GeoJSONSource | undefined;
    if (routeGeometry && routeGeometry.length >= 2) {
      rSrc?.setData({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            geometry: { type: "LineString", coordinates: routeGeometry },
            properties: {},
          },
        ],
      });
    } else {
      rSrc?.setData({ type: "FeatureCollection", features: [] });
    }
  }, [hospitals, readiness, closures, selectedHospitalId, routeGeometry, mapReady]);

  return (
    <div className="map-box" data-testid="dispatcher-map">
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
      {mapFailed && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            padding: 16,
            background: "#e2e8f0",
            color: "#0f172a",
            overflowY: "auto",
          }}
        >
          <strong>Map Fallback List (WebGL unavailable in headless container)</strong>
          <div className="muted">Hospitals: {hospitals.length} | Closures: {closures.length}</div>
        </div>
      )}
      <div
        style={{
          position: "absolute",
          bottom: 8,
          left: 8,
          background: "rgba(255,255,255,0.92)",
          padding: "4px 8px",
          borderRadius: 6,
          fontSize: 11,
          border: "1px solid #cbd5e1",
          pointerEvents: "none",
        }}
      >
        Green: Beds free | Red: Full/Divert | Grey: Unobserved | Polygons: Flood/Closure zones
      </div>
    </div>
  );
};
