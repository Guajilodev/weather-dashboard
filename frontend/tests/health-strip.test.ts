import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import HealthStrip from "../src/components/HealthStrip";
import type { HealthDeps } from "../src/lib/types";

const rawMarkup = (node: ReturnType<typeof h>) => renderToStaticMarkup(node);
const text = (node: ReturnType<typeof h>) =>
  rawMarkup(node)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

function deps(overrides: Partial<HealthDeps> = {}): HealthDeps {
  return {
    postgres: { status: "up", latency_ms: 12, detail: "OK" },
    redis: { status: "up", latency_ms: 3, detail: "OK" },
    provider: { name: "Open-Meteo", detail: "Sin API key" },
    pipeline: {
      refresh_interval_seconds: 30,
      tracked_city_window_minutes: 90,
      error_cache_ttl_seconds: 60,
      tracked_cities: ["Madrid", "Lima"],
    },
    latest_observations: [
      { city: "Madrid", temperature: 13.4, timestamp: "2026-11-29T18:00:00Z", age_seconds: 45 },
      { city: "Lima", temperature: 27.2, timestamp: "2026-11-29T18:00:30Z", age_seconds: 15 },
    ],
    ...overrides,
  };
}

const render = (health: HealthDeps | undefined, loading = false, failed = false) =>
  text(h(HealthStrip, { health, loading, failed }));

describe("system status strip", () => {
  it("names the provider exactly as the dependency report spells it", () => {
    const body = render(deps());
    expect(body).toContain("Open-Meteo");
    expect(body).not.toContain("OpenWeather");
  });

  it("dropped the configured / sin configurar state the old provider needed", () => {
    const body = render(deps());
    expect(body).not.toMatch(/sin configurar/i);
    expect(body).not.toMatch(/\bactivo\b/i);
  });

  it("still works when the report carries only the provider name", () => {
    const body = render(deps({ provider: { name: "Open-Meteo" } }));
    expect(body).toContain("Open-Meteo");
  });

  it("falls back when the provider has no name", () => {
    expect(render(deps({ provider: { name: "  " } }))).toContain("Proveedor");
  });

  it("keeps postgres, redis, refresh, tracked cities and the newest reading", () => {
    const body = render(deps());
    expect(body).toContain("Postgres · 12 ms");
    expect(body).toContain("Redis · 3 ms");
    expect(body).toContain("Refresco 30s");
    expect(body).toContain("Monitoreadas 2: Madrid, Lima");
    expect(body).toContain("Última lectura hace 15 s");
  });

  it("marks a dependency that is down", () => {
    const body = render(deps({ postgres: { status: "down", detail: "connection refused" } }));
    expect(body).toContain("Postgres · caído");
    expect(body).toContain("Redis · 3 ms");
  });

  it("loads and fails without hiding the rest of the page", () => {
    expect(rawMarkup(h(HealthStrip, { health: undefined, loading: true, failed: false }))).toContain(
      "ant-skeleton",
    );
    expect(text(h(HealthStrip, { health: undefined, loading: false, failed: true }))).toContain(
      "Estado no disponible",
    );
  });
});
