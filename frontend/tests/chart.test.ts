import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import SeriesChart from "../src/components/SeriesChart";
import {
  barTooltipLines,
  buildBars,
  buildEvolution,
  buildForecast,
  chartSubtitle,
  CHART_VIEWS,
  contiguousRows,
  dotsVisible,
  DOTS_POINT_LIMIT,
  estimatedEvolutionRows,
  estimatedKey,
  evolutionMaxGapMs,
  evolutionRows,
  evolutionTooltipLines,
  forecastTooltipLines,
  hasEstimatedPoints,
  rainKey,
  spanDays,
  stepSeconds,
  storedEvolutionRows,
} from "../src/lib/chart";
import { formatInterval } from "../src/lib/format";
import type { DashboardCity, ForecastPoint, SeriesPoint } from "../src/lib/types";

const html = (node: ReturnType<typeof h>) => renderToStaticMarkup(node);
const text = (node: ReturnType<typeof h>) =>
  html(node)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const stamp = (minutes: number) => new Date(Date.UTC(2026, 10, 29, 10, minutes)).toISOString();

function point(
  city: string,
  temperature: number,
  minutes: number,
  estimated = false,
): SeriesPoint {
  return {
    city,
    timestamp: stamp(minutes),
    temperature,
    humidity: 50 + minutes / 10,
    wind_speed: 3,
    estimated,
  };
}

function forecastPoint(
  minutes: number,
  temperature: number,
  precipitation_probability: number,
  condition: string,
): ForecastPoint {
  return {
    timestamp: stamp(minutes),
    temperature,
    humidity: 60,
    wind_speed: 4,
    precipitation_probability,
    condition,
  };
}

const seriesPoint = {
  city: "Madrid",
  temperature: 13.4,
  humidity: 44,
  wind_speed: 3.1,
  feels_like: 12.1,
  pressure: 1013,
  condition: "Despejado",
  timestamp: stamp(0),
  age_seconds: 12,
  source: "live" as const,
};

function dashboardCity(name: string, overrides: Partial<DashboardCity> = {}): DashboardCity {
  return {
    city: name,
    status: "ok",
    current: { ...seriesPoint, city: name },
    stats: null,
    coordinates: null,
    forecast: [],
    ...overrides,
  };
}

describe("chart segments", () => {
  it("offers Barras, Evolución and Pronóstico in that order", () => {
    expect(CHART_VIEWS.map((view) => view.value)).toEqual(["bars", "evolution", "forecast"]);
    expect(CHART_VIEWS.map((view) => view.label)).toEqual(["Barras", "Evolución", "Pronóstico"]);
  });

  it("shows the three segments and the metric selector on the card", () => {
    const body = text(
      h(SeriesChart, {
        cities: ["Madrid", "Lima"],
        data: {
          generated_at: stamp(0),
          window_hours: 24,
          bucket_seconds: 480,
          refresh_interval_seconds: 30,
          degraded: false,
          cities: [dashboardCity("Madrid"), dashboardCity("Lima")],
          series: [point("Madrid", 20, 0), point("Lima", 28, 0)],
        },
        loading: false,
      }),
    );
    for (const label of ["Barras", "Evolución", "Pronóstico"]) {
      expect(body, label).toContain(label);
    }
    for (const label of ["Temperatura", "Humedad", "Viento"]) {
      expect(body, label).toContain(label);
    }
  });

  it("opens on Barras and states what it plots", () => {
    const body = text(
      h(SeriesChart, {
        cities: ["Madrid"],
        data: {
          generated_at: stamp(0),
          window_hours: 24,
          bucket_seconds: 480,
          refresh_interval_seconds: 30,
          degraded: false,
          cities: [dashboardCity("Madrid")],
          series: [],
        },
        loading: false,
      }),
    );
    expect(body).toContain("Valor actual por ciudad · unidad: °C");
  });
});

describe("Barras: current value per city", () => {
  it("takes the selected metric from each city's current observation", () => {
    const cities = [
      dashboardCity("Madrid"),
      dashboardCity("Lima", {
        status: "no_data",
        current: null,
      }),
    ];
    expect(buildBars(cities, ["Madrid", "Lima"], "temperature")).toEqual([
      { city: "Madrid", value: 13.4 },
      { city: "Lima", value: null },
    ]);
    expect(buildBars(cities, ["Madrid"], "humidity")).toEqual([{ city: "Madrid", value: 44 }]);
    expect(buildBars(cities, ["Madrid"], "wind_speed")).toEqual([{ city: "Madrid", value: 3.1 }]);
  });

  it("keeps the payload spelling when the selection differs in case", () => {
    expect(buildBars([dashboardCity("Madrid")], ["madrid"], "temperature")).toEqual([
      { city: "Madrid", value: 13.4 },
    ]);
  });

  it("lists a selected city without data instead of dropping it", () => {
    expect(buildBars([], ["Tokio"], "temperature")).toEqual([{ city: "Tokio", value: null }]);
  });

  it("describes the bar value with the metric unit", () => {
    expect(barTooltipLines({ city: "Madrid", value: 13.4 }, "temperature")).toEqual([
      { city: "Madrid", value: "13,4°C", note: null },
    ]);
    expect(barTooltipLines({ city: "Madrid", value: null }, "temperature")).toEqual([]);
    expect(barTooltipLines(undefined, "temperature")).toEqual([]);
  });
});

