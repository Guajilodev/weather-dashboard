import {
  CompressOutlined,
  ExpandOutlined,
  MessageOutlined,
  MinusOutlined,
  RobotOutlined,
} from "@ant-design/icons";
import { Button, Space, Typography } from "antd";
import { useEffect, useState } from "react";

import ChatPanel, { type PendingChatPrompt } from "./ChatPanel";

const { Text } = Typography;

export interface FloatingChatProps {
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  selectedCities: string[];
  pendingPrompt: PendingChatPrompt | null;
  onPendingPromptHandled: () => void;
  defaultExpanded?: boolean;
}

function isMacPlatform(): boolean {
  if (typeof navigator === "undefined") {
    return false;
  }
  return /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent);
}

function hasOpenOverlay(): boolean {
  if (typeof document === "undefined") {
    return false;
  }
  return Boolean(
    document.querySelector(
      ".ant-popover:not(.ant-popover-hidden), .ant-select-dropdown:not(.ant-select-dropdown-hidden)",
    ),
  );
}

export default function FloatingChat({
  open,
  onToggle,
  onClose,
  selectedCities,
  pendingPrompt,
  onPendingPromptHandled,
  defaultExpanded = false,
}: FloatingChatProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [hasOpened, setHasOpened] = useState(open);

  useEffect(() => {
    if (open) {
      setHasOpened(true);
    }
  }, [open]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        onToggle();
      } else if (event.key === "Escape" && open && !event.defaultPrevented && !hasOpenOverlay()) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onToggle, onClose]);

  const contextLabel =
    selectedCities.length > 0
      ? selectedCities.join(" · ")
      : "Tools tipadas · LiteLLM";

  const shortcutLabel = isMacPlatform() ? "⌘K" : "Ctrl+K";

  const windowClass = [
    "floating-chat-window",
    open ? "floating-chat-window-open" : "floating-chat-window-closed",
    expanded ? "floating-chat-window-expanded" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <>
      <section
        id="floating-chat-window"
        className={windowClass}
        aria-label="Ventana flotante del asistente del clima"
        aria-hidden={!open}
      >
        <div className="floating-chat-header">
          <Space size={8} align="center" style={{ minWidth: 0 }}>
            <span className="floating-chat-icon">
              <RobotOutlined />
            </span>
            <div className="floating-chat-heading">
              <Text strong style={{ fontSize: 13, display: "block", lineHeight: 1.25 }}>
                Asistente del clima
              </Text>
              <Text type="secondary" ellipsis style={{ fontSize: 11, display: "block" }}>
                {contextLabel}
              </Text>
            </div>
          </Space>

          <Space size={4}>
            <Button
              size="small"
              type="text"
              className="floating-chat-expand-btn"
              icon={expanded ? <CompressOutlined /> : <ExpandOutlined />}
              onClick={() => setExpanded((current) => !current)}
            >
              {expanded ? "Compactar" : "Ampliar"}
            </Button>
            <Button
              size="small"
              type="text"
              icon={<MinusOutlined />}
              aria-label="Minimizar asistente del clima"
              onClick={onClose}
            />
          </Space>
        </div>

        <div className="floating-chat-body">
          {hasOpened && (
            <ChatPanel
              embedded
              compact={!expanded}
              selectedCities={selectedCities}
              pendingPrompt={pendingPrompt}
              onPendingPromptHandled={onPendingPromptHandled}
            />
          )}
        </div>
      </section>

      <Button
        type="primary"
        shape="round"
        size="large"
        icon={<MessageOutlined />}
        className="floating-chat-fab"
        aria-expanded={open}
        aria-controls="floating-chat-window"
        aria-label={open ? "Ocultar asistente del clima" : "Abrir asistente del clima"}
        onClick={onToggle}
      >
        <span>{open ? "Ocultar chat" : "Asistente del clima"}</span>
        <span className="floating-chat-kbd">{shortcutLabel}</span>
      </Button>
    </>
  );
}
