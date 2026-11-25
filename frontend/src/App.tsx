import { Alert, Button, Card, Col, Layout, Row, Space, Typography } from "antd";
import { useMemo } from "react";

import ChatPanel from "./components/ChatPanel";
import CityCards from "./components/CityCards";
import CitySelectors from "./components/CitySelectors";
import ConnectionBadge from "./components/ConnectionBadge";
import HealthStrip from "./components/HealthStrip";
import SeriesChart from "./components/SeriesChart";
import WeatherTable from "./components/WeatherTable";
import { useCities } from "./hooks/useCities";
import { useCitySelection } from "./hooks/useCitySelection";
import { useDashboardData } from "./hooks/useDashboardData";
import { useHealthDeps } from "./hooks/useHealthDeps";
import { useWeatherSocket } from "./hooks/useWeatherSocket";
import { errorMessage } from "./lib/errors";
import { formatDateTime } from "./lib/format";

const { Content, Footer, Header } = Layout;
const { Text, Title } = Typography;

const EMPTY_CITIES: string[] = [];
/** Only used before /api/cities/ answers; the response is what actually caps it. */
const FALLBACK_MAX_CITIES = 2;

/**
 * Composition root (S1/S7): pick two cities, compare them in cards and charts,
 * page through the stored history, export it, and let the socket keep it all
 * fresh. Part B adds the agent chat below the history table (S13). Every piece lives
 * in components/ and hooks/; this file only wires them.
 */
export default function App() {
  const citiesQuery = useCities();
  const knownCities = useMemo(
    () => citiesQuery.data?.cities ?? EMPTY_CITIES,
    [citiesQuery.data?.cities],
  );
  const maxPerRequest = citiesQuery.data?.max_per_request ?? FALLBACK_MAX_CITIES;

  const { selected, slots, setSlot } = useCitySelection(knownCities, maxPerRequest);
  const dashboard = useDashboardData(selected);
  const health = useHealthDeps();
  const socketStatus = useWeatherSocket();

  const data = dashboard.data;
  const providerConfigured = data?.provider_configured ?? true;
  const dashboardLoading = dashboard.isPending && !dashboard.data;

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Header className="app-header">
        <div>
          <Title level={4} className="app-title">
            Weather Dashboard
          </Title>
          <Text className="app-subtitle">
            Comparación de dos ciudades · PostgreSQL + Redis + WebSocket
          </Text>
        </div>
        <Space size={12} align="center">
          <ConnectionBadge status={socketStatus} />
        </Space>
      </Header>

      <Content className="app-content">
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          {citiesQuery.isError && (
            <Alert
              type="error"
              showIcon
              message="No se pudo obtener la lista de ciudades"
              description={errorMessage(citiesQuery.error)}
              action={
                <Button size="small" onClick={() => void citiesQuery.refetch()}>
                  Reintentar
                </Button>
              }
            />
          )}

          <Row gutter={[16, 16]}>
            <Col xs={24} lg={14}>
              <Card size="small" title="Comparar ciudades">
                <CitySelectors
                  cities={knownCities}
                  selected={selected}
                  slots={slots}
                  maxPerRequest={maxPerRequest}
                  loading={citiesQuery.isPending}
                  onChange={setSlot}
                />
              </Card>
            </Col>
            <Col xs={24} lg={10}>
              <Card size="small" title="Estado del sistema">
                <HealthStrip
                  health={health.data}
                  loading={health.isPending}
                  failed={health.isError}
                />
              </Card>
            </Col>
          </Row>

          {dashboard.isError && (
            <Alert
              type="error"
              showIcon
              message="No se pudieron cargar los datos del dashboard"
              description={errorMessage(dashboard.error)}
              action={
                <Button size="small" onClick={() => void dashboard.refetch()}>
                  Reintentar
                </Button>
              }
            />
          )}

          {data?.degraded && (
            <Alert
              type="warning"
              showIcon
              message="Modo degradado: se sirve el histórico de la base"
              description={
                providerConfigured
                  ? "Al menos una ciudad respondió desde PostgreSQL porque el proveedor no devolvió datos en el último intento."
                  : "No hay OPENWEATHER_API_KEY configurada, así que el sistema nunca consulta al proveedor y sirve el histórico de PostgreSQL. No es una caída: es la configuración actual."
              }
            />
          )}

          <CityCards
            cities={selected}
            slots={slots}
            data={data}
            loading={dashboardLoading}
            onRetry={() => void dashboard.refetch()}
          />

          <SeriesChart cities={selected} data={data} loading={dashboardLoading} />

          <Card
            size="small"
            title="Histórico (WeatherData)"
            extra={
              <Text type="secondary" style={{ fontSize: 12 }}>
                Paginación del backend
              </Text>
            }
          >
            <WeatherTable cities={knownCities} />
          </Card>

          {/* Part B: the agent, in its own section so the dashboard stays the default view. */}
          <ChatPanel />
        </Space>
      </Content>

      <Footer className="app-footer">
        <Text type="secondary" style={{ fontSize: 12 }}>
          {data
            ? `Datos de ${selected.join(" y ") || "—"} · ventana ${data.window_hours} h · última carga ${formatDateTime(data.generated_at)} · refresco cada ${data.refresh_interval_seconds}s`
            : "Cargando datos del dashboard…"}
        </Text>
      </Footer>
    </Layout>
  );
}
