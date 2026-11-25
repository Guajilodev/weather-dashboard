import { Alert, Card, Spin, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";

import { api } from "./lib/api";

const { Title, Paragraph } = Typography;

/**
 * Bootstrap screen. It proves the full chain works before the dashboard exists:
 * browser -> nginx -> Django -> JSON back. Replaced by the real dashboard in the
 * next slice.
 */
export default function App() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<{ status: string; service: string; time: string }>("/api/health/"),
  });

  return (
    <main style={{ maxWidth: 720, margin: "64px auto", padding: "0 16px" }}>
      <Card>
        <Title level={3}>Weather Dashboard</Title>
        <Paragraph type="secondary">
          Verificando la cadena frontend → nginx → backend.
        </Paragraph>
        {health.isPending && <Spin />}
        {health.isError && (
          <Alert
            type="error"
            showIcon
            message="No se pudo contactar al backend"
            description={health.error instanceof Error ? health.error.message : "Error desconocido"}
          />
        )}
        {health.data && (
          <Alert
            type="success"
            showIcon
            message="Backend operativo"
            description={`${health.data.service} · ${health.data.time}`}
          />
        )}
      </Card>
    </main>
  );
}
