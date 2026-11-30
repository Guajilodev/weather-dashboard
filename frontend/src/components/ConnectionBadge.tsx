import { Badge, Tooltip } from "antd";
import type { BadgeProps } from "antd";

import type { SocketStatus } from "../hooks/useWeatherSocket";

const COPY: Record<SocketStatus, { status: NonNullable<BadgeProps["status"]>; text: string; hint: string }> = {
  connected: {
    status: "success",
    text: "Conectado",
    hint: "Actualizaciones en tiempo real activas.",
  },
  connecting: {
    status: "processing",
    text: "Conectando…",
    hint: "Estableciendo conexión en tiempo real.",
  },
  reconnecting: {
    status: "warning",
    text: "Reconectando…",
    hint: "Conexión interrumpida; reintentando.",
  },
};

export default function ConnectionBadge({ status }: { status: SocketStatus }) {
  const item = COPY[status];
  return (
    <Tooltip title={item.hint}>
      <Badge status={item.status} text={item.text} />
    </Tooltip>
  );
}
