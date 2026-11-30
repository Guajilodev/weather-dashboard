import {
  CloudOutlined,
  DashboardOutlined,
  FireOutlined,
  InboxOutlined,
  MessageOutlined,
} from "@ant-design/icons";
import { Button, Card, Col, Divider, Empty, Row, Skeleton, Space, Statistic, Typography } from "antd";

import { formatAge, formatDateTime, formatMetric, formatNumber } from "../lib/format";
import { CITY_PALETTE } from "../lib/geo";
import type { DashboardCity, DashboardData } from "../lib/types";
import SourceBadge from "./SourceBadge";

const { Text } = Typography;

interface Props {
  cities: string[];
  /** How many cards the layout reserves, so loading is visible before the pickers fill in. */
  slots: number;
  data: DashboardData | undefined;
  loading: boolean;
  onRetry: () => void;
  onAskCity?: (city: string) => void;
  stacked?: boolean;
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
              El job de refresco ya la está observando; la primera lectura tarda
              unos segundos.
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

/**
 * One comparison card per city (S7: "cards con temperatura, humedad y viento").
 *
 * A missing snapshot renders an empty state, never zeros: 0 °C is a measurement,
 * "no data" is not, and the difference is exactly what S4's fallback story hinges
 * on.
 */
export default function CityCards({
  cities,
  slots,
  data,
  loading,
  onRetry,
  onAskCity,
  stacked = false,
}: Props) {
  // Nothing to compare: /api/cities/ came back empty, so a per-city card would be
  // invented content.
  if (!loading && cities.length === 0) {
    return (
      <Row gutter={[16, 16]}>
        <Col span={24}>
          <Card size="small">
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Space direction="vertical" size={2}>
                  <Text>El backend no reporta ciudades todavía</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Todavía no hay filas en WeatherData ni ciudades observadas.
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
  const span = stacked ? 24 : targets.length > 1 ? 12 : 24;
  const providerConfigured = data?.provider_configured ?? false;
  const windowHours = data?.window_hours;

  return (
    <Row gutter={[16, 16]}>
      {targets.map((city, index) => {
        const item: DashboardCity | undefined = data?.cities.find(
          (candidate) => candidate.city === city,
        );
        const accentColor = CITY_PALETTE[index % CITY_PALETTE.length];
        return (
          <Col xs={24} md={span} key={city}>
            {loading && (
              <Card title={city} size="small">
                <Skeleton active paragraph={{ rows: 3 }} />
              </Card>
            )}
            {!loading && (!item || item.status === "no_data" || !item.current) && (
              <EmptyCard city={city} onRetry={onRetry} />
            )}
            {!loading && item?.current && (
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
                extra={<SourceBadge source={item.current.source} providerConfigured={providerConfigured} />}
                size="small"
              >
                <Row gutter={[12, 12]}>
                  <Col xs={24} sm={8}>
                    <Statistic
                      title="Temperatura"
                      value={item.current.temperature}
                      formatter={(value) => formatNumber(Number(value), 1)}
                      suffix="°C"
                      prefix={<FireOutlined style={{ color: "#d46b08" }} />}
                    />
                  </Col>
                  <Col xs={12} sm={8}>
                    <Statistic
                      title="Humedad"
                      value={item.current.humidity}
                      formatter={(value) => formatNumber(Number(value), 0)}
                      suffix="%"
                      prefix={<CloudOutlined style={{ color: "#2f6fed" }} />}
                    />
                  </Col>
                  <Col xs={12} sm={8}>
                    <Statistic
                      title="Viento"
                      value={item.current.wind_speed}
                      formatter={(value) => formatNumber(Number(value), 1)}
                      suffix="m/s"
                      prefix={<DashboardOutlined style={{ color: "#13a8a8" }} />}
                    />
                  </Col>
                </Row>

                <div className="city-card-meta">
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {formatDateTime(item.current.timestamp)} · {formatAge(item.current.age_seconds)}
                  </Text>
                  {onAskCity && (
                    <Button
                      size="small"
                      type="link"
                      icon={<MessageOutlined />}
                      style={{ paddingInline: 4, height: "auto", fontSize: 12 }}
                      onClick={() => onAskCity(item.city)}
                    >
                      Preguntar al agente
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
            )}
          </Col>
        );
      })}
    </Row>
  );
}
