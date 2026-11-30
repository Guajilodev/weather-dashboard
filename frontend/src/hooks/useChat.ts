import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, streamPost } from "../lib/api";
import { errorMessage } from "../lib/errors";
import { CONVERSATIONS_KEY, conversationKey, type ChatConversation } from "./useConversations";

export const CHAT_MAX_MESSAGE_CHARS = 2000;

export type ChatRole = "user" | "assistant";

export type ChatRunStatus =
  | "ok"
  | "no_data"
  | "clarification"
  | "llm_error"
  | "tool_error"
  | "iteration_limit"
  | "not_configured";

export interface ChatToolCall {
  name: string;
  arguments: Record<string, unknown>;
  result_summary: Record<string, unknown>;
  result_count: number;
  error: string;
  latency_ms: number;
}

export interface ChatRun {
  id: number;
  status: ChatRunStatus;
  model: string;
  iterations: number;
  latency_ms: number;
  error: string;
  tool_calls: ChatToolCall[];
}

export interface ChatMessage {
  id: number | null;
  role: ChatRole;
  content: string;
  created_at: string;
  run: ChatRun | null;
  pending?: boolean;
  failed?: boolean;
}

export interface ConversationDetail {
  conversation: ChatConversation | null;
  messages: ChatMessage[];
}

interface SendMessageInput {
  conversation_id?: number;
  content: string;
  selected_cities?: string[];
  timezone?: string;
}

interface PostMessageResponse {
  conversation: ChatConversation;
  messages: ChatMessage[];
  run: ChatRun;
}

const NO_MESSAGES: ChatMessage[] = [];

export function pendingUserMessage(content: string): ChatMessage {
  return {
    id: null,
    role: "user",
    content: content.trim(),
    created_at: new Date().toISOString(),
    run: null,
    pending: true,
  };
}

export function mergeMessages(
  current: readonly ChatMessage[],
  incoming: readonly ChatMessage[],
): ChatMessage[] {
  const result = [...current];
  const dropped = new Set<number>();

  for (const message of incoming) {
    const isSameTurn = (candidate: ChatMessage): boolean =>
      (message.id !== null && candidate.id === message.id) ||
      (candidate.pending === true &&
        candidate.role === message.role &&
        candidate.content === message.content);

    let target = -1;
    for (let index = 0; index < result.length; index += 1) {
      if (dropped.has(index) || !isSameTurn(result[index])) {
        continue;
      }
      if (target < 0) {
        target = index;
      } else {
        dropped.add(index);
      }
    }

    if (target < 0) {
      result.push(message);
    } else {
      result[target] = message;
    }
  }

  return result.filter((_, index) => !dropped.has(index));
}

export function remainingChars(draft: string): number {
  return CHAT_MAX_MESSAGE_CHARS - draft.trim().length;
}

export function overLimitChars(draft: string): number {
  return Math.max(0, draft.trim().length - CHAT_MAX_MESSAGE_CHARS);
}

export function isSendable(draft: string, running: boolean): boolean {
  const length = draft.trim().length;
  return !running && length > 0 && length <= CHAT_MAX_MESSAGE_CHARS;
}

