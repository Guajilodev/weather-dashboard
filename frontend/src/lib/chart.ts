import { foldAccents, formatInterval, formatMetric, formatProbability } from "./format";
import type { DashboardCity, Metric, SeriesPoint } from "./types";

export type ChartView = "bars" | "evolution" | "forecast";

export const CHART_VIEWS: ReadonlyArray<{ value: ChartView; label: string }> = [
  { value: "bars", label: "Barras" },
  { value: "evolution", label: "Evolución" },
  { value: "forecast", label: "Pronóstico" },
];

/** A sparse series gets visible dots; a dense one would only turn into noise. */
export const DOTS_POINT_LIMIT = 12;

/**
 * Default gap threshold (90 min) before breaking an evolution line: bridges
 * hourly provider estimates without false breaks from denser cities, while
 * still splitting across real outages.
 */
export const DEFAULT_EVOLUTION_MAX_GAP_MS = 90 * 60_000;

export function evolutionMaxGapMs(bucketSeconds?: number | null): number {
  if (bucketSeconds && bucketSeconds > 0) {
    return Math.max(DEFAULT_EVOLUTION_MAX_GAP_MS, bucketSeconds * 2 * 1000);
  }
  return DEFAULT_EVOLUTION_MAX_GAP_MS;
}

/**
 * One row per x position. A city that has no value in a row holds an explicit
 * `null`, which is what makes recharts break the line instead of drawing a
 * straight segment across a missing night.
 */
export interface TimeRow {
  timestamp: number;
  [city: string]: number | null;
}

export interface BarRow {
  city: string;
  value: number | null;
}

export interface ChartSeries {
  /** City name exactly as the payload spells it: it doubles as the row key. */
  city: string;
  /** Values painted on the chart, estimates included. */
  points: number;
  /** How many of those come from the provider's recent hours. */
  estimatedPoints: number;
}

export interface ChartData {
  rows: TimeRow[];
  series: ChartSeries[];
}

export interface TooltipLine {
  city: string;
  value: string;
  note: string | null;
}

export function estimatedKey(city: string): string {
  return `${city}::estimated`;
}

export function rainKey(city: string): string {
  return `${city}::rain`;
}

