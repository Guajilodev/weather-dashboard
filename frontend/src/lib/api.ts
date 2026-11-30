/**
 * Single HTTP entry point for the client.
 *
 * Design notes
 * ------------
 * - Every URL is relative. Inside Docker nginx proxies /api and /ws to the
 *   backend; under `pnpm dev` Vite does the same. There is no API base URL to
 *   configure, so nothing breaks when the origin changes between dev, compose
 *   and a deployed host.
 * - The backend answers every failure with {error: {status, detail}}. That shape
 *   is normalised into ApiError here, so components have exactly one error path.
 * - Mutating requests carry Django's CSRF token, read from the cookie the backend
 *   sets on GET /api/csrf/.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function readCookie(name: string): string | null {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const entry = part.trim();
    if (entry.startsWith(prefix)) {
      return decodeURIComponent(entry.slice(prefix.length));
    }
  }
  return null;
}

/**
 * Turn whatever the backend said into one readable sentence.
 *
 * The detail arrives in three shapes and only one of them renders itself:
 * a string (most errors), an array of strings (DRF validation messages such as
 * "from debe tener formato AAAA-MM-DD"), or a field->messages map. Passing the
 * raw value to a component would print "[object Object]" or nothing at all, so
 * validation messages would never reach the person who typed the bad input.
 */
function describeDetail(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail)) {
    const messages = detail.filter((item): item is string => typeof item === "string");
    if (messages.length) {
      return messages.join(" ");
    }
  }
  if (detail && typeof detail === "object") {
    const messages = Object.values(detail as Record<string, unknown>).flatMap((value) =>
      Array.isArray(value)
        ? value.filter((item): item is string => typeof item === "string")
        : typeof value === "string"
          ? [value]
          : [],
    );
    if (messages.length) {
      return messages.join(" ");
    }
  }
  return `La operación falló (HTTP ${status}).`;
}

let csrfReady: Promise<void> | null = null;

async function ensureCsrfToken(): Promise<void> {
  if (readCookie("csrftoken")) {
    return;
  }
  csrfReady ??= fetch("/api/csrf/", { credentials: "same-origin" }).then(() => undefined);
  await csrfReady;
  csrfReady = null;
}

function buildQuery(params?: Record<string, unknown>): string {
  if (!params) {
    return "";
  }
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (method !== "GET" && method !== "HEAD") {
    await ensureCsrfToken();
    const token = readCookie("csrftoken");
    if (token) {
      headers.set("X-CSRFToken", token);
    }
    if (init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      method,
      headers,
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "No se pudo contactar al servidor. Revisa tu conexión.", null);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await response.json().catch(() => null) : await response.text();

  if (!response.ok) {
    const envelope = payload as { error?: { detail?: unknown } } | null;
    const detail = envelope?.error?.detail ?? payload;
    throw new ApiError(response.status, describeDetail(detail, response.status), detail);
  }

  return payload as T;
}

export const api = {
  get: <T>(path: string, params?: Record<string, unknown>) =>
    request<T>(`${path}${buildQuery(params)}`),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: "POST",
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  /**
   * DELETE is a thin wrapper, not a second door: routing it through request() is what
   * makes it carry the CSRF token like POST does and turn the backend's failure envelope
   * into ApiError, instead of leaving those rules to be repeated at each call site. The
   * chat sidebar needs it because assistant/views.ConversationDetailView.delete answers
   * 204 and nothing else deletes.
   */
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};
