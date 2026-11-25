import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CONVERSATIONS_KEY,
  conversationKey,
  createConversationOptions,
  deleteConversationOptions,
  nextActiveId,
  type ChatConversation,
} from "../src/hooks/useConversations";
import { conversations, detailFixture } from "./fixtures";

/**
 * Deleting a conversation (S12's write half).
 *
 * Two failure modes are worth pinning. The first is a dead id on screen: if the panel
 * kept pointing at the row that was just removed, the history query would 404 and the
 * person would see an error instead of the next conversation. The second is cache
 * hygiene: a deleted conversation's turns must not stay readable under their old key,
 * while the list refresh must not disturb the conversation being read.
 */

// The node environment has no document, and api.ts reads the CSRF cookie from it: stubbing
// it here is what proves DELETE reuses request()'s token rule instead of skipping it.
beforeEach(() => {
  vi.stubGlobal("document", { cookie: "csrftoken=tok123" });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("nextActiveId", () => {
  const rows: ChatConversation[] = conversations();

  it("moves to the row below the one deleted", () => {
    expect(nextActiveId(rows, 3)).toBe(2);
    expect(nextActiveId(rows, 2)).toBe(1);
  });

  it("falls back to the previous row at the bottom of the list", () => {
    expect(nextActiveId(rows, 1)).toBe(2);
  });

  it("returns null when nothing is left, so the empty state shows", () => {
    expect(nextActiveId([rows[0]], 3)).toBeNull();
    expect(nextActiveId([], 3)).toBeNull();
  });

  it("returns null for a row it cannot find", () => {
    expect(nextActiveId(rows, 42)).toBeNull();
  });
});

describe("delete mutation", () => {
  it("drops the deleted history and refreshes the list", () => {
    const client = new QueryClient();
    const fixture = detailFixture();
    client.setQueryData(CONVERSATIONS_KEY, { results: conversations() });
    client.setQueryData(conversationKey(3), fixture);
    client.setQueryData(conversationKey(2), fixture);

    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));

    const options = deleteConversationOptions(client);    options.onSuccess(undefined, 3);

    expect(client.getQueryData(conversationKey(3))).toBeUndefined();
    expect(client.getQueryData(conversationKey(2))).toBeDefined();
    expect(client.getQueryState(CONVERSATIONS_KEY)?.isInvalidated).toBe(true);
    // A deleted conversation cannot be reopened from a stale cache entry.
    expect(client.getQueryState(conversationKey(3))).toBeUndefined();
  });

  it("issues the delete through api.del, so CSRF and the error envelope apply", async () => {
    const calls: Array<{ line: string; token: string | null }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({
          line: `${String(init?.method)} ${String(input)}`,
          token: (init?.headers as Headers).get("X-CSRFToken"),
        });
        return new Response(null, { status: 204 });
      }),
    );
    const options = deleteConversationOptions(new QueryClient());

    await expect(options.mutationFn(8)).resolves.toBeUndefined();
    expect(calls).toEqual([
      { line: "DELETE /api/chat/conversations/8/", token: "tok123" },
    ]);
  });
});

describe("create mutation", () => {
  it("refreshes the list without touching any history slot", () => {
    const client = new QueryClient();
    client.setQueryData(CONVERSATIONS_KEY, { results: [] });
    client.setQueryData(conversationKey(4), detailFixture());

    createConversationOptions(client).onSuccess(conversations()[0], undefined);

    expect(client.getQueryState(CONVERSATIONS_KEY)?.isInvalidated).toBe(true);
    expect(client.getQueryState(conversationKey(4))?.isInvalidated).toBe(false);
    expect(client.getQueryData(conversationKey(4))).toBeDefined();
  });
});
