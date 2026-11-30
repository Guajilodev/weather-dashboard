import { Alert, App, Button, Card, Empty, Skeleton, Space, Typography } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";

import { useChat } from "../hooks/useChat";
import {
  nextActiveId,
  useConversations,
  useCreateConversation,
  useDeleteConversation,
  type ChatConversation,
} from "../hooks/useConversations";
import { errorMessage } from "../lib/errors";
import ChatComposer from "./chat/ChatComposer";
import ConversationList from "./chat/ConversationList";
import MessageBubble from "./chat/MessageBubble";
import RunChip from "./chat/RunChip";

const { Text } = Typography;

const EMPTY_CONVERSATIONS: ChatConversation[] = [];

const SUGGESTED_PROMPTS = [
  "¿Cuál fue la temperatura promedio en Madrid en las últimas 24 horas?",
  "Muéstrame los últimos 5 registros de Lima",
  "¿Cuál fue el viento máximo en Madrid ayer?",
  "¿Cómo estuvo el clima en Atlantis?",
];

const ABSTENTION_HINT =
  "Atlantis no tiene filas guardadas: ese caso muestra al agente abstenerse en lugar de inventar datos.";

export interface PendingChatPrompt {
  id: number;
  text: string;
}

export interface ChatPanelProps {
  selectedCities?: string[];
  pendingPrompt?: PendingChatPrompt | null;
  onPendingPromptHandled?: () => void;
  embedded?: boolean;
  compact?: boolean;
}

