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

/**
 * One turn of the conversation (S13: "input + historial").
 *
 * Placement carries who spoke — the person's messages sit right, the assistant's
 * left — and the assistant's carry the run record next to the text: the status chip,
 * a sentence about what that status means, the tools it called and how long they
 * took. Content is rendered as text, never as HTML, so a model or a stored row cannot
 * inject markup (S6).
 */
export default function MessageBubble({ message }: Props) {
  const isUser = message.role === "user";
  const run = message.run;
  const copy = run ? runStatusCopy(run.status, run.tool_calls.length) : null;

  return (
    <div className={`chat-row ${isUser ? "chat-row-user" : "chat-row-assistant"}`}>
      <div className={isUser ? "chat-bubble chat-bubble-user" : "chat-bubble"}>
        <div className="chat-bubble-head">
          <Text type="secondary" style={{ fontSize: 11 }}>
            {isUser ? "Vos" : "Asistente"}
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
            {run.tool_calls.length === 0 && (
              <Text type="secondary" style={{ fontSize: 11 }}>
                Este run no llamó ninguna tool.
              </Text>
            )}
            <div className="chat-run-meta">
              <Text type="secondary" style={{ fontSize: 11 }}>
                {run.model} · {run.iterations}{" "}
                {run.iterations === 1 ? "iteración" : "iteraciones"} ·{" "}
                {formatLatency(run.latency_ms)}
              </Text>
              {run.error && (
                <Tooltip title="Código de error guardado en el run. El backend no registra el mensaje del proveedor, solo esta clase.">
                  <Tag style={{ fontSize: 11, marginInlineEnd: 0 }}>{run.error}</Tag>
                </Tooltip>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
