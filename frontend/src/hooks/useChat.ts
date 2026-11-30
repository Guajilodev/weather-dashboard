import { useCallback, useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { errorMessage } from "../lib/errors";
import { CONVERSATIONS_KEY, conversationKey, type ChatConversation } from "./useConversations";

/**
 * One conversation's history plus the send path (S13: "input + historial").
 *
 * The cached detail response is the single source of truth for the message list:
 * the component never holds messages in its own state, which is what makes the
 * history survive a reload (S12) without a second copy to keep in sync. Writes go
 * through `setQueryData` and reconciliation through `mergeMessages`, so an optimistic
 * bubble and the server's copy of the same message cannot end up side by side.
 *
 * `api.post` carries the CSRF token, so a send is one call away from the contract
 * in assistant/views.py: {conversation, messages: [user, assistant], run}.
 */

/** Mirrors assistant/views.MAX_MESSAGE_CHARS, enforced on the stripped text. */
export const CHAT_MAX_MESSAGE_CHARS = 2000;

export type ChatRole = "user" | "assistant";

/** assistant/models.AgentRun.Status, one label per value (see components/chat/runStatus.ts). */
export type ChatRunStatus =
  | "ok"
  | "no_data"
  | "clarification"
  | "llm_error"
  | "tool_error"
  | "iteration_limit"
  | "not_configured";

/** One tool invocation. No id: the backend emits them in call order. */
export interface ChatToolCall {
  name: string;
  /** Model-supplied arguments, sanitised by the backend. Read through an allowlist. */
  arguments: Record<string, unknown>;
  /** tools.ToolResult.to_summary(): filters, row_count, at most three sample rows. */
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
  /** Exception class name only, chosen so a provider header can never ride along. */
  error: string;
  tool_calls: ChatToolCall[];
}

/** One turn. `id: null` marks the local copy the server has not confirmed yet. */
export interface ChatMessage {
  id: number | null;
  role: ChatRole;
  content: string;
  created_at: string;
  run: ChatRun | null;
  /** True only on the optimistic copy, and the handle reconciliation matches on. */
  pending?: boolean;
  /** A pending copy whose POST failed: still shown, because the draft is not lost. */
  failed?: boolean;
}

/** GET /api/chat/conversations/<id>/. `conversation` is null only in a local draft slot. */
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

/** Stable identity for "no messages yet", so the list does not re-render on a new []. */
const NO_MESSAGES: ChatMessage[] = [];

/** The optimistic copy of a message the person just sent. */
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

/**
 * Fold server messages into the list on screen.
 *
 * Two identities are honoured, in this order: a matching server id is the same row
 * (so a refetch racing the POST response updates it instead of duplicating it), and
 * a pending placeholder with the same role and text is the local copy of that row,
 * so it is replaced in place. Extra placeholders for the same text are dropped: a
 * retry of an unsent draft must not leave a trail of bubbles.
 */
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

/** Characters left before the backend's cap, negative when the draft is too long. */
export function remainingChars(draft: string): number {
  return CHAT_MAX_MESSAGE_CHARS - draft.trim().length;
}

/** How far past the cap the draft is; 0 when it still fits. */
export function overLimitChars(draft: string): number {
  return Math.max(0, draft.trim().length - CHAT_MAX_MESSAGE_CHARS);
}

/**
 * Send gate, mirroring `_clean_content`: empty after strip is not a message, and a
 * message past the cap is a 400. Blocking it here is kinder than letting the person
 * lose the text to an error they could have seen while typing.
 */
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
    // Null means "a chat nobody has sent in yet": there is nothing to load, and the
    // cache slot still holds the optimistic bubble so the turn appears immediately.
    enabled: conversationId !== null,
    staleTime: 60_000,
  });

  const mutation = useMutation({
    mutationFn: (input: SendMessageInput) =>
      api.post<PostMessageResponse>("/api/chat/messages/", input),
  });
  const { mutateAsync, reset: resetSend } = mutation;

  // A failure belongs to the conversation it happened on: selecting another row must
  // not leave the old alert hanging above fresh history.
  const lastId = useRef(conversationId);
  useEffect(() => {
    if (lastId.current !== conversationId) {
      lastId.current = conversationId;
      resetSend();
    }
  }, [conversationId, resetSend]);

  // Held in a ref so a parent callback recreated every render cannot rebuild `send`
  // and drop the in-flight closure with it.
  const readyRef = useRef(onConversationReady);
  const selectedCitiesRef = useRef(selectedCities);
  useEffect(() => {
    readyRef.current = onConversationReady;
    selectedCitiesRef.current = selectedCities;
  });

  /**
   * Post one turn. Resolves true when the server answered, so the composer only
   * clears the draft on success.
   */
  const send = useCallback(
    async (draft: string): Promise<boolean> => {
      const content = draft.trim();
      if (!content) {
        return false;
      }

      // A fresh chat has no id yet. If an earlier turn in this slot already got one,
      // continue that conversation instead of opening a second: the parent adopts the
      // id through an effect, so a send landing before that commit still belongs here.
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
        // Reconcile, never append blindly: data.messages carries the server's copy
        // of the message already on screen plus the assistant's answer.
        const snapshot: ConversationDetail = {
          conversation: data.conversation,
          messages: mergeMessages(previous?.messages ?? [], data.messages),
        };
        queryClient.setQueryData(key, snapshot);
        if (data.conversation.id !== targetId) {
          // The backend created the conversation for this first message; seeding its
          // slot keeps the history visible while the sidebar catches up.
          queryClient.setQueryData(conversationKey(data.conversation.id), snapshot);
          readyRef.current?.(data.conversation);
        }
        if (targetId !== conversationId) {
          // The draft slot is spent; leaving it filled would show stale history.
          queryClient.removeQueries({ queryKey: conversationKey(conversationId) });
        }
        // The turn moved the conversation to the top of the list and changed its
        // message_count, both of which the sidebar reads from the list query.
        void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
        return true;
      } catch {
        // The user's row is committed before the agent runs, so keeping the bubble on
        // screen is the truth: the person did send it. `failed` only changes the label,
        // and the draft stays in the composer for a retry.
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
    sendError: mutation.error ? errorMessage(mutation.error) : null,
    clearSendError: resetSend,
  };
}
