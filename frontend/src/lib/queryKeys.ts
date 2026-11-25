/**
 * One place for query keys so the WebSocket hook can patch the dashboard cache
 * and invalidate the table without importing the components that own them.
 */

export interface HistoryFilters {
  city: string | null;
  from: string | null;
  to: string | null;
  page: number;
  pageSize: number;
}

export const CITIES_KEY = ["cities"] as const;
export const HEALTH_KEY = ["health", "deps"] as const;
/** Prefix of every dashboard query, whatever city pair it holds. */
export const DASHBOARD_PREFIX = ["dashboard-data"] as const;
/** Prefix of every paginated history query, whatever filters it holds. */
export const WEATHER_PREFIX = ["weather"] as const;

export function dashboardKey(cities: readonly string[]) {
  return [...DASHBOARD_PREFIX, cities.join(",")] as const;
}

export function historyKey(filters: HistoryFilters) {
  return [...WEATHER_PREFIX, filters] as const;
}
