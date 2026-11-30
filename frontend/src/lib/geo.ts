import type { CityCoordinates, DashboardCity } from "./types";

const EARTH_RADIUS_KM = 6371;

export const CITY_PALETTE = ["#2f6fed", "#d46b08", "#13a8a8"] as const;

export interface ActiveMapCity {
  city: string;
  slotIndex: number;
  coordinates: CityCoordinates;
  temperature: number | null;
  humidity: number | null;
}

export interface OtherMapCity {
  city: string;
  coordinates: CityCoordinates;
}

export function isValidCoordinates(
  value: CityCoordinates | null | undefined,
): value is CityCoordinates {
  if (!value) {
    return false;
  }
  return (
    Number.isFinite(value.lat) &&
    Number.isFinite(value.lon) &&
    value.lat >= -90 &&
    value.lat <= 90 &&
    value.lon >= -180 &&
    value.lon <= 180
  );
}

export function haversineKm(a: CityCoordinates, b: CityCoordinates): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLon = toRad(b.lon - a.lon);
  const sinLat = Math.sin(dLat / 2);
  const sinLon = Math.sin(dLon / 2);
  const h =
    sinLat * sinLat +
    Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * sinLon * sinLon;
  return Math.round(2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(h))));
}

export function formatDistanceKm(km: number): string {
  return `${km.toLocaleString("es-AR")} km`;
}

export function resolveMapCities(
  selected: readonly string[],
  dashboardCities: readonly DashboardCity[],
  catalogCoordinates: Record<string, CityCoordinates> | undefined,
): { active: ActiveMapCity[]; other: OtherMapCity[] } {
  const catalogByLower = new Map<string, CityCoordinates>();
  if (catalogCoordinates) {
    for (const [name, coord] of Object.entries(catalogCoordinates)) {
      if (isValidCoordinates(coord)) {
        catalogByLower.set(name.toLowerCase(), coord);
      }
    }
  }

  const active: ActiveMapCity[] = [];
  const activeLower = new Set<string>();

  selected.forEach((city, slotIndex) => {
    const lower = city.toLowerCase();
    const match = dashboardCities.find((item) => item.city.toLowerCase() === lower);
    const coord = isValidCoordinates(match?.coordinates)
      ? match.coordinates
      : catalogByLower.get(lower);

    if (isValidCoordinates(coord)) {
      active.push({
        city: match?.city ?? city,
        slotIndex,
        coordinates: coord,
        temperature: match?.current?.temperature ?? null,
        humidity: match?.current?.humidity ?? null,
      });
      activeLower.add(lower);
    }
  });

  const other: OtherMapCity[] = [];
  if (catalogCoordinates) {
    for (const [name, coord] of Object.entries(catalogCoordinates)) {
      if (!isValidCoordinates(coord) || activeLower.has(name.toLowerCase())) {
        continue;
      }
      other.push({ city: name, coordinates: coord });
    }
  }

  return { active, other };
}