export function useChat(
  conversationId: number | null,
  onConversationReady?: (conversation: ChatConversation) => void,
  selectedCities?: readonly string[],
) {
  const queryClient = useQueryClient();

  const detail = useQuery({
    queryKey: conversationKey(conversationId),
    queryFn: () =>
      api.get<ConversationDetail>(`/api/chat/conversations/${conversationId}/`),
    enabled: conversationId !== null,
    staleTime: 60_000,
  });

  const [streamingText, setStreamingText] = useState("");
  const [streamStatus, setStreamStatus] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: async (input: SendMessageInput): Promise<PostMessageResponse> => {
      setStreamingText("");
      setStreamStatus(null);
      let donePayload: PostMessageResponse | null = null;
      let streamError: string | null = null;

      await streamPost("/api/chat/messages/stream/", input, ({ event, data }) => {
        if (event === "status" && data && typeof data === "object") {
          const tool = (data as { tool?: string }).tool;
          if (tool) {
            setStreamStatus(`Consultando ${tool}…`);
          }
        } else if (event === "delta" && data && typeof data === "object") {
          const delta = (data as { delta?: string }).delta;
          if (typeof delta === "string") {
            setStreamingText((prev) => prev + delta);
          }
        } else if (event === "done") {
          donePayload = data as PostMessageResponse;
        } else if (event === "error" && data && typeof data === "object") {
          streamError = (data as { detail?: string }).detail ?? "Error al responder";
        }
      });

      if (streamError) {
        throw new Error(streamError);
      }
      if (!donePayload) {
        throw new Error("La respuesta se interrumpió antes de completarse.");
      }
      return donePayload;
    },
    onSettled: () => {
      setStreamingText("");
      setStreamStatus(null);
    },
  });
  const { mutateAsync, reset: resetSend } = mutation;

  const lastId = useRef(conversationId);
  useEffect(() => {
    if (lastId.current !== conversationId) {
      lastId.current = conversationId;
      resetSend();
    }
  }, [conversationId, resetSend]);

  const readyRef = useRef(onConversationReady);
  const selectedCitiesRef = useRef(selectedCities);
  useEffect(() => {
    readyRef.current = onConversationReady;
    selectedCitiesRef.current = selectedCities;
  });

  const send = useCallback(
    async (draft: string): Promise<boolean> => {
      const content = draft.trim();
      if (!content) {
        return false;
      }

      const slot = queryClient.getQueryData<ConversationDetail>(conversationKey(conversationId));
      const targetId = conversationId ?? slot?.conversation?.id ?? null;
      const key = conversationKey(targetId);

      queryClient.setQueryData<ConversationDetail>(key, (previous) => ({
        conversation: previous?.conversation ?? slot?.conversation ?? null,
        messages: mergeMessages(previous?.messages ?? [], [pendingUserMessage(content)]),
      }));

      try {
        const activeCities = selectedCitiesRef.current?.filter(Boolean);
        let browserTimezone: string | undefined;
        try {
          const resolved =
            typeof Intl !== "undefined"
              ? Intl.DateTimeFormat().resolvedOptions().timeZone
              : undefined;
          if (resolved && (resolved.includes("/") || resolved === "UTC") && resolved !== "Etc/Unknown") {
            browserTimezone = resolved;
          }
        } catch {
          browserTimezone = undefined;
        }
        const data = await mutateAsync({
          conversation_id: targetId ?? undefined,
          content,
          selected_cities: activeCities && activeCities.length > 0 ? activeCities : undefined,
          timezone: browserTimezone,
        });

        const previous = queryClient.getQueryData<ConversationDetail>(key);
        const snapshot: ConversationDetail = {
          conversation: data.conversation,
          messages: mergeMessages(previous?.messages ?? [], data.messages),
        };
        queryClient.setQueryData(key, snapshot);
        if (data.conversation.id !== targetId) {
          queryClient.setQueryData(conversationKey(data.conversation.id), snapshot);
          readyRef.current?.(data.conversation);
        }
        if (targetId !== conversationId) {
          queryClient.removeQueries({ queryKey: conversationKey(conversationId) });
        }
        void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
        return true;
      } catch {
        queryClient.setQueryData<ConversationDetail>(key, (previous) =>
          previous
            ? {
                ...previous,
                messages: previous.messages.map((message) =>
                  message.pending && message.role === "user" && message.content === content
                    ? { ...message, failed: true }
                    : message,
                ),
              }
            : previous,
        );
        return false;
      }
    },
    [conversationId, mutateAsync, queryClient],
  );

  return {
    messages: detail.data?.messages ?? NO_MESSAGES,
    conversation: detail.data?.conversation ?? null,
    isHistoryLoading: conversationId !== null && detail.isPending,
    historyError: detail.isError ? errorMessage(detail.error) : null,
    retryHistory: () => void detail.refetch(),
    send,
    isRunning: mutation.isPending,
    streamingText,
    streamStatus,
    sendError: mutation.error ? errorMessage(mutation.error) : null,
    clearSendError: resetSend,
  };
}
