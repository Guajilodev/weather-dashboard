import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { App as AntApp, ConfigProvider } from "antd";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import ChatPanel from "../src/components/ChatPanel";
import ChatComposer from "../src/components/chat/ChatComposer";
import ConversationList from "../src/components/chat/ConversationList";
import MessageBubble from "../src/components/chat/MessageBubble";
import RunChip from "../src/components/chat/RunChip";
import { RUN_STATUS_COPY, runStatusCopy } from "../src/components/chat/runStatus";
import { CONVERSATIONS_KEY, conversationKey } from "../src/hooks/useConversations";
import { formatClock } from "../src/lib/format";
import {
  assistantTurn,
  conversations,
  detailFixture,
  run,
  toolCall,
  userTurn,
} from "./fixtures";

/**
 * What actually reaches the DOM (S13).
 *
 * There is no browser in this environment, so the check is react-dom/server: it proves
 * the components render, in what order, and with which words, and it caught the two
 * markup bugs this suite now pins — a collapsed tool panel that dropped its evidence
 * from the DOM, and suggestion buttons that would have clipped a long prompt at 360px.
 * It cannot prove layout or interaction, and does not claim to.
 */

const html = (node: ReturnType<typeof h>) => renderToStaticMarkup(node);
const text = (node: ReturnType<typeof h>) =>
  html(node)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

/** One tool call, so an `ok` run is genuinely grounded in rows. */
const groundedTool = {
  name: "calcular_estadistica",
  arguments: { city: "Madrid", metric: "temperature" },
  result_summary: { row_count: 3, value: 20 },
  result_count: 3,
  error: "",
  latency_ms: 12,
};

describe("run indicator in the message", () => {
  it("prints every status label, and explains anything that is not ok", () => {
    for (const status of Object.keys(RUN_STATUS_COPY)) {
      const copy = runStatusCopy(status as keyof typeof RUN_STATUS_COPY);
      const body = text(
        h(MessageBubble, {
          message: assistantTurn(
            "Mensaje del asistente",
            run(status as never, status === "ok" ? { tool_calls: [groundedTool] } : {}),
            6,
          ),
        }),
      );
      expect(body, status).toContain(copy.label);
      expect(body, status).toContain("gemini/gemini-2.0-flash");
      expect(body, status).toContain("1,4 s");
      // A green chip needs no essay under every answer; a refusal or a failure does,
      // otherwise S10's abstention reads as a normal reply.
      if (status === "ok") {
        expect(body, status).not.toContain(copy.hint);
      } else {
        expect(body, status).toContain(copy.hint);
      }
    }
  });

  it("greens ok and ambers a broken run", () => {
    expect(
      html(h(MessageBubble, { message: assistantTurn("x", run("ok", { tool_calls: [groundedTool] })) })),
    ).toMatch(/ant-tag-green/);
    expect(
      html(h(MessageBubble, { message: assistantTurn("x", run("not_configured")) })),
    ).toMatch(/ant-tag-orange/);
  });

  it("does not claim data when the run called no tool", () => {
    const body = text(h(MessageBubble, { message: assistantTurn("2 + 2 son 4.", run("ok", { tool_calls: [] })) }));
    // A green "respondió con datos" above "no llamó ninguna tool" contradicts
    // itself; the chip has to follow the evidence, not the status code.
    expect(body).toContain("Respondió sin consultar datos");
    expect(body).not.toContain("Respondió con datos");
    expect(html(h(MessageBubble, { message: assistantTurn("x", run("ok", { tool_calls: [] })) }))).not.toMatch(
      /ant-tag-green/,
    );
  });

  it("shows the actionable hint and the error code for not_configured", () => {
    const message = detailFixture().messages[1];
    const body = text(h(MessageBubble, { message }));
    expect(body).toContain("Agente sin configurar");
    expect(body).toContain("LLM_MODEL");
    expect(body).toContain("LLM_API_KEY");
    expect(body).toContain("missing_api_key");
    expect(body).not.toMatch(/LLM_API_KEY=/);
    expect(body).toContain(message.content);
  });

  it("says so when a run called no tools", () => {
    const body = text(h(MessageBubble, { message: detailFixture().messages[1] }));
    expect(body).toContain("Este run no llamó ninguna tool.");
    expect(body).not.toContain("herramientas");
  });

  it("labels an abstention instead of leaving it implicit", () => {
    expect(text(h(MessageBubble, { message: assistantTurn("No tengo datos", run("no_data")) }))).toContain(
      "Se abstuvo (sin datos)",
    );
    expect(text(h(MessageBubble, { message: assistantTurn("¿Qué ciudad?", run("clarification")) }))).toContain(
      "Pidió aclaración",
    );
  });

  it("shows Pensando before any run exists", () => {
    expect(text(h(RunChip, { running: true, status: null }))).toContain("Pensando…");
    expect(text(h(RunChip, { running: false, status: null }))).toBe("");
  });
});

