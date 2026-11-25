import { Badge, Tooltip } from "antd";
import type { BadgeProps } from "antd";

import type { SocketStatus } from "../hooks/useWeatherSocket";

const COPY: Record<SocketStatus, { status: NonNullable<BadgeProps["status"]>; text: string; hint: string }> = {
  connected: {
    status: "success",
    text: "Conectado",
    hint: "Canal /ws/weather/ abierto: cards y gráfico se actualizan con cada observación.",
  },
  connecting: {
    status: "processing",
    text: "Conectando…",
    hint: "Abriendo el canal /ws/weather/.",
  },
  reconnecting: {
    status: "warning",
    text: "Reconectando…",
    hint: "El canal cayó y se reintenta con backoff. Mientras tanto el dashboard sigue refrescando por REST.",
  },
};

/**
 * Live-feed chip. It reports the socket, not the page: when it says
 * "Reconectando…" the dashboard still works, because REST polling is the safety
 * net. The tooltip says so instead of hiding it.
 */
export default function ConnectionBadge({ status }: { status: SocketStatus }) {
  const item = COPY[status];
  return (
    <Tooltip title={item.hint}>
      <Badge status={item.status} text={item.text} />
    </Tooltip>
  );
}
