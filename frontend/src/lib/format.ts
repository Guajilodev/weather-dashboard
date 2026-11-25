import dayjs from "dayjs";

import type { Metric } from "./types";

/**
 * Display formatting. Copy is Rioplatense Spanish; the code stays English.
 * Timestamps go through dayjs so they follow the browser locale set in main.tsx.
 */

export const METRIC_LABELS: Record<Metric, string> = {
  temperature: "Temperatura",
  humidity: "Humedad",
  wind_speed: "Viento",
};

export const METRIC_UNITS: Record<Metric, string> = {
  temperature: "°C",
  humidity: "%",
  wind_speed: "m/s",
};

/** Decimals per metric: the API sends 2, the screen needs fewer. */
const METRIC_PRECISION: Record<Metric, number> = {
  temperature: 1,
  humidity: 0,
  wind_speed: 1,
};

export const DATE_PARAM_FORMAT = "YYYY-MM-DD";

/** City names carry accents ("Bogotá"); typed searches usually do not. */
export function foldAccents(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

/**
 * Locale-aware fixed-point number.
 *
 * `toFixed()` always emits a dot, which in a Spanish UI reads as a thousands
 * separator: "1.500" looks like fifteen hundred and "20.5" looks like twenty
 * thousand five hundred. The browser has the right rules already; use them
 * instead of hand-rolling a replace.
 */
export function formatNumber(
  value: number | null | undefined,
  precision: number,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return value.toLocaleString("es-AR", {
    minimumFractionDigits: precision,
    maximumFractionDigits: precision,
  });
}

export function formatMetric(value: number | null | undefined, metric: Metric): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return `${formatNumber(value, METRIC_PRECISION[metric])}${METRIC_UNITS[metric]}`;
}

export function formatDateTime(value: string | number): string {
  const moment = dayjs(value);
  return moment.isValid() ? moment.format("DD/MM/YYYY HH:mm:ss") : "—";
}

export function formatClock(value: string | number): string {
  const moment = dayjs(value);
  return moment.isValid() ? moment.format("HH:mm") : "—";
}

/** Age in seconds written the way a person says it. */
export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return "—";
  }
  const age = Math.max(0, Math.round(seconds));
  if (age < 60) {
    return `hace ${age} s`;
  }
  if (age < 3600) {
    return `hace ${Math.floor(age / 60)} min`;
  }
  return `hace ${formatNumber(age / 3600, 1)} h`;
}
