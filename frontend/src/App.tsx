import { CloudOutlined, MoonOutlined, SunOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Col, Layout, Row, Space, Tooltip, Typography } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { PendingChatPrompt } from "./components/ChatPanel";
import CityCards from "./components/CityCards";
import CityMap from "./components/CityMap";
import CitySelectors from "./components/CitySelectors";
import ConnectionBadge from "./components/ConnectionBadge";
import FloatingChat from "./components/FloatingChat";
import HealthStrip from "./components/HealthStrip";
import SeriesChart from "./components/SeriesChart";
import WeatherTable from "./components/WeatherTable";
import { useCities } from "./hooks/useCities";
import { useCitySelection } from "./hooks/useCitySelection";
import { useDashboardData } from "./hooks/useDashboardData";
import { useHealthDeps } from "./hooks/useHealthDeps";
import { useWeatherSocket } from "./hooks/useWeatherSocket";
import { errorMessage } from "./lib/errors";
import { formatDateTime, formatNumber } from "./lib/format";
import { CITY_PALETTE } from "./lib/geo";
import { CITIES_KEY } from "./lib/queryKeys";

const { Content, Footer, Header } = Layout;
const { Text, Title } = Typography;

const EMPTY_CITIES: string[] = [];
const FALLBACK_MAX_CITIES = 3;

interface AppProps {
  isDark?: boolean;
  onToggleTheme?: () => void;
}

