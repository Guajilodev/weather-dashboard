import { METRIC_LABELS } from "../../lib/format";
import type { Metric } from "../../lib/types";
import type { ChatToolCall } from "../../hooks/useChat";

/**
 * The tool disclosure (S13: "vista breve de qué tools se llamaron (sin secrets)",
 * S10: "devolver evidencia").
 *
 * `arguments` and `result_summary` are JSON assembled from what the model asked for
 * and what the tools read back, so this module reads a fixed allowlist of keys and
 * nothing else. Printing the object would print whatever a future tool puts in it,
 * and the run record is precisely the place a credential could turn up. The backend
 * already stores sanitised summaries (tools.ToolResult.to_summary); this is the
 * second half of the rule, on the side that faces the screen.
 */

export interface ToolArgLine {
  label: string;
  value: string;
}

/** The arguments assistant/tools.py declares, in the order the panel lists them. */
const ARG_LABELS: Record<string, string> = {
  city: "Ciudad",
  metric: "Métrica",
  aggregation: "Agregación",
  date_from: "Desde",
  date_to: "Hasta",
};

/** Enum values written out instead of shown as codes. */
const AGGREGATION_LABELS: Record<string, string> = {
  avg: "promedio",
  min: "mínimo",
  max: "máximo",
};

/**
 * Keys never rendered even if they appear, whatever the allowlist says. Belt and
 * braces next to the allowlist, and the reason a test pins them down.
 */
export const SENSITIVE_ARG_KEYS: readonly string[] = [
  "api_key",
  "apikey",
  "key",
  "token",
  "access_token",
  "secret",
  "password",
  "authorization",
  "headers",
  "cookies",
  "prompt",
  "messages",
  "system",
];

const SENSITIVE = new Set(SENSITIVE_ARG_KEYS);

function translate(key: string, value: string): string {
  if (key === "metric" && value in METRIC_LABELS) {
    return METRIC_LABELS[value as Metric];
  }
  if (key === "aggregation") {
    return AGGREGATION_LABELS[value] ?? value;
  }
  return value;
}

/**
 * Labelled argument lines for one call.
 *
 * Only primitives on the allowlist survive, so a nested object or an array is
 * dropped rather than serialised: the panel shows which city, metric and dates the
 * model asked for, which is the evidence a reader needs.
 */
export function describeToolArguments(
  args: Record<string, unknown> | null | undefined,
): ToolArgLine[] {
  if (!args || typeof args !== "object") {
    return [];
  }

  const lines: ToolArgLine[] = [];
  for (const [key, label] of Object.entries(ARG_LABELS)) {
    if (SENSITIVE.has(key)) {
      continue;
    }
    const value = args[key];
    if (typeof value !== "string" && typeof value !== "number") {
      continue;
    }
    const text = String(value).trim();
    if (!text) {
      continue;
    }
    lines.push({ label, value: translate(key, text) });
  }
  return lines;
}

/** The computed value of a run, if the tool produced one. Numbers only, never an object. */
export function toolResultValue(
  summary: Record<string, unknown> | null | undefined,
): number | null {
  const value = summary?.value;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** That value with its unit, e.g. `21,4 °C`. Arithmetics are the backend's (S9). */
export function formatToolValue(summary: ChatToolCall["result_summary"]): string | null {
  const value = toolResultValue(summary);
  if (value === null) {
    return null;
  }
  const rounded = value.toFixed(2);
  const trimmed = rounded.includes(".")
    ? rounded.replace(/0+$/, "").replace(/\.$/, "")
    : rounded;
  const unit = typeof summary?.unit === "string" ? ` ${summary.unit}` : "";
  return `${trimmed.replace(".", ",")}${unit}`;
}

/** Row count written with the right Spanish plural. */
export function describeRowCount(count: number): string {
  if (!Number.isFinite(count) || count <= 0) {
    return "0 filas";
  }
  return `${count} ${count === 1 ? "fila" : "filas"}`;
}
