import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import CityCards, { cardSpans } from "../src/components/CityCards";
import type { DashboardCity, DashboardData, Observation } from "../src/lib/types";

const markup = (node: ReturnType<typeof h>) => renderToStaticMarkup(node);
const text = (node: ReturnType<typeof h>) =>
  markup(node)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const observation: Observation = {
  city: "Madrid",
  temperature: 13.4,
  humidity: 44,
  wind_speed: 3.1,
  feels_like: 11.9,
  pressure: 1013,
  condition: "Parcialmente nublado",
  timestamp: "2026-11-29T18:00:00Z",
  age_seconds: 12,
  source: "live",
};

function city(name: string, overrides: Partial<DashboardCity> = {}): DashboardCity {
  return {
    city: name,
    status: "ok",
    current: { ...observation, city: name },
    stats: null,
    coordinates: null,
    forecast: [],
    ...overrides,
  };
}

function dashboard(cities: DashboardCity[]): DashboardData {
  return {
    generated_at: "2026-11-29T18:00:00Z",
    window_hours: 24,
    bucket_seconds: 480,
    refresh_interval_seconds: 30,
    degraded: false,
    cities,
    series: [],
  };
}

const render = (selected: string[], cities: DashboardCity[]) =>
  h(CityCards, {
    cities: selected,
    slots: selected.length,
    data: dashboard(cities),
    loading: false,
    onRetry: () => {},
  });

describe("city card row", () => {
  it("puts three cities in three columns", () => {
    const body = markup(
      render(
        ["Madrid", "Lima", "Tokio"],
        [city("Madrid"), city("Lima"), city("Tokio")],
      ),
    );
    expect((body.match(/ant-col-md-8/g) ?? []).length).toBe(3);
    expect(body).not.toMatch(/ant-col-md-12/);
  });

  it("puts two cities in two columns", () => {
    const body = markup(render(["Madrid", "Lima"], [city("Madrid"), city("Lima")]));
    expect((body.match(/ant-col-md-12/g) ?? []).length).toBe(2);
    expect(body).not.toMatch(/ant-col-md-8/);
  });

  it("gives a single city the whole width", () => {
    const body = markup(render(["Madrid"], [city("Madrid")]));
    expect(body).toMatch(/ant-col-md-24/);
    expect(body).not.toMatch(/ant-col-md-8|ant-col-md-12/);
  });

  it("stacks every card on a narrow screen", () => {
    const selected = ["Madrid", "Lima", "Tokio"];
    const body = markup(render(selected, selected.map((name) => city(name))));
    expect((body.match(/ant-col-xs-24/g) ?? []).length).toBe(3);
  });

  it("keeps the span rule honest for the helper other views reuse", () => {
    expect(cardSpans(3)).toEqual({ xs: 24, sm: 12, md: 8 });
    expect(cardSpans(2)).toEqual({ xs: 24, sm: 24, md: 12 });
    expect(cardSpans(1)).toEqual({ xs: 24, sm: 24, md: 24 });
  });
});

describe("current reading on the card", () => {
  const body = text(render(["Madrid"], [city("Madrid")]));

  it("shows the condition label from the provider", () => {
    expect(body).toContain("Parcialmente nublado");
  });

  it("shows feels-like and pressure next to the existing readings", () => {
    expect(body).toContain("Sensación");
    expect(body).toContain("11,9");
    expect(body).toContain("Presión 1013hPa");
    expect(body).toContain("Humedad");
    expect(body).toContain("Viento");
  });

  it("keeps the source badge without the old provider-configuration wording", () => {
    expect(body).toContain("En vivo");
    expect(body).not.toMatch(/sin configurar/i);
  });

  it("marks a card without a stored reading as empty", () => {
    const empty = text(render(["Atlantis"], [city("Atlantis", { status: "no_data", current: null })]));
    expect(empty).toContain("Sin datos para Atlantis");
    expect(empty).toContain("Volver a consultar");
  });

  it("shows the first forecast condition when the provider sent one", () => {
    const withForecast = text(
      render(
        ["Madrid"],
        [
          city("Madrid", {
            forecast: [
              {
                timestamp: "2026-11-29T21:00:00Z",
                temperature: 19.5,
                humidity: 60,
                wind_speed: 4,
                precipitation_probability: 70,
                condition: "Lluvia ligera",
              },
            ],
          }),
        ],
      ),
    );
    expect(withForecast).toContain("Pronóstico: Lluvia ligera");
  });
});
