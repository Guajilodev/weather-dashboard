import { DeleteOutlined, PlusOutlined, ReloadOutlined, UnorderedListOutlined } from "@ant-design/icons";
import { Alert, Button, Collapse, Popconfirm, Skeleton, Space, Typography } from "antd";

import { formatAge, formatDateTime } from "../../lib/format";
import type { ChatConversation } from "../../hooks/useConversations";

const { Text } = Typography;

interface Props {
  conversations: ChatConversation[];
  activeId: number | null;
  loading: boolean;
  error: string | null;
  creating: boolean;
  /** Row whose DELETE is in flight, so its own action spins and nothing doubles up. */
  deletingId: number | null;
  /** Conversation with a run in flight; deleting it mid-turn would orphan the answer. */
  runningId: number | null;
  onSelect: (id: number) => void;
  onNew: () => void;
  onDelete: (id: number) => void;
  onRetry: () => void;
}

/** Between "Nuevo chat" and the first message a conversation has no title yet. */
function titleOf(conversation: ChatConversation): string {
  return conversation.title.trim() || "Sin título";
}

function ageSeconds(value: string): number | null {
  const moment = Date.parse(value);
  return Number.isNaN(moment) ? null : Math.max(0, (Date.now() - moment) / 1000);
}

/**
 * Conversation list, collapsible, with the active row highlighted (S12).
 *
 * The rows come straight from the list query: newest activity first is the backend's
 * ordering, so the panel neither sorts nor keeps a second copy. Each row is a select
 * button plus its own delete, and the row is a plain container because a button cannot
 * nest a button — the delete action has to be reachable without opening the chat.
 *
 * Deleting asks first: it takes the messages, the run record and the tool calls under
 * it (CASCADE on the backend), and there is no undo. While a run is in flight for that
 * conversation the action is disabled, because the answer would land on a row that is
 * already gone.
 */
export default function ConversationList({
  conversations,
  activeId,
  loading,
  error,
  creating,
  deletingId,
  runningId,
  onSelect,
  onNew,
  onDelete,
  onRetry,
}: Props) {
  const body = loading ? (
    <Skeleton active paragraph={{ rows: 3 }} />
  ) : conversations.length === 0 ? (
    <Text type="secondary" style={{ fontSize: 12 }}>
      Todavía no hay conversaciones. El primer mensaje abre una.
    </Text>
  ) : (
    <div className="chat-list">
      {conversations.map((conversation) => (
        <div
          key={conversation.id}
          className={`chat-item ${conversation.id === activeId ? "chat-item-active" : ""}`}
        >
          <button type="button" className="chat-item-select" onClick={() => onSelect(conversation.id)}>
            <Text className="chat-item-title" style={{ fontSize: 13 }} ellipsis={{ tooltip: titleOf(conversation) }}>
              {titleOf(conversation)}
            </Text>
            <Text type="secondary" className="chat-item-meta" style={{ fontSize: 11 }}>
              {conversation.message_count}{" "}
              {conversation.message_count === 1 ? "mensaje" : "mensajes"} ·{" "}
              {formatAge(ageSeconds(conversation.updated_at))} · #{conversation.id}
              <span className="chat-item-time">{formatDateTime(conversation.updated_at)}</span>
            </Text>
          </button>

          <Popconfirm
            title="¿Borrar esta conversación?"
            description={`Se van ${conversation.message_count} ${
              conversation.message_count === 1 ? "mensaje" : "mensajes"
            } y su registro de runs. No se puede deshacer.`}
            okText="Borrar"
            cancelText="Cancelar"
            okButtonProps={{ danger: true }}
            disabled={conversation.id === runningId}
            onConfirm={() => onDelete(conversation.id)}
          >
            <Button
              type="text"
              size="small"
              danger
              aria-label={`Borrar conversación ${conversation.id}`}
              icon={<DeleteOutlined />}
              loading={deletingId === conversation.id}
              disabled={conversation.id === runningId}
            />
          </Popconfirm>
        </div>
      ))}
    </div>
  );

  return (
    <Space direction="vertical" size={8} style={{ width: "100%" }}>
      <Space size={8} wrap style={{ width: "100%", justifyContent: "space-between" }}>
        <Button type="primary" size="small" icon={<PlusOutlined />} loading={creating} onClick={onNew}>
          Nuevo chat
        </Button>
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={onRetry}
          loading={loading}
          aria-label="Refrescar conversaciones"
        />
      </Space>

      {error && (
        <Alert
          type="error"
          showIcon
          message="No se pudo cargar el historial de chats"
          description={error}
        />
      )}

      <Collapse
        size="small"
        defaultActiveKey={["conversations"]}
        items={[
          {
            key: "conversations",
            label: (
              <Space size={6}>
                <UnorderedListOutlined style={{ fontSize: 12 }} />
                <Text style={{ fontSize: 12 }}>
                  Conversaciones · {conversations.length}
                </Text>
              </Space>
            ),
            children: body,
          },
        ]}
      />
    </Space>
  );
}
