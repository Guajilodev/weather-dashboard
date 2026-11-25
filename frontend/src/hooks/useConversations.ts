import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";

/**
 * The conversation sidebar (S12: history that survives a reload).
 *
 * The list is all the panel needs to restore a session: the backend orders it by
 * `-updated_at`, so opening the first row on mount is what "get back to where you
 * were" means here. Nothing about which conversation is open is stored in the
 * browser; the list is the authority and a reload reads it again.
 *
 * These keys live next to the hooks because lib/queryKeys.ts sits outside the chat
 * slice. The leading "chat" segment keeps them apart from the dashboard's keys, which
 * the WebSocket hook also writes to.
 */

export interface ChatConversation {
  id: number;
  /** Derived by the backend from the first user message; empty until then. */
  title: string;
  updated_at: string;
  /** Rows stored for it: annotated by the list query, counted per row when fresh. */
  message_count: number;
}

interface ConversationListResponse {
  results: ChatConversation[];
}

/**
 * The cache rules of a conversation write, kept apart from the hook so they can be
 * asserted in a node environment. `useMutation` would need a rendered component and a
 * dispatcher; these are plain functions of (queryClient) and hold the invariants that
 * matter: the list is refreshed, and a deleted conversation's turns stop being readable.
 */
export interface ConversationMutation<TData, TVariables> {
  mutationFn: (variables: TVariables) => Promise<TData>;
  onSuccess: (data: TData, variables: TVariables) => void;
}

export const CONVERSATIONS_KEY = ["chat", "conversations"] as const;

/**
 * One conversation's history — also the slot an optimistic send writes to.
 *
 * Sibling of the list key, never a child of it: `invalidateQueries` matches by prefix,
 * so nesting this under ["chat", "conversations"] would mark every open history stale
 * each time the sidebar refreshes and pull an in-flight bubble out from under the
 * person. Tests in ../../tests/chat-logic.test.ts pin that.
 */
export function conversationKey(id: number | null) {
  return ["chat", "conversation", id] as const;
}

/**
 * Which conversation to show after one is deleted: the row that takes its place in the
 * newest-first list, or the previous one at the bottom, or null for the empty state.
 * The list passed in still contains the deleted row — that is what gives its position.
 */
export function nextActiveId(
  conversations: readonly ChatConversation[],
  removingId: number,
): number | null {
  const index = conversations.findIndex((conversation) => conversation.id === removingId);
  if (index < 0) {
    return null;
  }
  const neighbour = conversations[index + 1] ?? conversations[index - 1];
  return neighbour ? neighbour.id : null;
}

export function useConversations() {
  return useQuery({
    queryKey: CONVERSATIONS_KEY,
    queryFn: () => api.get<ConversationListResponse>("/api/chat/conversations/"),
  });
}

/**
 * Start an empty conversation. The body is deliberately ignored by the backend: a
 * title comes from the first message, so nothing is sent here to name it.
 */
export function createConversationOptions(queryClient: QueryClient): ConversationMutation<ChatConversation, void> {
  return {
    mutationFn: () => api.post<ChatConversation>("/api/chat/conversations/"),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    },
  };
}

export function useCreateConversation() {
  return useMutation(createConversationOptions(useQueryClient()));
}

/**
 * Delete one conversation: 204 with no body, and the rows under it (messages, runs,
 * tool calls) go by CASCADE on the backend.
 */
export function deleteConversationOptions(queryClient: QueryClient): ConversationMutation<void, number> {
  return {
    mutationFn: (id: number) => api.del<void>(`/api/chat/conversations/${id}/`),
    onSuccess: (_data, id) => {
      // Dropping the slot is the point: an open conversation that no longer exists
      // would otherwise keep showing cached turns until a remount.
      queryClient.removeQueries({ queryKey: conversationKey(id) });
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    },
  };
}

export function useDeleteConversation() {
  return useMutation(deleteConversationOptions(useQueryClient()));
}
