import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import WeatherTable from "../src/components/WeatherTable";
import { historyKey, type HistoryFilters } from "../src/lib/queryKeys";
import type { WeatherPage } from "../src/lib/types";

const markup = (node: ReturnType<typeof h>) => renderToStaticMarkup(node);
const text = (node: ReturnType<typeof h>) =>
  markup(node)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const CITIES = ["Madrid", "Lima", "Tokio"];

function page(overrides: Partial<WeatherPage> = {}): WeatherPage {
  return {
    count: 288,
    next: "http://testserver/api/weather/?page=2",
    previous: null,
    results: [
      {
        id: 4521,
        city: "Madrid",
        condition: "Parcialmente nublado",
        temperature: 13.4,
        feels_like: 11.9,
        humidity: 44,
        wind_speed: 3.1,
        pressure: 1013,
        timestamp: "2026-11-29T18:00:00Z",
      },
      {
        id: 4520,
        city: "Lima",
        condition: "Lluvia ligera",
        temperature: 27.2,
        feels_like: null,
        humidity: 82,
        wind_speed: 6.5,
        pressure: null,
        timestamp: "2026-11-29T17:00:00Z",
      },
    ],
    ...overrides,
  };
}

/**
 * The component reads its rows from the query cache, so priming a key is what proves the
 * filters it asked for: a different page size would look up a different key and render an
 * empty table.
 */
function render(prime?: { filters: HistoryFilters; data: WeatherPage }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (prime) {
    client.setQueryData(historyKey(prime.filters), prime.data);
  }
  return text(h(QueryClientProvider, { client }, h(WeatherTable, { cities: CITIES })));
}

describe("history table columns", () => {
  const body = render({
    filters: { city: null, from: null, to: null, page: 1, pageSize: 10 },
    data: page(),
  });

  it("shows the contract columns in order", () => {
    const headers = [
      "Ciudad",
      "Condición",
      "Temperatura",
      "Sensación",
      "Humedad",
      "Viento",
      "Presión",
      "Fecha y hora",
    ];
    let cursor = -1;
    for (const header of headers) {
      const found = body.indexOf(header, cursor + 1);
      expect(found, header).toBeGreaterThan(cursor);
      cursor = found;
    }
  });

  it("drops the internal ID column", () => {
    expect(body).not.toContain("4521");
    expect(body).not.toMatch(/\bID\b/);
  });

  it("renders condition, feels-like and pressure with their units", () => {
    expect(body).toContain("Parcialmente nublado");
    expect(body).toContain("Lluvia ligera");
    expect(body).toContain("11,9°C");
    expect(body).toContain("1013hPa");
    expect(body).toContain("13,4°C");
    expect(body).toContain("44%");
    expect(body).toContain("3,1m/s");
    // The stored instant is UTC; the table prints it in the browser's zone.
    expect(body).toMatch(/29\/11\/2026 \d{2}:\d{2}:\d{2}/);
  });

  it("marks a missing detail instead of inventing a zero", () => {
    const dashes = body.split("—").length - 1;
    expect(dashes).toBeGreaterThanOrEqual(2);
    expect(body).not.toContain("0,0°C");
    expect(body).not.toContain("0hPa");
  });
});

describe("history table pagination", () => {
  it("starts with ten rows per page", () => {
    const withTen = render({
      filters: { city: null, from: null, to: null, page: 1, pageSize: 10 },
      data: page(),
    });
    expect(withTen).toContain("Madrid");
    expect(withTen).toContain("1-10 de 288");
  });

  it("does not ask for the old twenty-row page", () => {
    const withTwenty = render({
      filters: { city: null, from: null, to: null, page: 1, pageSize: 20 },
      data: page(),
    });
    expect(withTwenty).not.toContain("Madrid");
    expect(withTwenty).not.toContain("1-20 de 288");
  });
});

describe("history table controls", () => {
  it("still offers the city filter, the date range and the CSV export", () => {
    const body = render({
      filters: { city: null, from: null, to: null, page: 1, pageSize: 10 },
      data: page(),
    });
    expect(body).toContain("Todas las ciudades");
    expect(body).toContain("Limpiar");
    expect(body).toContain("Refrescar");
    expect(body).toContain("Exportar CSV");
  });

  it("links the export to the endpoint that serves the new fields", () => {
    const raw = markup(
      h(
        QueryClientProvider,
        { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
        h(WeatherTable, { cities: CITIES }),
      ),
    );
    expect(raw).toContain('href="/api/weather/export/"');
    expect(raw).toContain('placeholder="Desde"');
    expect(raw).toContain('placeholder="Hasta"');
  });
});

