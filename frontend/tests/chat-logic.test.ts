import { describe, expect, it } from "vitest";

import {
  CHAT_MAX_MESSAGE_CHARS,
  isSendable,
  mergeMessages,
  overLimitChars,
  pendingUserMessage,
  remainingChars,
  type ChatMessage,
} from "../src/hooks/useChat";
import { CONVERSATIONS_KEY, conversationKey } from "../src/hooks/useConversations";
import { assistantTurn, detailFixture, userTurn } from "./fixtures";

/**
 * Optimistic append plus reconciliation, and the draft rules the composer shows.
 *
 * These are the two places the chat can lie to a reader: a message shown twice (or
 * dropped after a failure) misrepresents what was sent, and a counter that disagrees
 * with the backend's 2000-character cap loses the text to a 400. Both are asserted on
 * the public functions, against the wire shapes in ./fixtures.
 */

describe("reconciling a turn", () => {
  it("gives the optimistic copy no server id", () => {
    const pending = pendingUserMessage("  hola  ");
    expect(pending.id).toBeNull();
    expect(pending.role).toBe("user");
    expect(pending.content).toBe("hola");
    expect(pending.pending).toBe(true);
    expect(Number.isNaN(Date.parse(pending.created_at))).toBe(false);
  });

  it("replaces the placeholder instead of adding a second bubble", () => {
    const merged = mergeMessages(
      [pendingUserMessage("hola")],
      [userTurn("hola", 1), assistantTurn("hi", null, 2)],
    );
    expect(merged.map((message) => [message.id, message.role, message.pending ?? false])).toEqual([
      [1, "user", false],
      [2, "assistant", false],
    ]);
  });

  it("keeps one copy when the same server messages arrive twice", () => {
    const turn = [userTurn("hola", 1), assistantTurn("hi", null, 2)];
    const once = mergeMessages([], turn);
    expect(mergeMessages(once, turn)).toHaveLength(2);
  });

  it("preserves history and order when a turn is appended", () => {
    const merged = mergeMessages(
      [userTurn("a", 1), assistantTurn("b", null, 2)],
      [userTurn("c", 3), assistantTurn("d", null, 4)],
    );
    expect(merged.map((message) => message.id)).toEqual([1, 2, 3, 4]);
  });

  it("leaves one placeholder when a retried draft is confirmed", () => {
    const merged = mergeMessages(
      [pendingUserMessage("hola"), pendingUserMessage("hola")],
      [userTurn("hola", 9)],
    );
    expect(merged).toHaveLength(1);
    expect(merged[0].id).toBe(9);
  });

  it("keeps a failed message visible and clears its flag on retry", () => {
    const failed: ChatMessage = { ...pendingUserMessage("hola"), failed: true };
    const kept = mergeMessages([failed], []);
    expect(kept).toHaveLength(1);
    expect(kept[0].content).toBe("hola");
    expect(kept[0].failed).toBe(true);

    const retried = mergeMessages([failed], [pendingUserMessage("hola")]);
    expect(retried).toHaveLength(1);
    expect(retried[0].pending).toBe(true);
    expect(retried[0].failed).toBeUndefined();
  });

  it("updates a settled message in place when its run arrives", () => {
    const merged = mergeMessages(
      [userTurn("q", 1), assistantTurn("partial", null, 2)],
      [assistantTurn("final", { id: 7, status: "ok", model: "m", iterations: 1, latency_ms: 5, error: "", tool_calls: [] }, 2)],
    );
    expect(merged).toHaveLength(2);
    expect(merged[1].content).toBe("final");
    expect(merged[1].run?.id).toBe(7);
  });

  it("never mutates the arrays it is given", () => {
    const current = [userTurn("a", 1)];
    const incoming = [assistantTurn("b", null, 2)];
    mergeMessages(current, incoming);
    expect(current).toHaveLength(1);
    expect(incoming).toHaveLength(1);
  });

  it("reconciles a real conversation payload into two turns, not three", () => {
    const { messages } = detailFixture();
    const merged = mergeMessages([pendingUserMessage(messages[0].content)], messages);
    expect(merged.map((message) => message.id)).toEqual(messages.map((message) => message.id));
    // What a reload would return must match, so no duplicate appears after refetch.
    expect(mergeMessages(merged, messages).map((message) => message.id)).toEqual(
      messages.map((message) => message.id),
    );
  });
});

describe("draft rules against the 2000-character cap", () => {
  it("counts characters left on the stripped text", () => {
    expect(CHAT_MAX_MESSAGE_CHARS).toBe(2000);
    expect(remainingChars("")).toBe(2000);
    expect(remainingChars("hola")).toBe(1996);
    expect(remainingChars("x".repeat(2001))).toBe(-1);
  });

  it("measures how far past the cap a draft is", () => {
    expect(overLimitChars("x".repeat(2005))).toBe(5);
    expect(overLimitChars("hola")).toBe(0);
  });

  it("blocks sending while running, on empty drafts and past the cap", () => {
    expect(isSendable("hola", false)).toBe(true);
    expect(isSendable("   \n ", false)).toBe(false);
    expect(isSendable("", false)).toBe(false);
    expect(isSendable("hola", true)).toBe(false);
    expect(isSendable("x".repeat(CHAT_MAX_MESSAGE_CHARS), false)).toBe(true);
    expect(isSendable("x".repeat(CHAT_MAX_MESSAGE_CHARS + 1), false)).toBe(false);
  });
});

describe("cache keys", () => {
  it("namespaces chat apart from the dashboard", () => {
    expect(CONVERSATIONS_KEY[0]).toBe("chat");
    expect(conversationKey(3)).toEqual(["chat", "conversation", 3]);
    expect(conversationKey(3).join()).not.toBe(conversationKey(4).join());
  });

  it("keeps a history slot out of the list prefix", () => {
    // invalidateQueries matches by prefix: nesting the detail under the list key would
    // mark every open history stale each time the sidebar refreshes.
    expect(conversationKey(3).slice(0, CONVERSATIONS_KEY.length)).not.toEqual(CONVERSATIONS_KEY);
  });
});
