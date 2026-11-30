import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";

export interface ChatConversation {
  id: number;
  title: string;
  updated_at: string;
  message_count: number;
}

interface ConversationListResponse {
  results: ChatConversation[];
}

export interface ConversationMutation<TData, TVariables> {
  mutationFn: (variables: TVariables) => Promise<TData>;
  onSuccess: (data: TData, variables: TVariables) => void;
}

export const CONVERSATIONS_KEY = ["chat", "conversations"] as const;

export function conversationKey(id: number | null) {
  return ["chat", "conversation", id] as const;
}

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

export function deleteConversationOptions(queryClient: QueryClient): ConversationMutation<void, number> {
  return {
    mutationFn: (id: number) => api.del<void>(`/api/chat/conversations/${id}/`),
    onSuccess: (_data, id) => {
      queryClient.removeQueries({ queryKey: conversationKey(id) });
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    },
  };
}

export function useDeleteConversation() {
  return useMutation(deleteConversationOptions(useQueryClient()));
}