function finite(value: unknown): number | null {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Maps the cities the interface selected onto the names the payload actually
 * uses, so a city typed in another case or without accents still draws.
 */
function resolveNames(selected: readonly string[], available: readonly string[]): string[] {
  const folded = new Map<string, string>();
  for (const name of available) {
    const key = foldAccents(name);
    if (!folded.has(key)) {
      folded.set(key, name);
    }
  }
  return selected.map((city) => folded.get(foldAccents(city)) ?? city);
}

export function buildBars(
  cities: readonly DashboardCity[],
  selected: readonly string[],
  metric: Metric,
): BarRow[] {
  const names = resolveNames(
    selected,
    cities.map((item) => item.city),
  );
  return names.map((city) => ({
    city,
    value: finite(cities.find((item) => item.city === city)?.current?.[metric]),
  }));
}

export function buildEvolution(
  points: readonly SeriesPoint[],
  selected: readonly string[],
  metric: Metric,
): ChartData {
  const names = resolveNames(
    selected,
    [...new Set(points.map((point) => point.city))],
  );
  const cells = new Map<number, Map<string, SeriesPoint>>();

  for (const point of points) {
    const timestamp = new Date(point.timestamp).getTime();
    if (!Number.isFinite(timestamp)) {
      continue;
    }
    let perCity = cells.get(timestamp);
    if (!perCity) {
      perCity = new Map<string, SeriesPoint>();
      cells.set(timestamp, perCity);
    }
    const stored = perCity.get(point.city);
    if (stored && !stored.estimated) {
      continue;
    }
    perCity.set(point.city, point);
  }

  const rows: TimeRow[] = [...cells.keys()]
    .sort((left, right) => left - right)
    .map((timestamp) => {
      const row: TimeRow = { timestamp };
      const perCity = cells.get(timestamp);
      for (const city of names) {
        const point = perCity?.get(city);
        const value = point ? finite(point[metric]) : null;
        row[city] = value;
        row[estimatedKey(city)] = point?.estimated ? value : null;
      }
      return row;
    });

  const series: ChartSeries[] = names.map((city) => {
    let points = 0;
    let estimatedPoints = 0;
    for (const row of rows) {
      if (row[city] !== null) {
        points += 1;
      }
      if (row[estimatedKey(city)] !== null) {
        estimatedPoints += 1;
      }
    }
    return { city, points, estimatedPoints };
  });

  return { rows, series };
}

export function buildForecast(
  cities: readonly DashboardCity[],
  selected: readonly string[],
  metric: Metric,
): ChartData {
  const usable = cities.filter((item) => item.forecast.length > 0);
  const names = resolveNames(
    selected,
    usable.map((item) => item.city),
  );

  const cells = new Map<number, Map<string, DashboardCity["forecast"][number]>>();
  for (const item of usable) {
    if (!names.includes(item.city)) {
      continue;
    }
    for (const point of item.forecast) {
      const timestamp = new Date(point.timestamp).getTime();
      if (!Number.isFinite(timestamp)) {
        continue;
      }
      let perCity = cells.get(timestamp);
      if (!perCity) {
        perCity = new Map<string, DashboardCity["forecast"][number]>();
        cells.set(timestamp, perCity);
      }
      perCity.set(item.city, point);
    }
  }

  const rows: TimeRow[] = [...cells.keys()]
    .sort((left, right) => left - right)
    .map((timestamp) => {
      const row: TimeRow = { timestamp };
      const perCity = cells.get(timestamp);
      for (const city of names) {
        const point = perCity?.get(city);
        row[city] = point ? finite(point[metric]) : null;
        row[rainKey(city)] = point ? finite(point.precipitation_probability) : null;
      }
      return row;
    });

  const series: ChartSeries[] = names.map((city) => {
    let points = 0;
    for (const row of rows) {
      if (row[city] !== null) {
        points += 1;
      }
    }
    return { city, points, estimatedPoints: 0 };
  });

  return { rows, series };
}

/**
 * Rows where the given city has a value, in chronological order. Forecast grids
 * are anchored to each city's local date, so the merged grid interleaves nulls
 * that are not real gaps; each forecast line must render on its own rows.
 */
export function contiguousRows(
  rows: readonly TimeRow[],
  city: string,
): readonly TimeRow[] {
  return rows.filter((row) => row[city] !== null && row[city] !== undefined);
}

function breakOnGaps(
  points: readonly TimeRow[],
  key: string,
  maxGapMs: number,
): TimeRow[] {
  const result: TimeRow[] = [];
  for (const row of points) {
    const prev = result[result.length - 1];
    if (prev && row.timestamp - prev.timestamp > maxGapMs) {
      result.push({ timestamp: prev.timestamp + 1, [key]: null });
    }
    result.push(row);
  }
  return result;
}

/**
 * Evolution rows for a single key (`city` or `estimatedKey(city)`), ignoring
 * nulls caused by other cities' denser buckets and breaking only on real gaps.
 */
export function evolutionRows(
  rows: readonly TimeRow[],
  key: string,
  maxGapMs: number = DEFAULT_EVOLUTION_MAX_GAP_MS,
): readonly TimeRow[] {
  return breakOnGaps(
    rows.filter((row) => row[key] !== null && row[key] !== undefined),
    key,
    maxGapMs,
  );
}

/**
 * Stored-only evolution rows for `city` (excluding estimated hours so the
 * solid line never paints underneath the dashed estimated overlay).
 */
export function storedEvolutionRows(
  rows: readonly TimeRow[],
  city: string,
  maxGapMs: number = DEFAULT_EVOLUTION_MAX_GAP_MS,
): readonly TimeRow[] {
  const estKey = estimatedKey(city);
  return breakOnGaps(
    rows.filter(
      (row) => row[city] !== null && row[city] !== undefined && row[estKey] === null,
    ),
    city,
    maxGapMs,
  );
}

/**
 * Estimated evolution rows for `city`, including adjacent stored boundary
 * points (within `maxGapMs`) so dashed segments join smoothly with solid ones.
 */
export function estimatedEvolutionRows(
  rows: readonly TimeRow[],
  city: string,
  maxGapMs: number = DEFAULT_EVOLUTION_MAX_GAP_MS,
): readonly TimeRow[] {
  const estKey = estimatedKey(city);
  const valid = rows.filter((row) => row[city] !== null && row[city] !== undefined);
  const bridged: TimeRow[] = [];

  for (let i = 0; i < valid.length; i += 1) {
    const curr = valid[i];
    const isEst = curr[estKey] !== null;
    const prev = i > 0 ? valid[i - 1] : undefined;
    const next = i + 1 < valid.length ? valid[i + 1] : undefined;
    const bridgesLeft =
      Boolean(prev && prev[estKey] !== null && curr.timestamp - prev.timestamp <= maxGapMs);
    const bridgesRight =
      Boolean(next && next[estKey] !== null && next.timestamp - curr.timestamp <= maxGapMs);

    if (isEst || bridgesLeft || bridgesRight) {
      bridged.push({
        timestamp: curr.timestamp,
        [estKey]: curr[city],
      });
    }
  }

  return breakOnGaps(bridged, estKey, maxGapMs);
}

export function dotsVisible(series: ChartSeries): boolean {
  return series.points > 0 && series.points <= DOTS_POINT_LIMIT;
}

export function hasEstimatedPoints(series: readonly ChartSeries[]): boolean {
  return series.some((item) => item.estimatedPoints > 0);
}

/** Shortest gap between consecutive points, which is the grid the series runs on. */
export function stepSeconds(rows: readonly TimeRow[]): number | null {
  let shortest: number | null = null;
  for (let index = 1; index < rows.length; index += 1) {
    const delta = rows[index].timestamp - rows[index - 1].timestamp;
    if (delta > 0 && (shortest === null || delta < shortest)) {
      shortest = delta;
    }
  }
  return shortest === null ? null : Math.round(shortest / 1000);
}

/** Whole days covered by a time series, at least one when it has points. */
export function spanDays(rows: readonly TimeRow[]): number | null {
  if (rows.length === 0) {
    return null;
  }
  if (rows.length === 1) {
    return 1;
  }
  const days = (rows[rows.length - 1].timestamp - rows[0].timestamp) / 86_400_000;
  return Math.max(1, Math.round(days));
}

export function barTooltipLines(row: BarRow | undefined, metric: Metric): TooltipLine[] {
  if (!row) {
    return [];
  }
  const value = formatMetric(row.value, metric);
  return value === "—" ? [] : [{ city: row.city, value, note: null }];
}

export function evolutionTooltipLines(
  row: TimeRow | undefined,
  series: readonly ChartSeries[],
  metric: Metric,
): TooltipLine[] {
  if (!row) {
    return [];
  }
  return series
    .map((item) => ({
      city: item.city,
      value: formatMetric(row[item.city], metric),
      note: row[estimatedKey(item.city)] !== null ? "hora estimada" : null,
    }))
    .filter((line) => line.value !== "—");
}

export function forecastTooltipLines(
  row: TimeRow | undefined,
  series: readonly ChartSeries[],
  metric: Metric,
): TooltipLine[] {
  if (!row) {
    return [];
  }
  return series
    .map((item) => {
      const rain = row[rainKey(item.city)];
      return {
        city: item.city,
        value: formatMetric(row[item.city], metric),
        note: rain === null ? null : `lluvia ${formatProbability(rain)}`,
      };
    })
    .filter((line) => line.value !== "—");
}

export function chartSubtitle(
  view: ChartView,
  data: { windowHours: number | null; bucketSeconds: number | null },
  unit: string,
  rows: readonly TimeRow[],
): string {
  if (view === "bars") {
    return `Valor actual por ciudad · unidad: ${unit}`;
  }
  if (view === "forecast") {
    const days = spanDays(rows);
    const step = stepSeconds(rows);
    const parts = [days ? `Próximos ${days} días` : "Pronóstico del proveedor"];
    if (step) {
      parts.push(`pasos de ${formatInterval(step)}`);
    }
    parts.push(`unidad: ${unit}`);
    return parts.join(" · ");
  }
  const parts = [];
  if (data.windowHours) {
    parts.push(`Últimas ${data.windowHours} h`);
  }
  if (data.bucketSeconds) {
    parts.push(`intervalos de ${formatInterval(data.bucketSeconds)}`);
  }
  parts.push(`unidad: ${unit}`);
  return parts.join(" · ");
}
