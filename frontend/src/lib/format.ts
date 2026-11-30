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

const METRIC_PRECISION: Record<Metric, number> = {
  temperature: 1,
  humidity: 0,
  wind_speed: 1,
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
