import type { ChatRunStatus } from "../../hooks/useChat";

/**
 * Run status copy (S13: "indicador de estado del run").
 *
 * Every status gets its own sentence because the difference between them is the
 * point of persisting a run at all: `ok` means the answer is grounded in rows,
 * `no_data` means the agent refused to invent them, and `not_configured` means
 * nobody wired a key into the backend. One generic "error" chip would erase exactly
 * the behaviour S10 asks the UI to make visible.
 *
 * Names, never values. `not_configured` may say `LLM_API_KEY` — it is the name of a
 * setting — but no string here may look like a credential, and nothing here renders
 * anything the provider sent.
 */

export type RunTone = "ok" | "abstained" | "failed";

export interface RunStatusCopy {
  /** AntD Tag colour: green when it worked, amber when it is broken, neutral for a refusal. */
  color: "green" | "orange" | "default";
  tone: RunTone;
  label: string;
  /** What happened and what to do about it, shown in the tooltip and under the message. */
  hint: string;
}

/** Setting names this module is allowed to print. Values are never printed. */
export const CONFIG_HINT_KEYS = ["LLM_MODEL", "LLM_API_KEY"] as const;

export const RUN_STATUS_COPY: Record<ChatRunStatus, RunStatusCopy> = {
  ok: {
    color: "green",
    tone: "ok",
    label: "Respondió con datos",
    hint: "El agente terminó el run y apoyó la respuesta en filas de PostgreSQL. Desplegá las tools para ver los filtros y los conteos que usó.",
  },
  no_data: {
    color: "default",
    tone: "abstained",
    label: "Se abstuvo (sin datos)",
    hint: "No encontró filas suficientes para responder y prefirió abstenerse antes que inventar datos. Probá con otra ciudad o un rango de fechas más amplio.",
  },
  clarification: {
    color: "default",
    tone: "abstained",
    label: "Pidió aclaración",
    hint: "Faltaba un dato para resolver la consulta —normalmente la ciudad—, así que devolvió una pregunta en lugar de suponer.",
  },
  llm_error: {
    color: "orange",
    tone: "failed",
    label: "Error del modelo",
    hint: "LiteLLM no respondió (tiempo de espera agotado, cuota o proveedor caído). El historial quedó guardado: se puede reintentar el mensaje.",
  },
  tool_error: {
    color: "orange",
    tone: "failed",
    label: "Error de tool",
    hint: "Una tool falló al leer la base. El run quedó registrado con el error de la tool para poder auditarse sin tocar el proveedor.",
  },
  iteration_limit: {
    color: "orange",
    tone: "failed",
    label: "Límite de iteraciones",
    hint: "El loop del agente agotó sus turnos sin llegar a una respuesta. Reintenta con una consulta más concreta.",
  },
  not_configured: {
    color: "orange",
    tone: "failed",
    label: "Agente sin configurar",
    hint: "El backend no tiene LLM_MODEL ni LLM_API_KEY en su entorno: configurá ambas variables y reiniciá el servicio para habilitar al modelo.",
  },
};

/** A status a future backend adds must still render as something honest. */
const UNKNOWN: RunStatusCopy = {
  color: "orange",
  tone: "failed",
  label: "Estado desconocido",
  hint: "El backend informó un estado de run que esta interfaz no conoce. Revisa el registro de runs en la base de datos.",
};

/** The statuses where the assistant declined on purpose rather than failing. */
const ABSTENTION: readonly ChatRunStatus[] = ["no_data", "clarification"];

/** An `ok` run that never consulted a tool did not ground anything in rows. */
const OK_WITHOUT_TOOLS: RunStatusCopy = {
  color: "default",
  tone: "ok",
  label: "Respondió sin consultar datos",
  hint: "El run terminó sin llamar ninguna tool, así que la respuesta no está apoyada en filas de la base. Sirve para preguntas generales; para cifras del histórico pide una ciudad.",
};

export function runStatusCopy(
  status: ChatRunStatus,
  toolCallCount?: number,
): RunStatusCopy {
  // `ok` alone is not evidence: a green "respondió con datos" over an answer that
  // called no tool contradicts the tool list printed right below it. The caller
  // passes the count when it knows it; unknown stays on the optimistic label.
  if (status === "ok" && toolCallCount === 0) {
    return OK_WITHOUT_TOOLS;
  }
  return RUN_STATUS_COPY[status] ?? UNKNOWN;
}

export function isAbstention(status: ChatRunStatus): boolean {
  return ABSTENTION.includes(status);
}

/** Milliseconds written the way a person reads a duration. */
export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) {
    return "—";
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  return `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
}