export default function ChatPanel({
  selectedCities,
  pendingPrompt = null,
  onPendingPromptHandled,
  embedded = false,
  compact = false,
}: ChatPanelProps = {}) {
  const { message: notify } = App.useApp();
  const conversationsQuery = useConversations();
  const createConversation = useCreateConversation();
  const deleteConversation = useDeleteConversation();

  const conversations = useMemo(
    () => conversationsQuery.data?.results ?? EMPTY_CONVERSATIONS,
    [conversationsQuery.data],
  );

  const [activeId, setActiveId] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const settled = useRef(false);

  const chat = useChat(
    activeId,
    (conversation) => {
      settled.current = true;
      setActiveId(conversation.id);
    },
    selectedCities,
  );

  const handledPromptId = useRef<number | null>(null);
  useEffect(() => {
    if (!pendingPrompt || handledPromptId.current === pendingPrompt.id) {
      return;
    }
    handledPromptId.current = pendingPrompt.id;
    setDraft(pendingPrompt.text);
    onPendingPromptHandled?.();
  }, [pendingPrompt, onPendingPromptHandled]);

  useEffect(() => {
    if (settled.current || activeId !== null || conversations.length === 0) {
      return;
    }
    settled.current = true;
    setActiveId(conversations[0].id);
  }, [conversations, activeId]);

  const scrollRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const node = scrollRef.current;
    if (node) {
      node.scrollTop = node.scrollHeight;
    }
  }, [chat.messages.length, chat.isRunning, activeId]);

  const startNewChat = () => {
    settled.current = true;
    if (activeId === null) {
      return;
    }
    const active = conversations.find((item) => item.id === activeId);
    if (active && active.message_count === 0) {
      return;
    }
    createConversation.mutate(undefined, {
      onSuccess: (created) => {
        setActiveId(created.id);
        setDraft("");
      },
      onError: (error) => void notify.error(errorMessage(error)),
    });
  };

  const openConversation = (id: number) => {
    settled.current = true;
    if (id === activeId) {
      return;
    }
    setActiveId(id);
    setDraft("");
    chat.clearSendError();
  };

  const requestDelete = (id: number) => {
    settled.current = true;
    deleteConversation.mutate(id, {
      onSuccess: () => {
        if (id !== activeId) {
          return;
        }
        setActiveId(nextActiveId(conversations, id));
        setDraft("");
        chat.clearSendError();
      },
      onError: (error) => void notify.error(errorMessage(error)),
    });
  };

  const submit = async () => {
    const sent = await chat.send(draft);
    if (sent) {
      setDraft("");
    }
  };

  const booting = conversationsQuery.isPending && activeId === null;
  const showEmpty = !booting && !chat.isHistoryLoading && chat.messages.length === 0;
  const contextualPrompts = useMemo(() => {
    if (!selectedCities || selectedCities.length === 0) {
      return SUGGESTED_PROMPTS;
    }
    if (selectedCities.length >= 2) {
      const [first, second] = selectedCities;
      return [
        `Compara temperatura y humedad entre ${first} y ${second} en las últimas 24 horas`,
        `¿Conviene salir a correr hoy en ${first}?`,
        `Muéstrame los últimos 5 registros de ${second}`,
        "¿Cómo estuvo el clima en Atlantis?",
      ];
    }
    const [only] = selectedCities;
    return [
      `¿Cuál fue la temperatura promedio en ${only} en las últimas 24 horas?`,
      `Muéstrame los últimos 5 registros de ${only}`,
      "¿Cómo estuvo el clima en Atlantis?",
    ];
  }, [selectedCities]);

  const body = (
    <div className={embedded ? "chat-layout chat-layout-embedded" : "chat-layout"}>
      <div className="chat-sidebar">
        <ConversationList
          conversations={conversations}
          activeId={activeId}
          loading={conversationsQuery.isPending}
          error={
            conversationsQuery.isError ? errorMessage(conversationsQuery.error) : null
          }
          creating={createConversation.isPending}
          deletingId={deleteConversation.variables ?? null}
          runningId={chat.isRunning ? activeId : null}
          defaultCollapsed={compact}
          onSelect={openConversation}
          onNew={startNewChat}
          onDelete={requestDelete}
          onRetry={() => void conversationsQuery.refetch()}
        />
      </div>

      <div className="chat-main">
        {chat.sendError && (
          <Alert
            type="error"
            showIcon
            closable
            message="El mensaje no se pudo enviar"
            description={`${chat.sendError} Tu texto sigue en el cuadro de escritura; inténtalo de nuevo.`}
            onClose={chat.clearSendError}
            action={
              <Button size="small" onClick={() => void submit()}>
                Reintentar
              </Button>
            }
          />
        )}

        {chat.historyError && (
          <Alert
            type="error"
            showIcon
            message="No se pudo cargar esta conversación"
            description={chat.historyError}
            action={
              <Button size="small" onClick={chat.retryHistory}>
                Reintentar
              </Button>
            }
          />
        )}

        <div className="chat-scroll" ref={scrollRef}>
          {booting && <Skeleton active paragraph={{ rows: 4 }} />}

          {showEmpty && (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Text type="secondary" style={{ fontSize: 12 }}>
                  Pregunta por el clima o pide una recomendación
                </Text>
              }
            >
              <Space direction="vertical" size={6} style={{ width: "100%" }}>
                {contextualPrompts.map((prompt) => (
                  <Button
                    key={prompt}
                    block
                    size="small"
                    style={{
                      whiteSpace: "normal",
                      textAlign: "start",
                      height: "auto",
                      paddingInline: 10,
                      paddingBlock: 5,
                      fontSize: 12,
                    }}
                    disabled={chat.isRunning}
                    onClick={() => setDraft(prompt)}
                  >
                    {prompt}
                  </Button>
                ))}
                <Text type="secondary" style={{ fontSize: 11 }}>
                  {ABSTENTION_HINT}
                </Text>
              </Space>
            </Empty>
          )}

          {chat.messages.map((entry, index) => (
            <MessageBubble
              key={entry.id ?? `pending-${entry.role}-${index}`}
              message={entry}
            />
          ))}

          {chat.isRunning && (
            <div className="chat-row chat-row-assistant">
              <div className="chat-bubble">
                <div className="chat-bubble-head">
                  <RunChip running status={null} />
                </div>
                <Text type="secondary" style={{ fontSize: 11 }}>
                  Consultando las tools y PostgreSQL; el resultado queda registrado en el
                  run, incluido el de abstenerse.
                </Text>
              </div>
            </div>
          )}
        </div>

        <ChatComposer
          value={draft}
          onChange={setDraft}
          onSubmit={() => void submit()}
          running={chat.isRunning}
        />
      </div>
    </div>
  );

  if (embedded) {
    return body;
  }

  return (
    <Card
      size="small"
      title="Asistente del clima"
      extra={
        <Text type="secondary" style={{ fontSize: 12 }}>
          Tools tipadas · LiteLLM
        </Text>
      }
    >
      {body}
    </Card>
  );
}
