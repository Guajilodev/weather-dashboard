import { CheckCircleFilled, ClockCircleFilled, DatabaseFilled } from "@ant-design/icons";
import { Tag, Tooltip } from "antd";

import type { ObservationSource } from "../lib/types";

interface Props {
  source: ObservationSource;
  /** From /api/dashboard-data/. False means no API key was ever configured. */
  providerConfigured: boolean;
}

/**
 * Provenance badge (S4: "resiliencia: fallback a datos en DB si falla la API
 * externa"). Three states, and they must not be blended:
 *
 * - live        the provider answered and the row was just written
 * - cache       a still-valid snapshot from Redis, no provider call needed
 * - db_fallback the provider was not usable right now, so history is served
 *
 * `db_fallback` with provider_configured === false is NOT an outage: nobody put a
 * key in the environment. Saying "el proveedor falló" there would be a lie about
 * infrastructure, so the label changes with the flag.
 */
export default function SourceBadge({ source, providerConfigured }: Props) {
  if (source === "live") {
    return (
      <Tooltip title="El proveedor respondió y la fila se guardó ahora mismo.">
        <Tag color="green" icon={<CheckCircleFilled />} style={{ marginInlineEnd: 0 }}>
          En vivo
        </Tag>
      </Tooltip>
    );
  }

  if (source === "cache") {
    return (
      <Tooltip title="Servido desde Redis: el dato sigue dentro de la ventana vigente, no se llamó al proveedor.">
        <Tag color="default" icon={<ClockCircleFilled />} style={{ marginInlineEnd: 0 }}>
          Caché
        </Tag>
      </Tooltip>
    );
  }

  return (
    <Tooltip
      title={
        providerConfigured
          ? "El proveedor no respondió a tiempo: se sirve el último dato persistido en PostgreSQL."
          : "No hay OPENWEATHER_API_KEY configurada, así que nunca se consulta al proveedor: se sirve el histórico de PostgreSQL."
      }
    >
      <Tag color="orange" icon={<DatabaseFilled />} style={{ marginInlineEnd: 0 }}>
        {providerConfigured ? "Histórico (proveedor caído)" : "Histórico (sin API key)"}
      </Tag>
    </Tooltip>
  );
}
