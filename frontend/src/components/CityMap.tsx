import { EnvironmentOutlined } from "@ant-design/icons";
import { Card, Empty, Segmented, Skeleton, Space, Tag, Typography } from "antd";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, useRef, useState } from "react";

import { formatNumber } from "../lib/format";
import {
  CITY_PALETTE,
  formatDistanceKm,
  haversineKm,
  resolveMapCities,
} from "../lib/geo";
import type { CityCoordinates, DashboardData } from "../lib/types";

const { Text } = Typography;

type MapClickMode = "ask" | "slot0" | "slot1";

interface Props {
  selected: string[];
  data: DashboardData | undefined;
  catalogCoordinates: Record<string, CityCoordinates> | undefined;
  loading: boolean;
  onSelectSlot: (slotIndex: number, city: string) => void;
  onAskCity: (city: string) => void;
}

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = "&copy; OpenStreetMap contributors";

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function createPinIcon(city: string, temperature: number | null, color: string): L.DivIcon {
  const tempLabel = temperature === null ? "—" : `${formatNumber(temperature, 1)}°C`;
  return L.divIcon({
    className: "weather-map-pin-wrapper",
    html: `<div class="weather-map-pin" style="--pin-color:${color}">
      <span class="weather-map-pin-dot"></span>
      <span class="weather-map-pin-city">${escapeHtml(city)}</span>
      <span class="weather-map-pin-temp">${escapeHtml(tempLabel)}</span>
    </div>`,
    iconSize: [0, 0],
    iconAnchor: [0, 14],
  });
}

export default function CityMap({
  selected,
  data,
  catalogCoordinates,
  loading,
  onSelectSlot,
  onAskCity,
}: Props) {
  const [clickMode, setClickMode] = useState<MapClickMode>("ask");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);

  const callbacksRef = useRef({ onSelectSlot, onAskCity, clickMode });
  useEffect(() => {
    callbacksRef.current = { onSelectSlot, onAskCity, clickMode };
  });

  const { active, other } = useMemo(
    () => resolveMapCities(selected, data?.cities ?? [], catalogCoordinates),
    [selected, data?.cities, catalogCoordinates],
  );

  const distanceLabel = useMemo(() => {
    if (active.length < 2) {
      return null;
    }
    return formatDistanceKm(haversineKm(active[0].coordinates, active[1].coordinates));
  }, [active]);

  const hasPins = active.length > 0 || other.length > 0;

  useEffect(() => {
    if (!hasPins || !containerRef.current || mapRef.current) {
      return;
    }

    const map = L.map(containerRef.current, {
      center: [12, -20],
      zoom: 2,
      minZoom: 2,
      maxZoom: 12,
      worldCopyJump: true,
      scrollWheelZoom: false,
    });

    const tiles = L.tileLayer(TILE_URL, {
      maxZoom: 19,
      attribution: TILE_ATTRIBUTION,
    });
    tiles.on("tileerror", () => {
      // Keep console clean when offline or tile CDN is unreachable.
    });
    tiles.addTo(map);

    const group = L.layerGroup().addTo(map);
    mapRef.current = map;
    layerRef.current = group;

    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, [hasPins]);

  useEffect(() => {
    const map = mapRef.current;
    const group = layerRef.current;
    if (!map || !group) {
      return;
    }

    group.clearLayers();

    const handleCityClick = (city: string) => {
      const { clickMode: mode, onAskCity: ask, onSelectSlot: pick } = callbacksRef.current;
      if (mode === "slot0") {
        pick(0, city);
      } else if (mode === "slot1") {
        pick(1, city);
      } else {
        ask(city);
      }
    };

    if (active.length >= 2) {
      L.polyline(
        [
          [active[0].coordinates.lat, active[0].coordinates.lon],
          [active[1].coordinates.lat, active[1].coordinates.lon],
        ],
        {
          color: "#2f6fed",
          weight: 2,
          opacity: 0.75,
          dashArray: "6 6",
        },
      ).addTo(group);
    }

    for (const item of other) {
      const marker = L.circleMarker([item.coordinates.lat, item.coordinates.lon], {
        radius: 6,
        color: "#667085",
        weight: 2,
        fillColor: "#ffffff",
        fillOpacity: 0.95,
      });
      marker.bindTooltip(escapeHtml(item.city), { direction: "top", offset: [0, -6] });
      marker.on("click", () => handleCityClick(item.city));
      marker.addTo(group);
    }

    for (const item of active) {
      const color = CITY_PALETTE[item.slotIndex % CITY_PALETTE.length];
      const marker = L.marker([item.coordinates.lat, item.coordinates.lon], {
        icon: createPinIcon(item.city, item.temperature, color),
        zIndexOffset: 500 + item.slotIndex,
      });
      marker.on("click", () => handleCityClick(item.city));
      marker.addTo(group);
    }

    const fitTargets = active.length > 0 ? active : other;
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

  const hintText =
    clickMode === "ask"
      ? "Haz clic en una ciudad del mapa para consultar al asistente."
      : clickMode === "slot0"
        ? "Haz clic en una ciudad del mapa para asignarla a Ciudad 1."
        : "Haz clic en una ciudad del mapa para asignarla a Ciudad 2.";

  return (
    <Card
      size="small"
      className="city-map-card"
      title={
        <Space size={8} wrap>
          <EnvironmentOutlined style={{ color: "#2f6fed" }} />
          <Text strong>Mapa de ciudades</Text>
          {distanceLabel && <Tag color="blue">{distanceLabel}</Tag>}
        </Space>
      }
    >
      {loading && !hasPins && <Skeleton active paragraph={{ rows: 5 }} />}

      {!loading && !hasPins && (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="Sin coordenadas disponibles para las ciudades seleccionadas"
        />
      )}

      {hasPins && (
        <>
          <div className="city-map-toolbar">
            <Text type="secondary" style={{ fontSize: 12 }}>
              {hintText}
            </Text>
            <Segmented<MapClickMode>
              size="small"
              value={clickMode}
              onChange={(value) => setClickMode(value)}
              options={[
                { label: "Consultar IA", value: "ask" },
                { label: "Elegir 1", value: "slot0" },
                { label: "Elegir 2", value: "slot1" },
              ]}
            />
          </div>
          <div
            ref={containerRef}
            className="city-map-canvas"
            data-testid="city-map"
            aria-label="Mapa interactivo de ciudades seleccionadas"
          />
        </>
      )}
    </Card>
  );
}