describe("Evolución: gaps, estimates and dots", () => {
  const points = [
    point("Madrid", 20, 0),
    point("Madrid", 21, 8),
    // Madrid missing at 16 (the empty night) while Lima reports a value there.
    point("Lima", 28, 16),
    point("Madrid", 19, 24),
    point("Lima", 27, 24, true),
  ];
  const built = buildEvolution(points, ["Madrid", "Lima"], "temperature");

  it("keeps one row per timestamp in chronological order", () => {
    expect(built.rows.map((row) => row.timestamp)).toEqual(
      [0, 8, 16, 24].map((minutes) => Date.UTC(2026, 10, 29, 10, minutes)),
    );
  });

  it("leaves an explicit null where a city has no point, so the line breaks", () => {
    expect(built.rows[2]).toMatchObject({ Madrid: null, Lima: 28 });
    expect(built.rows[0]).toMatchObject({ Madrid: 20, Lima: null });
    expect(built.rows.map((row) => row.Madrid)).toEqual([20, 21, null, 19]);
    expect("Madrid" in built.rows[2]).toBe(true);
  });

  it("separates estimated hours from stored ones on their own key", () => {
    expect(built.rows[3][estimatedKey("Lima")]).toBe(27);
    expect(built.rows[0][estimatedKey("Lima")]).toBeNull();
    expect(built.rows.map((row) => row[estimatedKey("Madrid")])).toEqual([
      null,
      null,
      null,
      null,
    ]);
    expect(hasEstimatedPoints(built.series)).toBe(true);
    expect(built.series.find((item) => item.city === "Lima")?.estimatedPoints).toBe(1);
    expect(built.series.find((item) => item.city === "Madrid")?.estimatedPoints).toBe(0);
  });

  it("counts the points each series paints, estimates included", () => {
    expect(built.series).toEqual([
      { city: "Madrid", points: 3, estimatedPoints: 0 },
      { city: "Lima", points: 2, estimatedPoints: 1 },
    ]);
  });

  it("shows dots only while a series is sparse", () => {
    expect(dotsVisible({ city: "Madrid", points: 1, estimatedPoints: 0 })).toBe(true);
    expect(
      dotsVisible({ city: "Madrid", points: DOTS_POINT_LIMIT, estimatedPoints: 0 }),
    ).toBe(true);
    expect(
      dotsVisible({ city: "Madrid", points: DOTS_POINT_LIMIT + 1, estimatedPoints: 0 }),
    ).toBe(false);
    expect(dotsVisible({ city: "Madrid", points: 0, estimatedPoints: 0 })).toBe(false);
  });

  it("ignores points whose timestamp cannot be read", () => {
    const broken = buildEvolution(
      [...points, { ...points[0], timestamp: "not-a-date", city: "Madrid" }],
      ["Madrid"],
      "temperature",
    );
    expect(broken.rows.map((row) => row.timestamp)).toEqual(
      [0, 8, 16, 24].map((minutes) => Date.UTC(2026, 10, 29, 10, minutes)),
    );
  });

  it("prefers a stored reading over an estimate for the same instant", () => {
    const doubled = buildEvolution(
      [point("Madrid", 20, 0), point("Madrid", 99, 0, true)],
      ["Madrid"],
      "temperature",
    );
    expect(doubled.rows).toHaveLength(1);
    expect(doubled.rows[0].Madrid).toBe(20);
    expect(doubled.rows[0][estimatedKey("Madrid")]).toBeNull();
  });

  it("notes the estimate in the tooltip and drops cities without a value", () => {
    expect(evolutionTooltipLines(built.rows[3], built.series, "temperature")).toEqual([
      { city: "Madrid", value: "19,0°C", note: null },
      { city: "Lima", value: "27,0°C", note: "hora estimada" },
    ]);
    expect(evolutionTooltipLines(built.rows[2], built.series, "temperature")).toEqual([
      { city: "Lima", value: "28,0°C", note: null },
    ]);
    expect(evolutionTooltipLines(undefined, built.series, "temperature")).toEqual([]);
  });

  it("states the estimate legend note only while the evolution segment is open", () => {
    // The card opens on Barras, where an estimate overlay would be meaningless, so the note
    // must not be shown there. The overlay itself is data-verified above through estimatedKey.
    const body = text(
      h(SeriesChart, {
        cities: ["Madrid", "Lima"],
        data: {
          generated_at: stamp(0),
          window_hours: 24,
          bucket_seconds: 480,
          refresh_interval_seconds: 30,
          degraded: false,
          cities: [dashboardCity("Madrid"), dashboardCity("Lima")],
          series: points,
        },
        loading: false,
      }),
    );
    expect(body).toContain("Valor actual por ciudad");
    expect(body).not.toContain("trazo discontinuo");
  });
});

