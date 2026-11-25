import { CloudServerOutlined, DatabaseOutlined, FieldTimeOutlined, ApiOutlined } from "@ant-design/icons";
import { Skeleton, Space, Tag, Tooltip, Typography } from "antd";

import { formatAge } from "../lib/format";
import type { HealthDeps } from "../lib/types";

const { Text } = Typography;

interface Props {
  health: HealthDeps | undefined;
  loading: boolean;
  /** The health probe itself failed: say so, do not show a permanent skeleton. */
  failed: boolean;
}

function dependencyTag(label: string, report: HealthDeps["postgres"] | undefined) {
  const up = report?.status === "up";
  return (
    <Tooltip
      title={
        report?.detail
          ? `${report.detail}`
          : up
            ? "Respondiendo al chequeo de dependencias."
            : "El chequeo de dependencias falló."
      }
    >
      <Tag color={up ? "green" : "red"} icon={<DatabaseOutlined />} style={{ marginInlineEnd: 0 }}>
        {label} {up ? `· ${report?.latency_ms ?? 0} ms` : "· caído"}
      </Tag>
    </Tooltip>
  );
}

/**
 * Compact dependency strip (S4/S7: "loading states, manejo de errores").
 *
 * It exists so a person looking at the dashboard can tell an application problem
 * from an infrastructure problem without opening the terminal. The provider entry
 * is the same distinction as the amber badge: configured or not, never a fake
 * outage.
 */
export default function HealthStrip({ health, loading, failed }: Props) {
  if (!health) {
    if (loading || !failed) {
      return <Skeleton active paragraph={{ rows: 1 }} title={false} />;
    }
    return (
      <Space size={8}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          <CloudServerOutlined /> Dependencias
        </Text>
        <Tag color="red" style={{ marginInlineEnd: 0 }}>
          Estado de dependencias no disponible
        </Tag>
      </Space>
    );
  }

  const tracked = health.pipeline.tracked_cities;
  const newest = health.latest_observations.reduce<number | null>((best, item) => {
    if (best === null || item.age_seconds < best) {
      return item.age_seconds;
    }
    return best;
  }, null);

  return (
    <Space size={8} wrap className="dep-strip">
      <Text type="secondary" style={{ fontSize: 12 }}>
        <CloudServerOutlined /> Dependencias
      </Text>
      {dependencyTag("Postgres", health.postgres)}
      {dependencyTag("Redis", health.redis)}
      <Tooltip title={health.openweather.detail}>
        <Tag
          color={health.openweather.configured ? "blue" : "orange"}
          icon={<ApiOutlined />}
          style={{ marginInlineEnd: 0 }}
        >
          OpenWeather {health.openweather.configured ? "· con API key" : "· sin API key"}
        </Tag>
      </Tooltip>
      <Tooltip
        title={`Celery beat refresca las ciudades observadas cada ${health.pipeline.refresh_interval_seconds}s; una ciudad deja de observarse tras ${health.pipeline.tracked_city_window_minutes} min; los errores del proveedor se cachean ${health.pipeline.error_cache_ttl_seconds}s.`}
      >
        <Tag icon={<FieldTimeOutlined />} style={{ marginInlineEnd: 0 }}>
          Refresco {health.pipeline.refresh_interval_seconds}s
        </Tag>
      </Tooltip>
      <Tooltip title={tracked.length > 0 ? tracked.join(", ") : "Ninguna ciudad observada ahora"}>
        <Tag style={{ marginInlineEnd: 0 }}>
          Observadas {tracked.length}
          {tracked.length > 0 ? `: ${tracked.slice(0, 3).join(", ")}${tracked.length > 3 ? "…" : ""}` : ""}
        </Tag>
      </Tooltip>
      {newest !== null && (
        <Text type="secondary" style={{ fontSize: 12 }}>
          Última lectura {formatAge(newest)}
        </Text>
      )}
    </Space>
  );
}
