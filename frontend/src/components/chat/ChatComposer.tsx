import { SendOutlined } from "@ant-design/icons";
import { Button, Input, Space, Tooltip, Typography } from "antd";
import { useEffect, useRef, type ComponentRef, type KeyboardEvent } from "react";

import {
  CHAT_MAX_MESSAGE_CHARS,
  isSendable,
  overLimitChars,
  remainingChars,
} from "../../hooks/useChat";

const { TextArea } = Input;
const { Text } = Typography;

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  running: boolean;
}

export default function ChatComposer({ value, onChange, onSubmit, running }: Props) {
  const inputRef = useRef<ComponentRef<typeof TextArea> | null>(null);
  const wasRunning = useRef(running);
  const over = overLimitChars(value);
  const canSend = isSendable(value, running);

  useEffect(() => {
    if (wasRunning.current && !running) {
      inputRef.current?.focus();
    }
    wasRunning.current = running;
  }, [running]);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) {
        onSubmit();
      }
    }
  };

  return (
    <Space direction="vertical" size={6} style={{ width: "100%" }}>
      <TextArea
        ref={inputRef}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Pregunta por el clima, pronósticos o comparaciones…"
        autoSize={{ minRows: 2, maxRows: 6 }}
        disabled={running}
      />

      <div className="chat-composer-actions">
        <Text type={over > 0 ? "danger" : "secondary"} style={{ fontSize: 11 }}>
          {over > 0
            ? `Excedes el límite por ${over} ${over === 1 ? "carácter" : "caracteres"} (máximo ${CHAT_MAX_MESSAGE_CHARS})`
            : `${remainingChars(value)} caracteres restantes de ${CHAT_MAX_MESSAGE_CHARS}`}
        </Text>
        <Space size={8}>
          <Tooltip title="Shift+Enter para salto de línea">
            <Text type="secondary" style={{ fontSize: 11 }}>
              Enter envía
            </Text>
          </Tooltip>
          <Button
            type="primary"
            size="small"
            icon={<SendOutlined />}
            onClick={onSubmit}
            disabled={!canSend}
            loading={running}
          >
            Enviar
          </Button>
        </Space>
      </div>
    </Space>
  );
}