describe("Pronóstico per city", () => {
  const cities = [
    dashboardCity("Madrid", {
      forecast: [
        forecastPoint(0, 18, 5, "Despejado"),
        forecastPoint(180, 22, 70, "Lluvia ligera"),
      ],
    }),
    dashboardCity("Lima", {
      forecast: [forecastPoint(0, 27, 12, "Parcialmente nublado")],
    }),
    dashboardCity("Atlantis", { status: "no_data", current: null, forecast: [] }),
  ];
  const built = buildForecast(cities, ["Madrid", "Lima", "Atlantis"], "temperature");

  it("aligns every city on the shared timestamp grid", () => {
    expect(built.rows.map((row) => row.timestamp)).toEqual([
      Date.UTC(2026, 10, 29, 10, 0),
      Date.UTC(2026, 10, 29, 13, 0),
    ]);
    expect(built.rows[0]).toMatchObject({ Madrid: 18, Lima: 27, Atlantis: null });
    expect(built.rows[1]).toMatchObject({ Madrid: 22, Lima: null });
  });

  it("carries the rain probability of each city on its own key", () => {
    expect(built.rows[0][rainKey("Madrid")]).toBe(5);
    expect(built.rows[1][rainKey("Madrid")]).toBe(70);
    expect(built.rows[1][rainKey("Lima")]).toBeNull();
  });

  it("counts forecast points and never marks them as estimates", () => {
    expect(built.series).toEqual([
      { city: "Madrid", points: 2, estimatedPoints: 0 },
      { city: "Lima", points: 1, estimatedPoints: 0 },
      { city: "Atlantis", points: 0, estimatedPoints: 0 },
    ]);
    expect(hasEstimatedPoints(built.series)).toBe(false);
  });

  it("puts the rain probability in the tooltip line", () => {
    expect(forecastTooltipLines(built.rows[1], built.series, "temperature")).toEqual([
      { city: "Madrid", value: "22,0°C", note: "lluvia 70%" },
    ]);
    expect(forecastTooltipLines(built.rows[0], built.series, "temperature")).toEqual([
      { city: "Madrid", value: "18,0°C", note: "lluvia 5%" },
      { city: "Lima", value: "27,0°C", note: "lluvia 12%" },
    ]);
    expect(forecastTooltipLines(undefined, built.series, "temperature")).toEqual([]);
  });

  it("keeps each city's line contiguous when forecast grids are out of phase", () => {
    // Open-Meteo anchors each city's slots to its own local date, so the shared
    // grid alternates value/null per city; rendering must not rely on it.
    const phaseCities = [
      dashboardCity("Buenos Aires", {
        forecast: [forecastPoint(0, 18, 26, "Despejado"), forecastPoint(180, 20, 22, "Despejado")],
      }),
      dashboardCity("Madrid", {
        forecast: [forecastPoint(60, 10, 92, "Nublado"), forecastPoint(240, 12, 88, "Nublado")],
      }),
    ];
    const merged = buildForecast(phaseCities, ["Buenos Aires", "Madrid"], "temperature");
    expect(merged.rows.map((row) => row["Buenos Aires"])).toEqual([18, null, 20, null]);
    expect(merged.rows.map((row) => row["Madrid"])).toEqual([null, 10, null, 12]);
    expect(contiguousRows(merged.rows, "Buenos Aires").map((row) => row["Buenos Aires"])).toEqual([
      18, 20,
    ]);
    expect(contiguousRows(merged.rows, "Madrid").map((row) => row["Madrid"])).toEqual([10, 12]);
  });

  it("is empty when the provider returned no forecast", () => {
    const none = buildForecast([dashboardCity("Madrid", { forecast: [] })], ["Madrid"], "temperature");
    expect(none.rows).toEqual([]);
    expect(none.series).toEqual([{ city: "Madrid", points: 0, estimatedPoints: 0 }]);
  });
});