describe("tool disclosure", () => {
  it("lists name, arguments, counts, latency and the computed value", () => {
    const body = text(
      h(MessageBubble, {
        message: assistantTurn("El promedio fue 21,4 °C", run("ok", {
          iterations: 3,
          tool_calls: [
            toolCall(),
            toolCall({
              name: "calcular_estadistica",
              arguments: { city: "Madrid", metric: "temperature", aggregation: "avg" },
              result_summary: { value: 21.4333, unit: "°C", row_count: 288 },
              result_count: 288,
              latency_ms: 12,
            }),
          ],
        })),
      }),
    );
    expect(body).toContain("2 herramientas");
    expect(body).toContain("consultar_clima");
    expect(body).toContain("calcular_estadistica");
    expect(body).toContain("Ciudad: Madrid");
    expect(body).toContain("Métrica: Temperatura");
    expect(body).toContain("Agregación: promedio");
    expect(body).toContain("Desde: 2026-11-24");
    expect(body).toContain("288 filas");
    expect(body).toContain("Valor calculado: 21,43 °C");
    expect(body).toContain("40 ms");
    expect(body).toContain("12 ms");
  });

  it("keeps credential-shaped arguments out of the markup", () => {
    const body = text(
      h(MessageBubble, {
        message: assistantTurn("x", run("tool_error", {
          tool_calls: [
            toolCall({
              arguments: {
                city: "Lima",
                api_key: "sk-SUPERSECRET",
                headers: { Authorization: "Bearer t0ken" },
              },
              result_summary: { row_count: 0, filters: { city: "Lima" } },
              result_count: 0,
              error: "missing_city",
              latency_ms: 3,
            }),
          ],
        })),
      }),
    );
    expect(body).not.toContain("SUPERSECRET");
    expect(body).not.toContain("t0ken");
    expect(body).toContain("Ciudad: Lima");
    expect(body).toContain("missing_city");
    expect(body).toContain("0 filas");
  });
});

describe("message placement", () => {
  it("separates the two authors and carries the stored time", () => {
    const userRow = html(h(MessageBubble, { message: userTurn("probando csrf", 5) }));
    const assistantRow = html(h(MessageBubble, { message: detailFixture().messages[1] }));
    expect(userRow).toContain("chat-row-user");
    expect(assistantRow).toContain("chat-row-assistant");
    expect(userRow).toContain("Vos");
    expect(text(h(MessageBubble, { message: detailFixture().messages[1] }))).toContain("Asistente");
    expect(userRow).toContain(formatClock("2026-11-25T14:11:44.176772Z"));
  });

  it("marks an unsent message as failed rather than stuck", () => {
    const body = text(
      h(MessageBubble, {
        message: { ...userTurn("hola", null), pending: true, failed: true },
      }),
    );
    expect(body).toContain("No se pudo enviar");
  });

  it("escapes model output as text (S6)", () => {
    const body = html(
      h(MessageBubble, { message: assistantTurn("<img src=x onerror=alert(1)>", null) }),
    );
    expect(body).not.toContain("<img");
    expect(body).toContain("&lt;img");
  });
});

describe("composer", () => {
  it("counts characters left and refuses an oversized draft", () => {
    expect(
      text(h(ChatComposer, { value: "hola", onChange: () => {}, onSubmit: () => {}, running: false })),
    ).toContain("1996 caracteres restantes de 2000");
    expect(
      text(
        h(ChatComposer, {
          value: "x".repeat(2005),
          onChange: () => {},
          onSubmit: () => {},
          running: false,
        }),
      ),
    ).toContain("Excedes el límite por 5 caracteres");
  });

  it("disables input and send while a run is in flight", () => {
    const body = html(
      h(ChatComposer, { value: "hola", onChange: () => {}, onSubmit: () => {}, running: true }),
    );
    expect(body).toMatch(/textarea[^>]*disabled/);
    expect(body).toMatch(/ant-btn-loading/);
  });
});

