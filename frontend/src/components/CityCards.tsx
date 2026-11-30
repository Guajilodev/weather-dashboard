import {
  CloudOutlined,
  DashboardOutlined,
  FireOutlined,
  InboxOutlined,
  MessageOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Button, Card, Col, Divider, Empty, Row, Skeleton, Space, Statistic, Tag, Typography } from "antd";

import { formatAge, formatCondition, formatDateTime, formatMetric, formatNumber } from "../lib/format";
import { CITY_PALETTE } from "../lib/geo";
import type { DashboardCity, DashboardData, Observation } from "../lib/types";
import SourceBadge from "./SourceBadge";

const { Text } = Typography;

interface Props {
  cities: string[];
  slots: number;
  data: DashboardData | undefined;
  loading: boolean;
  onRetry: () => void;
  onAskCity?: (city: string) => void;
}

/** One row of cards: three columns with three cities, two with two, full width with one. */
export function cardSpans(count: number): { xs: number; sm: number; md: number } {
  if (count >= 3) {
    return { xs: 24, sm: 12, md: 8 };
  }
  if (count === 2) {
    return { xs: 24, sm: 24, md: 12 };
  }
  return { xs: 24, sm: 24, md: 24 };
}

function EmptyCard({ city, onRetry }: { city: string; onRetry: () => void }) {
  return (
    <Card title={city} size="small">
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={
          <Space direction="vertical" size={2}>
            <Text>Sin datos para {city}</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              Consultando datos; la primera lectura tardará unos segundos.
            </Text>
          </Space>
        }
      >
        <Button size="small" onClick={onRetry}>
          Volver a consultar
        </Button>
      </Empty>
    </Card>
  );
}

function CurrentCard({
  item,
  current,
  accentColor,
  windowHours,
  onAskCity,
}: {
  item: DashboardCity;
  current: Observation;
  accentColor: string;
  windowHours: number | null;
  onAskCity?: (city: string) => void;
}) {
  return (
    <Card
      className="city-kpi-card"
      style={{ borderTop: `3px solid ${accentColor}` }}
      title={
        <Space size={8}>
          <span
            className="city-color-dot"
            style={{ backgroundColor: accentColor }}
            aria-hidden="true"
          />
          <Text strong>{item.city}</Text>
        </Space>
      }
      extra={<SourceBadge source={current.source} />}
      size="small"
    >
      <div className="city-card-condition">
        <Tag color="blue" icon={<CloudOutlined />} style={{ marginInlineEnd: 0 }}>
          {formatCondition(current.condition)}
        </Tag>
        {item.forecast.length > 0 && (
          <Text type="secondary" style={{ fontSize: 12 }}>
            Pronóstico: {formatCondition(item.forecast[0].condition)}
          </Text>
        )}
      </div>

      <Row gutter={[12, 12]}>
        <Col xs={12} sm={12}>
          <Statistic
            title="Temperatura"
            value={current.temperature}
            formatter={(value) => formatNumber(Number(value), 1)}
            suffix="°C"
            prefix={<FireOutlined style={{ color: "#f59e0b" }} />}
          />
        </Col>
        <Col xs={12} sm={12}>
          <Statistic
            title="Sensación"
            value={current.feels_like ?? undefined}
            formatter={(value) => formatNumber(Number(value), 1)}
            suffix="°C"
            prefix={<ThunderboltOutlined style={{ color: "#fb923c" }} />}
          />
        </Col>
        <Col xs={12} sm={12}>
          <Statistic
            title="Humedad"
            value={current.humidity}
            formatter={(value) => formatNumber(Number(value), 0)}
            suffix="%"
            prefix={<CloudOutlined style={{ color: "#4c8dff" }} />}
          />
        </Col>
        <Col xs={12} sm={12}>
          <Statistic
            title="Viento"
            value={current.wind_speed}
            formatter={(value) => formatNumber(Number(value), 1)}
            suffix="m/s"
            prefix={<DashboardOutlined style={{ color: "#2dd4bf" }} />}
          />
        </Col>
      </Row>

      <div className="city-card-meta">
        <Text type="secondary" style={{ fontSize: 12 }}>
          Presión {formatMetric(current.pressure, "pressure")} ·{" "}
          {formatDateTime(current.timestamp)} · {formatAge(current.age_seconds)}
        </Text>
        {onAskCity && (
          <Button
            size="small"
            type="link"
            icon={<MessageOutlined />}
            style={{ paddingInline: 4, height: "auto", fontSize: 12 }}
            onClick={() => onAskCity(item.city)}
          >
            Preguntar al asistente
          </Button>
        )}
      </div>

      {item.stats && (
        <>
          <Divider style={{ margin: "12px 0" }} />
          <Space direction="vertical" size={0}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              <InboxOutlined /> {item.stats.samples} lecturas
              {windowHours ? ` en ${windowHours} h` : ""}
            </Text>
            <Text style={{ fontSize: 12 }}>
              Temp mín {formatMetric(item.stats.min_temperature, "temperature")} · prom{" "}
              {formatMetric(item.stats.avg_temperature, "temperature")} · máx{" "}
              {formatMetric(item.stats.max_temperature, "temperature")}
            </Text>
            <Text style={{ fontSize: 12 }}>
              Humedad prom {formatMetric(item.stats.avg_humidity, "humidity")} · Viento prom{" "}
              {formatMetric(item.stats.avg_wind_speed, "wind_speed")} · máx{" "}
              {formatMetric(item.stats.max_wind_speed, "wind_speed")}
            </Text>
          </Space>
        </>
      )}
    </Card>
  );
}

export default function CityCards({
  cities,
  slots,
  data,
  loading,
  onRetry,
  onAskCity,
}: Props) {
  if (!loading && cities.length === 0) {
    return (
      <Row gutter={[16, 16]}>
        <Col span={24}>
          <Card size="small">
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Space direction="vertical" size={2}>
                  <Text>No hay ciudades disponibles todavía</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Aún no hay mediciones registradas.
                  </Text>
                </Space>
              }
            >
              <Button size="small" onClick={onRetry}>
                Volver a consultar
              </Button>
            </Empty>
          </Card>
        </Col>
      </Row>
    );
  }

  const targets =
    cities.length > 0
      ? cities
      : Array.from({ length: Math.max(1, slots) }, (_, index) => `Ciudad ${index + 1}`);
  const span = cardSpans(targets.length);
  const windowHours = data?.window_hours ?? null;

  return (
    <Row gutter={[16, 16]}>
      {targets.map((city, index) => {
        const lower = city.toLowerCase();
        const item: DashboardCity | undefined = data?.cities.find(
          (candidate) => candidate.city.toLowerCase() === lower,
        );
        const accentColor = CITY_PALETTE[index % CITY_PALETTE.length];
        return (
          <Col xs={span.xs} sm={span.sm} md={span.md} key={city}>
            {loading && (
              <Card title={city} size="small">
                <Skeleton active paragraph={{ rows: 3 }} />
              </Card>
            )}
            {!loading && (!item || item.status === "no_data" || !item.current) && (
              <EmptyCard city={city} onRetry={onRetry} />
            )}
            {!loading && item?.current && (
              <CurrentCard
                item={item}
                current={item.current}
                accentColor={accentColor}
                windowHours={windowHours}
                onAskCity={onAskCity}
              />
            )}
          </Col>
        );
      })}
    </Row>
  );
}
