import { describe, expect, it } from "vitest";

import {
  formatDistanceKm,
  haversineKm,
  isValidCoordinates,
  resolveMapCities,
} from "../src/lib/geo";
import type { CityCoordinates, DashboardCity } from "../src/lib/types";

describe("geo helpers", () => {
  it("validates finite geographic bounds", () => {
    expect(isValidCoordinates({ lat: -34.6037, lon: -58.3816 })).toBe(true);
    expect(isValidCoordinates({ lat: 91, lon: 0 })).toBe(false);
    expect(isValidCoordinates({ lat: 0, lon: -181 })).toBe(false);
    expect(isValidCoordinates({ lat: Number.NaN, lon: 10 })).toBe(false);
    expect(isValidCoordinates(null)).toBe(false);
    expect(isValidCoordinates(undefined)).toBe(false);
  });

  it("computes Haversine distance between Buenos Aires and Madrid", () => {
    const distance = haversineKm(
      { lat: -34.6037, lon: -58.3816 },
      { lat: 40.4168, lon: -3.7038 },
    );
    expect(distance).toBeGreaterThan(10_000);
    expect(distance).toBeLessThan(10_100);
    expect(formatDistanceKm(distance)).toMatch(/^10[.,]0\d\d km$/);
  });

  it("resolves active and known map pins without duplicating selected cities", () => {
    const dashboardCities: DashboardCity[] = [
      {
        city: "Madrid",
        status: "ok",
        current: {
          city: "Madrid",
          temperature: 13.4,
          humidity: 44,
          wind_speed: 3.1,
          feels_like: 12.1,
          pressure: 1013,
          condition: "Despejado",
          timestamp: "2026-11-29T18:00:00Z",
          age_seconds: 12,
          source: "live",
        },
        stats: null,
        coordinates: { lat: 40.4168, lon: -3.7038 },
        forecast: [],
      },
      {
        city: "Atlantis",
        status: "no_data",
        current: null,
        stats: null,
        coordinates: null,
        forecast: [],
      },
    ];
    const catalogCoords: Record<string, CityCoordinates> = {
      Madrid: { lat: 40.4168, lon: -3.7038 },
      Lima: { lat: -12.0464, lon: -77.0428 },
    };

    const resolved = resolveMapCities(["Madrid", "Atlantis"], dashboardCities, catalogCoords);

    expect(resolved.active).toHaveLength(1);
    expect(resolved.active[0]).toMatchObject({
      city: "Madrid",
      slotIndex: 0,
      temperature: 13.4,
    });
    expect(resolved.other).toEqual([
      { city: "Lima", coordinates: { lat: -12.0464, lon: -77.0428 } },
    ]);
  });
});
