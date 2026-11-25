import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The single HTTP entry point.
 *
 * Every component depends on this file, so two things are pinned here: the verbs it
 * offers (the chat needs a DELETE that goes through the same rules as POST, and nothing
 * may quietly add a fourth door), and the behaviour that already existed before the chat
 * slice — method, credentials, query building, and the {error: {status, detail}} →
 * ApiError mapping that errors.ts turns into copy.
 */

const CSRF_COOKIE = "csrftoken=tok123";

type FetchCall = { input: string; init: RequestInit };

let calls: FetchCall[] = [];

function stubFetch(response: () => Response) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ input: String(input), init: init ?? {} });
      return response();
    }),
  );
}

function jsonResponse(body: unknown, status: number) {
  return () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
}

beforeEach(() => {
  vi.stubGlobal("document", { cookie: CSRF_COOKIE });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("api surface", () => {
  it("offers exactly get, post and del", async () => {
    // `del` was added for DELETE /api/chat/conversations/<id>/: a fourth verb is a
    // deliberate widening of the door, so it is asserted rather than assumed.
    const { api } = await import("../src/lib/api");
    expect(Object.keys(api).sort()).toEqual(["del", "get", "post"]);
  });

  it("GET stays a safe request: no token header, no body, params encoded", async () => {
    stubFetch(jsonResponse({ results: [] }, 200));
    const { api } = await import("../src/lib/api");
    await api.get("/api/chat/conversations/", { page: 2, city: "", from: null });

    expect(calls).toHaveLength(1);
    expect(calls[0].input).toBe("/api/chat/conversations/?page=2");
    expect(calls[0].init.method).toBe("GET");
    expect(calls[0].init.credentials).toBe("same-origin");
    expect(calls[0].init.body).toBeUndefined();
  });

  it("POST carries the CSRF token (existing behaviour, unchanged by del)", async () => {
    stubFetch(jsonResponse({ ok: true }, 201));
    const { api } = await import("../src/lib/api");
    await api.post("/api/chat/messages/", { content: "hola" });

    const headers = calls[0].init.headers as Headers;
    expect(calls[0].init.method).toBe("POST");
    expect(headers.get("X-CSRFToken")).toBe("tok123");
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("DELETE goes through the same request(): method, token, credentials", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    const { api } = await import("../src/lib/api");
    await expect(api.del<void>("/api/chat/conversations/9/")).resolves.toBeUndefined();

    expect(calls[0].input).toBe("/api/chat/conversations/9/");
    expect(calls[0].init.method).toBe("DELETE");
    expect(calls[0].init.credentials).toBe("same-origin");
    expect((calls[0].init.headers as Headers).get("X-CSRFToken")).toBe("tok123");
  });

  it("DELETE turns the error envelope into ApiError with readable copy", async () => {
    // The shape the running stack answers for a missing conversation: detail nested
    // twice, the third form api.ts flattens.
    stubFetch(
      jsonResponse(
        { error: { status: 404, detail: { detail: "No existe la conversación 999." } } },
        404,
      ),
    );
    const { api, ApiError } = await import("../src/lib/api");
    const { errorMessage } = await import("../src/lib/errors");

    const error = await api.del("/api/chat/conversations/999/").then(
      () => null,
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiError);
    expect((error as InstanceType<typeof ApiError>).status).toBe(404);
    expect(errorMessage(error)).toBe("No existe la conversación 999.");
  });

  it("a 403 CSRF refusal reaches the UI as one sentence", async () => {
    stubFetch(
      jsonResponse(
        {
          error: {
            status: 403,
            detail:
              "Falta el token CSRF o no es válido. Recargá la página e intentá de nuevo.",
          },
        },
        403,
      ),
    );
    const { api } = await import("../src/lib/api");
    const { errorMessage } = await import("../src/lib/errors");

    const error = await api.post("/api/chat/messages/", { content: "prueba" }).then(
      () => null,
      (caught: { status: number }) => caught,
    );

    expect(error?.status).toBe(403);
    expect(errorMessage(error)).toMatch(/token CSRF/);
  });

  it("a transport failure is reported as a connection problem, not a crash", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    const { api } = await import("../src/lib/api");
    const { errorMessage } = await import("../src/lib/errors");

    const error = await api.del("/api/chat/conversations/1/").then(
      () => null,
      (caught: { status: number }) => caught,
    );

    expect(error?.status).toBe(0);
    expect(errorMessage(error)).toMatch(/Revisá tu conexión/);
  });
});
