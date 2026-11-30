import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button, Card, Empty, Segmented, Skeleton, Space, Tooltip as AntTooltip, Typography } from "antd";
import { InfoCircleOutlined, MessageOutlined } from "@ant-design/icons";

import { formatClock, formatDateTime, formatMetric, METRIC_LABELS, METRIC_UNITS } from "../lib/format";
import { CITY_PALETTE } from "../lib/geo";
import type { DashboardData, Metric, SeriesPoint } from "../lib/types";

const { Text } = Typography;

interface Props {
  cities: string[];
  data: DashboardData | undefined;
  loading: boolean;
  onAskChart?: (metricLabel: string) => void;
}

interface ChartRow {
  timestamp: number;
  [city: string]: number | null | undefined;
}

const METRICS: Metric[] = ["temperature", "humidity", "wind_speed"];

function toNumber(value: unknown): number | null {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function pivot(points: readonly SeriesPoint[], metric: Metric): ChartRow[] {
  const byTimestamp = new Map<number, ChartRow>();
  for (const point of points) {
    const timestamp = new Date(point.timestamp).getTime();
    if (!Number.isFinite(timestamp)) {
      continue;
    }
    let row = byTimestamp.get(timestamp);
    if (!row) {
      row = { timestamp };
      byTimestamp.set(timestamp, row);
    }
    row[point.city] = point[metric];
  }
  return [...byTimestamp.values()].sort((left, right) => left.timestamp - right.timestamp);
}

export default function SeriesChart({ cities, data, loading, onAskChart }: Props) {
  const [metric, setMetric] = useState<Metric>("temperature");
  const rows = useMemo(() => pivot(data?.series ?? [], metric), [data?.series, metric]);

  const unit = METRIC_UNITS[metric];
  const subtitle = data
    ? `${data.window_hours} h · buckets de ${data.bucket_seconds} s`
    : "Ventana de series del backend";

  return (
    <Card
      size="small"
      title={
        <Space size={6}>
          <Text strong>Comparación en el tiempo</Text>
          <AntTooltip title={`Valores promedio por bucket. La fuente es /api/dashboard-data/, que ya baja la serie muestreada.${data?.generated_at ? ` Última carga: ${formatDateTime(data.generated_at)}.` : ""}`}>
            <Text type="secondary">
              <InfoCircleOutlined />
            </Text>
          </AntTooltip>
        </Space>
      }
      extra={
        <Space size={8} wrap>
          <Segmented<Metric>
            size="small"
            options={METRICS.map((option) => ({ label: METRIC_LABELS[option], value: option }))}
            value={metric}
            onChange={(value) => setMetric(value)}
          />
          {onAskChart && cities.length > 0 && (
            <Button
              size="small"
              icon={<MessageOutlined />}
              onClick={() => onAskChart(METRIC_LABELS[metric].toLowerCase())}
            >
              Analizar con IA
            </Button>
          )}
        </Space>
      }
    >
      <Text type="secondary" style={{ fontSize: 12 }}>
        {subtitle} · unidad: {unit}
      </Text>

      {loading && <Skeleton active paragraph={{ rows: 5 }} style={{ marginTop: 12 }} />}

      {!loading && rows.length === 0 && (
        <Empty
          style={{ marginTop: 24 }}
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="Sin puntos en la ventana para estas ciudades"
        />
      )}

      {!loading && rows.length > 0 && (
        <div className="chart-box">
          <ResponsiveContainer width="100%" height={320}>
            <LineChart data={rows} margin={{ top: 12, right: 16, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
              <XAxis
                dataKey="timestamp"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(value: number) => formatClock(value)}
                tick={{ fontSize: 11, fill: "var(--text-secondary)" }}
                stroke="var(--chart-axis)"
                minTickGap={56}
              />
              <YAxis
                tick={{ fontSize: 11, fill: "var(--text-secondary)" }}
                stroke="var(--chart-axis)"
                width={52}
                domain={["auto", "auto"]}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "var(--surface-elevated)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 10,
                  color: "var(--text-primary)",
                }}
                labelStyle={{ color: "var(--text-secondary)" }}
                labelFormatter={(label) => formatDateTime(Number(label))}
                formatter={(value, name) => [formatMetric(toNumber(value), metric), String(name)]}
              />
              <Legend />
              {cities.map((city, index) => (
                <Line
                  key={city}
                  type="monotone"
                  dataKey={city}
                  name={city}
                  stroke={CITY_PALETTE[index % CITY_PALETTE.length]}
                  strokeWidth={2.2}
                  dot={false}
                  activeDot={{ r: 4 }}
                  connectNulls={false}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      {!loading && rows.length > 0 && (
        <Text type="secondary" style={{ fontSize: 12 }}>
          Cada línea es una ciudad; los huecos son buckets sin observaciones, no
          lecturas en cero.
        </Text>
      )}
    </Card>
  );
}
