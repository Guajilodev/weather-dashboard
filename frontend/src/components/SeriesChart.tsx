import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button, Card, Empty, Segmented, Skeleton, Space, Typography } from "antd";
import { MessageOutlined } from "@ant-design/icons";

import {
  barTooltipLines,
  buildBars,
  buildEvolution,
  buildForecast,
  chartSubtitle,
  CHART_VIEWS,
  contiguousRows,
  dotsVisible,
  estimatedEvolutionRows,
  estimatedKey,
  evolutionMaxGapMs,
  evolutionTooltipLines,
  forecastTooltipLines,
  hasEstimatedPoints,
  storedEvolutionRows,
  type BarRow,
  type ChartSeries,
  type ChartView,
  type TimeRow,
  type TooltipLine,
} from "../lib/chart";
import { formatDateTime, METRIC_LABELS, METRIC_UNITS } from "../lib/format";
import { CITY_PALETTE } from "../lib/geo";
import type { DashboardData, Metric, SeriesPoint } from "../lib/types";

const { Text } = Typography;

interface Props {
  cities: string[];
  data: DashboardData | undefined;
  loading: boolean;
  onAskChart?: (metricLabel: string) => void;
}

const METRICS: Metric[] = ["temperature", "humidity", "wind_speed"];
const CHART_HEIGHT = 280;

function colorFor(index: number): string {
  return CITY_PALETTE[index % CITY_PALETTE.length];
}

function asBarRow(row: unknown): BarRow | undefined {
  if (row && typeof row === "object") {
    const city = (row as { city?: unknown }).city;
    const value = (row as { value?: unknown }).value;
    if (typeof city === "string") {
      return { city, value: typeof value === "number" ? value : null };
    }
  }
  return undefined;
}

function asTimeRow(row: unknown): TimeRow | undefined {
  if (row && typeof row === "object" && typeof (row as { timestamp?: unknown }).timestamp === "number") {
    return row as TimeRow;
  }
  return undefined;
}

interface TooltipState {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: unknown }>;
}

interface ChartTooltipProps extends TooltipState {
  view: ChartView;
  series: readonly ChartSeries[];
  metric: Metric;
}

function ChartTooltip({ active, payload, view, series, metric }: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) {
    return null;
  }
  const row = payload[0]?.payload;
  const lines: TooltipLine[] =
    view === "bars"
      ? barTooltipLines(asBarRow(row), metric)
      : view === "forecast"
        ? forecastTooltipLines(asTimeRow(row), series, metric)
        : evolutionTooltipLines(asTimeRow(row), series, metric);

  if (lines.length === 0) {
    return null;
  }

  return (
    <div
      style={{
        background: "var(--surface-elevated)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 10,
        padding: "8px 10px",
        color: "var(--text-primary)",
        fontSize: 12,
        minWidth: 150,
      }}
    >
      {view !== "bars" && (
        <div style={{ color: "var(--text-secondary)", marginBottom: 4 }}>
          {formatDateTime(asTimeRow(row)?.timestamp ?? "")}
        </div>
      )}
      {lines.map((line) => (
        <div key={line.city} style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
          <span>{line.city}</span>
          <span>
            <strong>{line.value}</strong>
            {line.note && (
              <span style={{ color: "var(--text-secondary)", marginInlineStart: 6 }}>{line.note}</span>
            )}
          </span>
        </div>
      ))}
    </div>
  );
}

const tooltipProps = (view: ChartView, series: readonly ChartSeries[], metric: Metric) => ({
  content: (props: TooltipState) => (
    <ChartTooltip {...props} view={view} series={series} metric={metric} />
  ),
});

const axisTick = { fontSize: 11, fill: "var(--text-secondary)" };

