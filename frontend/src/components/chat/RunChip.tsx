import { LoadingOutlined } from "@ant-design/icons";
import { Tag, Tooltip } from "antd";

import type { ChatRunStatus } from "../../hooks/useChat";
import { runStatusCopy } from "./runStatus";

interface Props {
  status: ChatRunStatus | null;
  /** How many tools the run called; 0 means the answer is not grounded in rows. */
  toolCallCount?: number;
  /** True while the POST is in flight, before any run exists to label. */
  running: boolean;
}

/**
 * The run indicator (S13: "indicador de estado del run").
 *
 * In flight it says "Pensando…" so a slow turn reads as work, not a frozen page.
 * Afterwards it prints the status the backend recorded, because the difference
 * between `ok`, `no_data` and `not_configured` is the behaviour S10 asks the UI to
 * show rather than flatten into one green or red dot.
 */
export default function RunChip({ status, running, toolCallCount }: Props) {
  if (running) {
    return (
      <Tooltip title="El backend está corriendo el loop del agente: tools, aritmética y respuesta.">
        <Tag color="processing" icon={<LoadingOutlined spin />} style={{ marginInlineEnd: 0 }}>
          Pensando…
        </Tag>
      </Tooltip>
    );
  }

  if (!status) {
    return null;
  }

  const copy = runStatusCopy(status, toolCallCount);
  return (
    <Tooltip title={copy.hint}>
      <Tag color={copy.color} style={{ marginInlineEnd: 0 }}>
        {copy.label}
      </Tag>
    </Tooltip>
  );
}
