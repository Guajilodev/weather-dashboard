import { METRIC_LABELS } from "../../lib/format";
import type { Metric } from "../../lib/types";
import type { ChatToolCall } from "../../hooks/useChat";

export interface ToolArgLine {
  label: string;
  value: string;
}

const ARG_LABELS: Record<string, string> = {
  city: "Ciudad",
  metric: "Métrica",
  aggregation: "Agregación",
  date_from: "Desde",
  date_to: "Hasta",
};

const AGGREGATION_LABELS: Record<string, string> = {
  avg: "promedio",
  min: "mínimo",
  max: "máximo",
};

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

export function toolResultValue(
  summary: Record<string, unknown> | null | undefined,
): number | null {
  const value = summary?.value;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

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

export function describeRowCount(count: number): string {
  if (!Number.isFinite(count) || count <= 0) {
    return "0 registros";
  }
  return `${count} ${count === 1 ? "registro" : "registros"}`;
}