export default function SeriesChart({ cities, data, loading, onAskChart }: Props) {
  const [view, setView] = useState<ChartView>("bars");
  const [metric, setMetric] = useState<Metric>("temperature");

  const points = useMemo<SeriesPoint[]>(() => data?.series ?? [], [data?.series]);
  const bars = useMemo(() => buildBars(data?.cities ?? [], cities, metric), [data?.cities, cities, metric]);
  const evolution = useMemo(
    () => buildEvolution(points, cities, metric),
    [points, cities, metric],
  );
  const forecast = useMemo(
    () => buildForecast(data?.cities ?? [], cities, metric),
    [data?.cities, cities, metric],
  );

  const unit = METRIC_UNITS[metric];
  const time = view === "evolution" ? evolution : forecast;
  const maxGapMs = evolutionMaxGapMs(data?.bucket_seconds);
  const showEstimated = view === "evolution" && hasEstimatedPoints(evolution.series);
  const empty =
    !loading &&
    (view === "bars"
      ? bars.length === 0 || bars.every((bar) => bar.value === null)
      : time.rows.length === 0);

  const subtitle = chartSubtitle(
    view,
    { windowHours: data?.window_hours ?? null, bucketSeconds: data?.bucket_seconds ?? null },
    unit,
    time.rows,
  );

  const emptyCopy =
    view === "forecast"
      ? "El proveedor no devolvió pronósticos para las ciudades seleccionadas"
      : view === "bars"
        ? "Sin lecturas actuales para las ciudades seleccionadas"
        : "Sin datos en este período para las ciudades seleccionadas";

  return (
    <Card
      size="small"
      title={<Text strong>Comparación por ciudad</Text>}
      extra={
        <Space size={8} wrap>
          <Segmented<ChartView>
            size="small"
            options={CHART_VIEWS.map((option) => ({ label: option.label, value: option.value }))}
            value={view}
            onChange={(value) => setView(value)}
          />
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
        {subtitle}
      </Text>

      {loading && <Skeleton active paragraph={{ rows: 4 }} style={{ marginTop: 12 }} />}

      {!loading && empty && (
        <Empty
          style={{ marginTop: 16 }}
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={emptyCopy}
        />
      )}

      {!loading && !empty && (
        <>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={CHART_HEIGHT}>
              {view === "bars" ? (
                <BarChart data={bars} margin={{ top: 12, right: 16, bottom: 4, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                  <XAxis dataKey="city" tick={axisTick} stroke="var(--chart-axis)" />
                  <YAxis
                    tick={axisTick}
                    stroke="var(--chart-axis)"
                    width={56}
                    unit={unit}
                    domain={[0, "auto"]}
                  />
                  <Tooltip
                    cursor={{ fill: "var(--accent-soft)" }}
                    {...tooltipProps("bars", [], metric)}
                  />
                  <Bar
                    dataKey="value"
                    name={METRIC_LABELS[metric]}
                    radius={[6, 6, 0, 0]}
                    isAnimationActive={false}
                  >
                    {bars.map((bar, index) => (
                      <Cell key={bar.city} fill={colorFor(index)} />
                    ))}
                  </Bar>
                </BarChart>
              ) : (
                <LineChart data={time.rows} margin={{ top: 12, right: 16, bottom: 4, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                  <XAxis
                    dataKey="timestamp"
                    type="number"
                    domain={["dataMin", "dataMax"]}
                    tickFormatter={(value: number) => new Date(value).toLocaleString("es-ES", {
                      day: "2-digit",
                      month: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                    tick={axisTick}
                    stroke="var(--chart-axis)"
                    minTickGap={64}
                  />
                  <YAxis
                    tick={axisTick}
                    stroke="var(--chart-axis)"
                    width={56}
                    unit={unit}
                    domain={["auto", "auto"]}
                  />
                  <Tooltip {...tooltipProps(view, time.series, metric)} />
                  <Legend />
                  {time.series.map((item, index) => (
                    <Line
                      key={item.city}
                      type="monotone"
                      dataKey={item.city}
                      data={
                        view === "forecast"
                          ? contiguousRows(time.rows, item.city)
                          : storedEvolutionRows(time.rows, item.city, maxGapMs)
                      }
                      name={item.city}
                      stroke={colorFor(index)}
                      strokeWidth={2.2}
                      dot={dotsVisible(item)}
                      activeDot={{ r: 4 }}
                      connectNulls={false}
                      isAnimationActive={false}
                    />
                  ))}
                  {showEstimated &&
                    time.series.map((item, index) =>
                      item.estimatedPoints > 0 ? (
                        <Line
                          key={estimatedKey(item.city)}
                          type="monotone"
                          dataKey={estimatedKey(item.city)}
                          data={estimatedEvolutionRows(time.rows, item.city, maxGapMs)}
                          stroke={colorFor(index)}
                          strokeWidth={2.2}
                          strokeDasharray="5 4"
                          strokeOpacity={0.75}
                          dot={dotsVisible(item)}
                          legendType="none"
                          connectNulls={false}
                          isAnimationActive={false}
                        />
                      ) : null,
                    )}
                </LineChart>
              )}
            </ResponsiveContainer>
          </div>

          {view === "evolution" && showEstimated && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              El trazo discontinuo marca las últimas horas estimadas por Open-Meteo, sin registro
              guardado.
            </Text>
          )}

          {view === "forecast" && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              La probabilidad de lluvia aparece en el detalle de cada punto.
            </Text>
          )}
        </>
      )}
    </Card>
  );
}
