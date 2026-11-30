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

function describeDetail(detail: unknown): string {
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
  return "No se pudo completar la operación.";
}

let csrfReady: Promise<void> | null = null;

async function ensureCsrfToken(): Promise<void> {
  if (readCookie("wd_csrf")) {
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
    const token = readCookie("wd_csrf");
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
    throw new ApiError(response.status, describeDetail(detail), detail);
  }

  return payload as T;
}

export interface SseEvent {
  event: string;
  data: unknown;
}

export async function streamPost(
  path: string,
  body: unknown,
  onEvent: (event: SseEvent) => void,
): Promise<void> {
  await ensureCsrfToken();
  const headers = new Headers({ "Content-Type": "application/json" });
  const token = readCookie("wd_csrf");
  if (token) {
    headers.set("X-CSRFToken", token);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "No se pudo contactar al servidor. Revisa tu conexión.", null);
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    const payload = contentType.includes("application/json")
      ? await response.json().catch(() => null)
      : await response.text().catch(() => null);
    const envelope = payload as { error?: { detail?: unknown } } | null;
    const detail = envelope?.error?.detail ?? payload;
    throw new ApiError(response.status, describeDetail(detail), detail);
  }

  if (!response.body) {
    throw new ApiError(0, "El navegador no recibió stream del servidor.", null);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatchBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) {
      return;
    }
    const raw = dataLines.join("\n");
    let parsed: unknown = raw;
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = raw;
    }
    onEvent({ event: eventName, data: parsed });
  };

  while (true) {
    const { done, value } = await reader.read();
    if (value) {
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        if (block.trim()) {
          dispatchBlock(block);
        }
      }
    }
    if (done) {
      break;
    }
  }
  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}

export const api = {
  get: <T>(path: string, params?: Record<string, unknown>) =>
    request<T>(`${path}${buildQuery(params)}`),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: "POST",
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};
