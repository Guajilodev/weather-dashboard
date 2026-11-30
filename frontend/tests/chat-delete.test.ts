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
