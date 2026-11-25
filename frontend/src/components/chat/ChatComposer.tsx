import { SendOutlined } from "@ant-design/icons";
import { Button, Input, Space, Tooltip, Typography } from "antd";
import type { KeyboardEvent } from "react";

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

/**
 * The composer (S13: "input + historial"). Enter sends, Shift+Enter writes a newline,
 * and the counter is the backend's own 2000-character rule (assistant/views.py)
 * measured on the stripped text, so a message is refused on screen instead of coming
 * back as a 400 after the person lost the draft.
 */
export default function ChatComposer({ value, onChange, onSubmit, running }: Props) {
  const over = overLimitChars(value);
  const canSend = isSendable(value, running);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // isComposing: Enter while an IME candidate is open accepts that text, it is not
    // the person finishing the message.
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
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Preguntá por el clima guardado: ciudades, promedios, últimos registros…"
        autoSize={{ minRows: 2, maxRows: 6 }}
        disabled={running}
      />

      <div className="chat-composer-actions">
        <Text type={over > 0 ? "danger" : "secondary"} style={{ fontSize: 11 }}>
          {over > 0
            ? `Te pasás por ${over} ${over === 1 ? "carácter" : "caracteres"} (máximo ${CHAT_MAX_MESSAGE_CHARS})`
            : `${remainingChars(value)} caracteres restantes de ${CHAT_MAX_MESSAGE_CHARS}`}
        </Text>
        <Space size={8}>
          <Tooltip title="Enter envía; Shift+Enter agrega una línea.">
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
