import type { ChatConversation } from "../src/hooks/useConversations";
import type { ChatMessage, ChatRun, ChatToolCall } from "../src/hooks/useChat";

/**
 * Wire fixtures for the chat suite.
 *
 * These shapes were read off the running stack (GET /api/chat/conversations/,
 * GET /api/chat/conversations/<id>/, and the 403/404 error envelopes), then written out
 * by hand: the suite must not carry content stored in someone's database, and a typed
 * literal breaks the moment the serializer changes, which is the warning we want.
 */

export function conversations(): ChatConversation[] {
  return [
    { id: 3, title: "Temperatura promedio Madrid", updated_at: "2026-11-25T14:11:44.186630Z", message_count: 2 },
    { id: 2, title: "Ultimos registros Lima", updated_at: "2026-11-25T14:10:32.589278Z", message_count: 4 },
    { id: 1, title: "", updated_at: "2026-11-25T14:10:32.536270Z", message_count: 0 },
  ];
}

export function toolCall(overrides: Partial<ChatToolCall> = {}): ChatToolCall {
  return {
    name: "consultar_clima",
    arguments: { city: "Madrid", date_from: "2026-11-24", date_to: "2026-11-25" },
    result_summary: { filters: { city: "Madrid" }, row_count: 288 },
    result_count: 288,
    error: "",
    latency_ms: 40,
    ...overrides,
  };
}

export function run(status: ChatRun["status"], overrides: Partial<ChatRun> = {}): ChatRun {
  return {
    id: 11,
    status,
    model: "gemini/gemini-2.0-flash",
    iterations: 2,
    latency_ms: 1400,
    error: "",
    tool_calls: [],
    ...overrides,
  };
}

export function userTurn(content: string, id: number | null = 5): ChatMessage {
  return {
    id,
    role: "user",
    content,
    created_at: "2026-11-25T14:11:44.176772Z",
    run: null,
  };
}

export function assistantTurn(content: string, chatRun: ChatRun | null, id: number | null = 6): ChatMessage {
  return {
    id,
    role: "assistant",
    content,
    created_at: "2026-11-25T14:11:44.181740Z",
    run: chatRun,
  };
}

/** A real local turn: no API key configured, so the run is recorded as not_configured. */
export function detailFixture(): { conversation: ChatConversation; messages: ChatMessage[] } {
  const question = "¿Cómo estuvo el clima en Atlantis?";
  return {
    conversation: {
      id: 3,
      title: question,
      updated_at: "2026-11-25T14:11:44.186630Z",
      message_count: 2,
    },
    messages: [
      userTurn(question),
      assistantTurn(
        "El asistente todavía no está configurado. Falta definir `LLM_MODEL` y `LLM_API_KEY` en el archivo de entorno del backend.",
        run("not_configured", { iterations: 0, latency_ms: 0, error: "missing_api_key" }),
      ),
    ],
  };
}
