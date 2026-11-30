import { Tag, Tooltip, Typography } from "antd";

import { formatClock, formatDateTime } from "../../lib/format";
import type { ChatMessage } from "../../hooks/useChat";
import RunChip from "./RunChip";
import ToolCallList from "./ToolCallList";
import { formatLatency, runStatusCopy } from "./runStatus";

const { Text } = Typography;

interface Props {
  message: ChatMessage;
}

export default function MessageBubble({ message }: Props) {
  const isUser = message.role === "user";
  const run = message.run;
  const copy = run ? runStatusCopy(run.status, run.tool_calls.length) : null;

  return (
    <div className={`chat-row ${isUser ? "chat-row-user" : "chat-row-assistant"}`}>
      <div className={isUser ? "chat-bubble chat-bubble-user" : "chat-bubble"}>
        <div className="chat-bubble-head">
          <Text type="secondary" style={{ fontSize: 11 }}>
            {isUser ? "Tú" : "Asistente"}
          </Text>
          <Tooltip title={formatDateTime(message.created_at)}>
            <Text type="secondary" style={{ fontSize: 11 }}>
              {formatClock(message.created_at)}
            </Text>
          </Tooltip>
          {message.pending && (
            <Text type="danger" style={{ fontSize: 11 }}>
              {message.failed ? "No se pudo enviar" : "Enviando…"}
            </Text>
          )}
          {!isUser && run && (
            <RunChip
              running={false}
              status={run.status}
              toolCallCount={run.tool_calls.length}
            />
          )}
        </div>

        <div className="chat-content">{message.content}</div>

        {!isUser && run && copy && copy.tone !== "ok" && (
          <Text type="secondary" style={{ fontSize: 11 }}>
            {copy.hint}
          </Text>
        )}

        {!isUser && run && (
          <>
            <ToolCallList calls={run.tool_calls} />
            <div className="chat-run-meta">
              <Text type="secondary" style={{ fontSize: 11 }}>
                {run.model} · {formatLatency(run.latency_ms)}
              </Text>
              {run.error && (
                <Tag style={{ fontSize: 11, marginInlineEnd: 0 }}>{run.error}</Tag>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
