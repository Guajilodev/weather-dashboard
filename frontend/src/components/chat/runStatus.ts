import type { ChatRunStatus } from "../../hooks/useChat";

export type RunTone = "ok" | "abstained" | "failed";

export interface RunStatusCopy {
  color: "green" | "orange" | "default";
  tone: RunTone;
  label: string;
  hint: string;
}

export const CONFIG_HINT_KEYS = ["LLM_MODEL", "LLM_API_KEY"] as const;

export const RUN_STATUS_COPY: Record<ChatRunStatus, RunStatusCopy> = {
  ok: {
    color: "green",
    tone: "ok",
    label: "Con datos",
    hint: "Respuesta respaldada por datos reales.",
  },
  no_data: {
    color: "default",
    tone: "abstained",
    label: "Sin datos",
    hint: "No hay registros suficientes. Prueba con otra ciudad o rango de fechas.",
  },
  clarification: {
    color: "default",
    tone: "abstained",
    label: "Falta información",
    hint: "Se necesita un dato adicional para responder (por ejemplo, la ciudad).",
  },
  llm_error: {
    color: "orange",
    tone: "failed",
    label: "Error del asistente",
    hint: "El servicio no respondió a tiempo. Intenta de nuevo.",
  },
  tool_error: {
    color: "orange",
    tone: "failed",
    label: "Error al consultar",
    hint: "No se pudieron obtener los datos en este momento. Intenta de nuevo.",
  },
  iteration_limit: {
    color: "orange",
    tone: "failed",
    label: "Consulta incompleta",
    hint: "No se pudo completar la consulta. Intenta con una pregunta más específica.",
  },
  not_configured: {
    color: "orange",
    tone: "failed",
    label: "Sin configurar",
    hint: "Falta configurar LLM_MODEL y LLM_API_KEY en el servidor.",
  },
};

const UNKNOWN: RunStatusCopy = {
  color: "orange",
  tone: "failed",
  label: "Estado desconocido",
  hint: "No se pudo determinar el estado de la respuesta.",
};

const ABSTENTION: readonly ChatRunStatus[] = ["no_data", "clarification"];

const OK_WITHOUT_TOOLS: RunStatusCopy = {
  color: "default",
  tone: "ok",
  label: "Respuesta general",
  hint: "Respuesta sin consulta de datos. Indica una ciudad para obtener cifras.",
};

export function runStatusCopy(
  status: ChatRunStatus,
  toolCallCount?: number,
): RunStatusCopy {
  if (status === "ok" && toolCallCount === 0) {
    return OK_WITHOUT_TOOLS;
  }
  return RUN_STATUS_COPY[status] ?? UNKNOWN;
}

export function isAbstention(status: ChatRunStatus): boolean {
  return ABSTENTION.includes(status);
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) {
    return "—";
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  return `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
}
