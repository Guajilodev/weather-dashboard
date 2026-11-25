import { ToolOutlined } from "@ant-design/icons";
import { Collapse, Space, Tag, Typography } from "antd";

import type { ChatToolCall } from "../../hooks/useChat";
import { formatLatency } from "./runStatus";
import { describeRowCount, describeToolArguments, formatToolValue } from "./toolArgs";

const { Text } = Typography;

interface Props {
  calls: ChatToolCall[];
}

/**
 * "N herramientas" and what each one did (S13: "vista breve de qué tools se llamaron
 * (sin secrets)").
 *
 * The header stays one line tall so a long history does not become an accordion
 * maze; the evidence — the canonical tool name, the filters the model asked for, the
 * row count and the duration — is one click away. Names are printed as the backend
 * spells them (`consultar_clima`, `calcular_estadistica`) because those are the
 * strings a reader matches against the README's tool design (S9).
 */
export default function ToolCallList({ calls }: Props) {
  if (calls.length === 0) {
    return null;
  }

  const items = [
    {
      key: "tools",
      /**
       * Rendered but collapsed. AntD drops a closed panel's children from the DOM,
       * which would make the evidence unselectable and invisible to a screen reader
       * that walks the page; the header stays one line tall either way.
       */
      forceRender: true,
      label: (
        <Space size={6}>
          <ToolOutlined style={{ fontSize: 12 }} />
          <Text style={{ fontSize: 12 }}>
            {calls.length} {calls.length === 1 ? "herramienta" : "herramientas"}
          </Text>
        </Space>
      ),
      children: (
        <Space direction="vertical" size={6} style={{ width: "100%" }}>
          {calls.map((call, index) => {
            const args = describeToolArguments(call.arguments);
            const value = formatToolValue(call.result_summary);
            return (
              <div className="chat-tool" key={`${call.name}-${index}`}>
                <Space size={6} wrap>
                  <Text code style={{ fontSize: 12 }}>
                    {call.name}
                  </Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {describeRowCount(call.result_count)}
                  </Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {formatLatency(call.latency_ms)}
                  </Text>
                  {call.error && (
                    <Tag color="orange" style={{ marginInlineEnd: 0, fontSize: 12 }}>
                      {call.error}
                    </Tag>
                  )}
                </Space>
                {args.length > 0 ? (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {args.map((line) => `${line.label}: ${line.value}`).join(" · ")}
                  </Text>
                ) : (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Sin argumentos registrados
                  </Text>
                )}
                {value !== null && (
                  <Text style={{ fontSize: 12 }}>
                    Valor calculado: <Text strong>{value}</Text>
                  </Text>
                )}
              </div>
            );
          })}
        </Space>
      ),
    },
  ];

  return <Collapse size="small" items={items} />;
}
