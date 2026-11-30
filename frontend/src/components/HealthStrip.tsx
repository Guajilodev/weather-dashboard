import { ApiOutlined, DatabaseOutlined, FieldTimeOutlined } from "@ant-design/icons";
import { Skeleton, Space, Tag, Tooltip, Typography } from "antd";

import { formatAge } from "../lib/format";
import type { HealthDeps } from "../lib/types";

const { Text } = Typography;

interface Props {
  health: HealthDeps | undefined;
  loading: boolean;
  failed: boolean;
}

function providerName(health: HealthDeps): string {
  return health.provider?.name?.trim() || "Proveedor";
}

function dependencyTag(label: string, report: HealthDeps["postgres"] | undefined) {
  const up = report?.status === "up";
  return (
    <Tooltip title={report?.detail || (up ? "Operativo" : "No responde")}>
      <Tag color={up ? "green" : "red"} icon={<DatabaseOutlined />} style={{ marginInlineEnd: 0 }}>
        {label} {up ? `· ${report?.latency_ms ?? 0} ms` : "· caído"}
      </Tag>
    </Tooltip>
  );
}

export default function HealthStrip({ health, loading, failed }: Props) {
  if (!health) {
    if (loading || !failed) {
      return <Skeleton active paragraph={{ rows: 1 }} title={false} />;
    }
    return (
      <Tag color="red" style={{ marginInlineEnd: 0 }}>
        Estado no disponible
      </Tag>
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
      {dependencyTag("Postgres", health.postgres)}
      {dependencyTag("Redis", health.redis)}
      <Tooltip title={health.provider.detail || `Proveedor de datos: ${providerName(health)}`}>
        <Tag color="blue" icon={<ApiOutlined />} style={{ marginInlineEnd: 0 }}>
          {providerName(health)}
        </Tag>
      </Tooltip>
      <Tooltip title={`Actualización automática cada ${health.pipeline.refresh_interval_seconds} s.`}>
        <Tag icon={<FieldTimeOutlined />} style={{ marginInlineEnd: 0 }}>
          Refresco {health.pipeline.refresh_interval_seconds}s
        </Tag>
      </Tooltip>
      <Tooltip
        title={
          tracked.length > 0
            ? `En seguimiento automático (${health.pipeline.tracked_city_window_minutes} min): ${tracked.join(", ")}`
            : "Sin ciudades en seguimiento"
        }
      >
        <Tag style={{ marginInlineEnd: 0 }}>
          Monitoreadas {tracked.length}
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
