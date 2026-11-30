import { LoadingOutlined } from "@ant-design/icons";
import { Tag, Tooltip } from "antd";

import type { ChatRunStatus } from "../../hooks/useChat";
import { runStatusCopy } from "./runStatus";

interface Props {
  status: ChatRunStatus | null;
  toolCallCount?: number;
  running: boolean;
}

export default function RunChip({ status, running, toolCallCount }: Props) {
  if (running) {
    return (
      <Tag color="processing" icon={<LoadingOutlined spin />} style={{ marginInlineEnd: 0 }}>
        Pensando…
      </Tag>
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