describe("chart copy and units", () => {
  it("writes intervals in minutes, never in seconds", () => {
    expect(formatInterval(480)).toBe("8 min");
    expect(formatInterval(90)).toBe("1,5 min");
    expect(formatInterval(45)).toBe("45 s");
    expect(formatInterval(3600)).toBe("1 h");
    expect(formatInterval(10800)).toBe("3 h");
    expect(formatInterval(null)).toBe("—");

    const subtitle = chartSubtitle(
      "evolution",
      { windowHours: 24, bucketSeconds: 480 },
      "°C",
      buildEvolution([point("Madrid", 20, 0), point("Madrid", 21, 8)], ["Madrid"], "temperature")
        .rows,
    );
    expect(subtitle).toBe("Últimas 24 h · intervalos de 8 min · unidad: °C");
    expect(subtitle).not.toContain("480 s");
  });

  it("names the unit of the selected metric in every segment", () => {
    expect(chartSubtitle("bars", { windowHours: 24, bucketSeconds: 480 }, "%", [])).toBe(
      "Valor actual por ciudad · unidad: %",
    );
    expect(chartSubtitle("evolution", { windowHours: 24, bucketSeconds: 480 }, "m/s", [])).toContain(
      "unidad: m/s",
    );
  });

  it("describes the forecast horizon from the points it actually has", () => {
    const rows = [
      { timestamp: Date.UTC(2026, 10, 29, 10, 0) },
      { timestamp: Date.UTC(2026, 10, 29, 13, 0) },
      { timestamp: Date.UTC(2026, 10, 29, 16, 0) },
    ];
    expect(stepSeconds(rows)).toBe(10800);
    expect(spanDays(rows)).toBe(1);
    expect(chartSubtitle("forecast", { windowHours: 24, bucketSeconds: 480 }, "°C", rows)).toBe(
      "Próximos 1 días · pasos de 3 h · unidad: °C",
    );
    expect(chartSubtitle("forecast", { windowHours: 24, bucketSeconds: 480 }, "°C", [])).toBe(
      "Pronóstico del proveedor · unidad: °C",
    );
  });
});

describe("evolution gap and overlay separation", () => {
  it("ignores nulls caused by another city having denser buckets, while breaking on real gaps", () => {
    const dense = [
      point("Bogotá", 15, 0),
      point("Caracas", 26, 0, true),
      // Bogotá reports every 8 min; Caracas only reports hourly.
      point("Bogotá", 16, 8),
      point("Bogotá", 17, 16),
      point("Caracas", 27, 60, true),
      // 3-hour outage for Caracas before resuming.
      point("Caracas", 25, 240, true),
    ];
    const built = buildEvolution(dense, ["Bogotá", "Caracas"], "temperature");

    // Raw merged grid has nulls for Caracas at +8 and +16, which would break its line.
    expect(built.rows.map((r) => r.Caracas)).toEqual([26, null, null, 27, 25]);

    const caracasEst = evolutionRows(built.rows, estimatedKey("Caracas"), evolutionMaxGapMs(480));
    // +0 -> +60 (60 min <= 90 min) stays connected; +60 -> +240 (180 min > 90 min) inserts a null break.
    expect(caracasEst.map((r) => r[estimatedKey("Caracas")])).toEqual([26, 27, null, 25]);
  });

  it("keeps storedEvolutionRows free of estimated points so solid lines do not cover dashed ones", () => {
    const mixed = [
      point("Bogotá", 18, 0),
      point("Bogotá", 19, 8),
      point("Bogotá", 20, 60, true),
      point("Bogotá", 21, 180),
    ];
    const built = buildEvolution(mixed, ["Bogotá"], "temperature");

    const stored = storedEvolutionRows(built.rows, "Bogotá", evolutionMaxGapMs(480));
    expect(stored.map((r) => r["Bogotá"])).toEqual([18, 19, null, 21]);
  });

  it("bridges estimated segments with adjacent stored points within maxGapMs", () => {
    const bridged = [
      point("Bogotá", 18, 0),
      point("Bogotá", 19, 60, true),
      point("Bogotá", 20, 120, true),
      point("Bogotá", 21, 180),
    ];
    const built = buildEvolution(bridged, ["Bogotá"], "temperature");

    const est = estimatedEvolutionRows(built.rows, "Bogotá", evolutionMaxGapMs(480));
    expect(est.map((r) => r[estimatedKey("Bogotá")])).toEqual([18, 19, 20, 21]);
  });
});
