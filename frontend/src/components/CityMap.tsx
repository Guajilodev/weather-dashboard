import { EnvironmentOutlined } from "@ant-design/icons";
import { Card, Empty, Skeleton, Space, Tag, Typography } from "antd";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, useRef } from "react";

import { formatNumber } from "../lib/format";
import { CITY_PALETTE, formatDistanceKm, haversineKm, resolveMapCities } from "../lib/geo";
import type { CityCoordinates, DashboardData } from "../lib/types";

const { Text } = Typography;

interface Props {
  selected: string[];
  data: DashboardData | undefined;
  catalogCoordinates: Record<string, CityCoordinates> | undefined;
  loading: boolean;
  onToggleCity: (city: string) => void;
}

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = "&copy; OpenStreetMap contributors";

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function createPinIcon(city: string, temperature: number | null, color: string): L.DivIcon {
  const tempText = temperature !== null ? `${formatNumber(temperature, 1)}°` : "—";
  return L.divIcon({
    className: "weather-map-pin-wrapper",
    html: `<div class="weather-map-pin" style="--pin-color:${color}">
      <span class="weather-map-pin-dot"></span>
      <span class="weather-map-pin-city">${escapeHtml(city)}</span>
      <span class="weather-map-pin-temp">${tempText}</span>
    </div>`,
    iconSize: [0, 0],
    iconAnchor: [0, 0],
  });
}

export default function CityMap({
  selected,
  data,
  catalogCoordinates,
  loading,
  onToggleCity,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const lastFitSignatureRef = useRef<string>("");
  const toggleRef = useRef(onToggleCity);

  useEffect(() => {
    toggleRef.current = onToggleCity;
  });

  const { active, other } = useMemo(
    () => resolveMapCities(selected, data?.cities ?? [], catalogCoordinates),
    [selected, data?.cities, catalogCoordinates],
  );

  const distanceLabel = useMemo(() => {
    if (active.length !== 2) {
      return null;
    }
    return formatDistanceKm(haversineKm(active[0].coordinates, active[1].coordinates));
  }, [active]);

  const hasPins = active.length > 0 || other.length > 0;

  useEffect(() => {
    const container = containerRef.current;
    if (!hasPins || !container || mapRef.current) {
      return;
    }

    const map = L.map(container, {
      center: [12, -20],
      zoom: 2,
      minZoom: 2,
      maxZoom: 12,
      worldCopyJump: true,
      scrollWheelZoom: false,
    });

    L.tileLayer(TILE_URL, {
      maxZoom: 19,
      attribution: TILE_ATTRIBUTION,
    }).addTo(map);

    const group = L.layerGroup().addTo(map);
    mapRef.current = map;
    layerRef.current = group;
    lastFitSignatureRef.current = "";

    const observer =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => map.invalidateSize({ animate: false }))
        : null;
    observer?.observe(container);

    return () => {
      observer?.disconnect();
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
      lastFitSignatureRef.current = "";
    };
  }, [hasPins]);

  useEffect(() => {
    const map = mapRef.current;
    const group = layerRef.current;
    if (!map || !group) {
      return;
    }

    group.clearLayers();

    if (active.length >= 2) {
      L.polyline(
        active.map((item) => [item.coordinates.lat, item.coordinates.lon] as [number, number]),
        {
          color: CITY_PALETTE[0],
          weight: 2,
          opacity: 0.8,
          dashArray: "6 6",
        },
      ).addTo(group);
    }

    for (const item of other) {
      const marker = L.circleMarker([item.coordinates.lat, item.coordinates.lon], {
        radius: 6,
        color: "#94a3b8",
        weight: 2,
        fillColor: "#1e293b",
        fillOpacity: 0.9,
      });
      marker.bindTooltip(escapeHtml(item.city), { direction: "top", offset: [0, -6] });
      marker.on("click", () => toggleRef.current(item.city));
      marker.addTo(group);
    }

    for (const item of active) {
      const color = CITY_PALETTE[item.slotIndex % CITY_PALETTE.length];
      const marker = L.marker([item.coordinates.lat, item.coordinates.lon], {
        icon: createPinIcon(item.city, item.temperature, color),
        zIndexOffset: 500 + item.slotIndex,
        alt: item.city,
        title: item.city,
      });
      marker.on("click", () => toggleRef.current(item.city));
      marker.addTo(group);
    }

    const fitTargets = active.length > 0 ? active : other;
    const fitSignature = fitTargets
      .map((item) => `${item.city}:${item.coordinates.lat},${item.coordinates.lon}`)
      .join("|");

    if (fitSignature === lastFitSignatureRef.current) {
      return;
    }
    lastFitSignatureRef.current = fitSignature;

    if (fitTargets.length === 1) {
      map.setView([fitTargets[0].coordinates.lat, fitTargets[0].coordinates.lon], 5, {
        animate: false,
      });
    } else if (fitTargets.length >= 2) {
      const bounds = L.latLngBounds(
        fitTargets.map((item) => [item.coordinates.lat, item.coordinates.lon] as [number, number]),
      );
      map.fitBounds(bounds, { padding: [44, 44], maxZoom: 6, animate: false });
    }
  }, [active, other]);

  return (
    <Card
      size="small"
      className="city-map-card"
      data-testid="city-map"
      title={
        <Space size={8} wrap>
          <EnvironmentOutlined />
          <Text strong>Mapa</Text>
          {distanceLabel && <Tag color="blue">{distanceLabel}</Tag>}
        </Space>
      }
    >
      {loading && !hasPins && <Skeleton active paragraph={{ rows: 6 }} />}

      {!loading && !hasPins && (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="Todavía no hay coordenadas disponibles para las ciudades."
        />
      )}

      {hasPins && (
        <div
          ref={containerRef}
          className="city-map-canvas"
          role="region"
          aria-label="Mapa climático de ciudades"
        />
      )}
    </Card>
  );
}
