import { CheckCircleFilled, ClockCircleFilled, DatabaseFilled } from "@ant-design/icons";
import { Tag, Tooltip } from "antd";

import type { ObservationSource } from "../lib/types";

interface Props {
  source: ObservationSource;
  providerConfigured: boolean;
}

export default function SourceBadge({ source, providerConfigured }: Props) {
  if (source === "live") {
    return (
      <Tooltip title="Lectura actualizada en tiempo real.">
        <Tag color="green" icon={<CheckCircleFilled />} style={{ marginInlineEnd: 0 }}>
          En vivo
        </Tag>
      </Tooltip>
    );
  }

  if (source === "cache") {
    return (
      <Tooltip title="Lectura reciente en caché.">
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
          ? "Sin respuesta en vivo; se muestra el último registro guardado."
          : "Consulta en vivo sin configurar; se muestran datos guardados."
      }
    >
      <Tag color="orange" icon={<DatabaseFilled />} style={{ marginInlineEnd: 0 }}>
        {providerConfigured ? "Histórico (sin conexión)" : "Histórico"}
      </Tag>
    </Tooltip>
  );
}
