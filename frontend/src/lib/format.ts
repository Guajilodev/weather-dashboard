import dayjs from "dayjs";

import type { Metric } from "./types";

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

/**
 * Every numeric field the dashboard renders. `Metric` is what the series and the
 * forecast carry; `feels_like` and `pressure` only exist on stored observations and
 * snapshots, so the chart selectors keep using `Metric`.
 */
export type ValueField = Metric | "feels_like" | "pressure";

export const FIELD_UNITS: Record<ValueField, string> = {
  temperature: "°C",
  humidity: "%",
  wind_speed: "m/s",
  feels_like: "°C",
  pressure: "hPa",
};

const FIELD_PRECISION: Record<ValueField, number> = {
  temperature: 1,
  humidity: 0,
  wind_speed: 1,
  feels_like: 1,
  pressure: 0,
};

export const DATE_PARAM_FORMAT = "YYYY-MM-DD";

export function foldAccents(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

export function formatNumber(
  value: number | null | undefined,
  precision: number,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return value.toLocaleString("es-ES", {
    minimumFractionDigits: precision,
    maximumFractionDigits: precision,
  });
}

export function formatMetric(value: number | null | undefined, field: ValueField): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return `${formatNumber(value, FIELD_PRECISION[field])}${FIELD_UNITS[field]}`;
}

/** Short provider condition label, or an em dash when the payload has none. */
export function formatCondition(value: string | null | undefined): string {
  return value && value.trim() ? value : "—";
}

/**
 * Renders a span of time the way the dashboard reads it: seconds only below a
 * minute, then minutes, then hours. 480 is `8 min`, never `480 s`.
 */
export function formatInterval(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
    return "—";
  }
  const value = Math.max(0, Math.round(seconds));
  if (value < 60) {
    return `${value} s`;
  }
  if (value < 3600) {
    return `${formatNumber(value / 60, value % 60 === 0 ? 0 : 1)} min`;
  }
  return `${formatNumber(value / 3600, value % 3600 === 0 ? 0 : 1)} h`;
}

/** 0-100 probability as a whole percentage. */
export function formatProbability(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return `${Math.round(Math.min(100, Math.max(0, value)))}%`;
}

export function formatDateTime(value: string | number): string {
  const moment = dayjs(value);
  return moment.isValid() ? moment.format("DD/MM/YYYY HH:mm:ss") : "—";
}

export function formatClock(value: string | number): string {
  const moment = dayjs(value);
  return moment.isValid() ? moment.format("HH:mm") : "—";
}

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