describe("conversation list", () => {
  const base = {
    conversations: conversations(),
    activeId: 3,
    loading: false,
    error: null,
    creating: false,
    deletingId: null,
    runningId: null,
    onSelect: () => {},
    onNew: () => {},
    onDelete: () => {},
    onRetry: () => {},
  };

  it("highlights exactly the active row and shows counts", () => {
    const body = html(h(ConversationList, base));
    expect((body.match(/chat-item-active/g) ?? []).length).toBe(1);
    expect(text(h(ConversationList, base))).toContain("Conversaciones · 3");
    expect(text(h(ConversationList, base))).toContain("Temperatura promedio Madrid");
    expect(text(h(ConversationList, base))).toContain("Sin título");
    expect(text(h(ConversationList, base))).toContain("2 mensajes");
    expect(text(h(ConversationList, base))).toContain("4 mensajes");
  });

  it("offers one delete action per row", () => {
    const body = html(h(ConversationList, base));
    for (const id of [1, 2, 3]) {
      expect(body, `row ${id}`).toContain(`Borrar conversación ${id}`);
    }
  });

  it("disables delete only for the conversation whose run is in flight", () => {
    const body = html(h(ConversationList, { ...base, runningId: 3 }));
    const disabled = [...body.matchAll(/<button[^>]*disabled[^>]*>/g)].join();
    expect(disabled).toContain("Borrar conversación 3");
    expect(disabled).not.toContain("Borrar conversación 2");
  });

  it("shows the row being deleted as loading", () => {
    expect(html(h(ConversationList, { ...base, deletingId: 2 }))).toMatch(
      /Borrar conversación 2[\s\S]{0,400}anticon-loading/,
    );
  });

  it("reports a failed list instead of showing nothing", () => {
    const body = text(
      h(ConversationList, { ...base, conversations: [], error: "No se pudo contactar al servidor. Revisa tu conexión." }),
    );
    expect(body).toContain("No se pudo cargar el historial de chats");
    expect(body).toContain("Revisa tu conexión");
  });
});

describe("panel", () => {
  const render = (client: QueryClient) =>
    text(h(QueryClientProvider, { client }, h(ConfigProvider, null, h(AntApp, null, h(ChatPanel, {})))));

  it("mounts, offers a new chat and suggests questions the data can answer", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(CONVERSATIONS_KEY, { results: conversations() });
    const body = render(client);

    expect(body).toContain("Asistente del clima");
    expect(body).toContain("Nuevo chat");
    expect(body).toContain("Conversaciones · 3");
    expect(body).toContain("¿Cuál fue la temperatura promedio en Madrid en las últimas 24 horas?");
    expect(body).toContain("Muéstrame los últimos 5 registros de Lima");
    expect(body).toContain("¿Cómo estuvo el clima en Atlantis?");
    expect(body).toContain("abstenerse en lugar de inventar");
    expect(body).toContain("2000 caracteres restantes");
  });

  it("shows the history held in the cache, which is what a reload reads back", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(CONVERSATIONS_KEY, { results: conversations() });
    // The panel opens without an id (adoption runs in an effect), so this is the slot it
    // reads: the same one GET /api/chat/conversations/<id>/ fills after a reload.
    client.setQueryData(conversationKey(null), detailFixture());
    const body = render(client);

    expect(body).toContain("El asistente todavía no está configurado");
    expect(body).toContain("Agente sin configurar");
    // The empty state (suggestions) gives way to the stored turns. The question text
    // itself appears in both, so the prompt is asserted on its bubble, not on the panel.
    expect(body).not.toContain("Preguntá por el clima que está guardado en la base");
    expect(body).toContain("Vos");
  });

  it("keeps the composer reachable and the list collapsible at the same time", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(CONVERSATIONS_KEY, { results: conversations() });
    const body = html(h(QueryClientProvider, { client }, h(ConfigProvider, null, h(AntApp, null, h(ChatPanel, {})))));
    expect(body).toContain("chat-layout");
    expect(body).toContain("chat-sidebar");
    expect(body).toContain("chat-main");
    expect(body).toContain("ant-collapse");
    expect(body.indexOf("textarea")).toBeLessThan(body.length);
  });
});