export default function App({ isDark = true, onToggleTheme }: AppProps) {
  const queryClient = useQueryClient();
  const citiesQuery = useCities();
  const knownCities = useMemo(
    () => citiesQuery.data?.cities ?? EMPTY_CITIES,
    [citiesQuery.data?.cities],
  );
  const catalogCoordinates = citiesQuery.data?.coordinates;
  const maxPerRequest = citiesQuery.data?.max_per_request ?? FALLBACK_MAX_CITIES;

  const { selected, slots, setCities, toggleCity } = useCitySelection(knownCities, maxPerRequest);
  const dashboard = useDashboardData(selected);
  const health = useHealthDeps();
  const socketStatus = useWeatherSocket();

  useEffect(() => {
    const loadedCities = dashboard.data?.cities;
    if (!loadedCities || knownCities.length === 0) {
      return;
    }
    const knownLower = new Set(knownCities.map((city) => city.toLowerCase()));
    const hasNewCity = loadedCities.some(
      (item) => item.status === "ok" && !knownLower.has(item.city.toLowerCase()),
    );
    if (hasNewCity) {
      void queryClient.invalidateQueries({ queryKey: CITIES_KEY });
    }
  }, [dashboard.data?.cities, knownCities, queryClient]);

  const [chatOpen, setChatOpen] = useState(false);
  const [pendingPrompt, setPendingPrompt] = useState<PendingChatPrompt | null>(null);
  const promptCounter = useRef(0);

  const openChatWithPrompt = useCallback((text: string) => {
    promptCounter.current += 1;
    setPendingPrompt({ id: promptCounter.current, text });
    setChatOpen(true);
  }, []);

  const handleToggleChat = useCallback(() => {
    setChatOpen((current) => !current);
  }, []);

  const handleCloseChat = useCallback(() => {
    setChatOpen(false);
  }, []);

  const handlePendingPromptHandled = useCallback(() => {
    setPendingPrompt(null);
  }, []);

  const handleAskCity = useCallback(
    (city: string) => {
      openChatWithPrompt(`Resume el clima reciente y la tendencia de ${city} en las últimas 24 horas`);
    },
    [openChatWithPrompt],
  );

  const handleAskChart = useCallback(
    (metricLabel: string) => {
      const pairLabel =
        selected.length >= 2
          ? `${selected[0]} y ${selected[1]}`
          : selected[0] ?? "las ciudades seleccionadas";
      openChatWithPrompt(`Compara la evolución de ${metricLabel} entre ${pairLabel} en las últimas 24 horas`);
    },
    [openChatWithPrompt, selected],
  );

  const data = dashboard.data;
  const providerConfigured = data?.provider_configured ?? true;
  const dashboardLoading = dashboard.isPending && !dashboard.data;

  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <div className="app-nav-inner">
          <div className="app-brand">
            <span className="app-brand-mark" aria-hidden="true">
              <CloudOutlined />
            </span>
            <div className="app-brand-copy">
              <Title level={4} className="app-title">
                Weather Dashboard
              </Title>
              <Text className="app-subtitle">Monitoreo climático en vivo</Text>
            </div>
          </div>

          {selected.length > 0 && (
            <div className="app-nav-cities" aria-label="Ciudades activas">
              {selected.map((city, index) => {
                const match = data?.cities.find(
                  (item) => item.city.toLowerCase() === city.toLowerCase(),
                );
                const temp = match?.current?.temperature;
                return (
                  <span key={city} className="app-nav-city-chip">
                    <span
                      className="city-color-dot"
                      style={{ backgroundColor: CITY_PALETTE[index % CITY_PALETTE.length] }}
                      aria-hidden="true"
                    />
                    <span className="app-nav-city-name">{match?.city ?? city}</span>
                    {temp !== undefined && (
                      <span className="app-nav-city-temp">{formatNumber(temp, 1)}°</span>
                    )}
                  </span>
                );
              })}
            </div>
          )}

          <Space size={8} align="center" className="app-nav-actions">
            <span className="app-status-pill">
              <ConnectionBadge status={socketStatus} />
            </span>
            {onToggleTheme && (
              <Tooltip title={isDark ? "Cambiar a modo claro" : "Cambiar a modo oscuro"}>
                <Button
                  type="text"
                  className="theme-toggle-btn"
                  aria-label={isDark ? "Cambiar a modo claro" : "Cambiar a modo oscuro"}
                  icon={isDark ? <SunOutlined /> : <MoonOutlined />}
                  onClick={onToggleTheme}
                />
              </Tooltip>
            )}
          </Space>
        </div>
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
              <Card
                size="small"
                title="Comparar ciudades"
                extra={
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {selected.length}/{maxPerRequest}
                  </Text>
                }
              >
                <CitySelectors
                  cities={knownCities}
                  selected={selected}
                  maxPerRequest={maxPerRequest}
                  loading={citiesQuery.isPending}
                  onChange={setCities}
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

          <Row gutter={[16, 16]} align="stretch">
            <Col xs={24} xl={14}>
              <CityMap
                selected={selected}
                data={data}
                catalogCoordinates={catalogCoordinates}
                loading={dashboardLoading || citiesQuery.isPending}
                onToggleCity={toggleCity}
              />
            </Col>
            <Col xs={24} xl={10}>
              <CityCards
                cities={selected}
                slots={slots}
                data={data}
                loading={dashboardLoading}
                onRetry={() => void dashboard.refetch()}
                onAskCity={handleAskCity}
                stacked
              />
            </Col>
          </Row>

          <SeriesChart
            cities={selected}
            data={data}
            loading={dashboardLoading}
            onAskChart={handleAskChart}
          />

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
        </Space>
      </Content>

      <Footer className="app-footer">
        <Text type="secondary" style={{ fontSize: 12 }}>
          {data
            ? `Datos de ${selected.join(" y ") || "—"} · ventana ${data.window_hours} h · última carga ${formatDateTime(data.generated_at)} · refresco cada ${data.refresh_interval_seconds}s`
            : "Cargando datos del dashboard…"}
        </Text>
      </Footer>

      <FloatingChat
        open={chatOpen}
        onToggle={handleToggleChat}
        onClose={handleCloseChat}
        selectedCities={selected}
        pendingPrompt={pendingPrompt}
        onPendingPromptHandled={handlePendingPromptHandled}
      />
    </Layout>
  );
}
