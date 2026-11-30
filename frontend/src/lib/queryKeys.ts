export interface HistoryFilters {
  city: string | null;
  from: string | null;
  to: string | null;
  page: number;
  pageSize: number;
}

export const CITIES_KEY = ["cities"] as const;
export const HEALTH_KEY = ["health", "deps"] as const;
export const DASHBOARD_PREFIX = ["dashboard-data"] as const;
export const WEATHER_PREFIX = ["weather"] as const;

export function dashboardKey(cities: readonly string[]) {
  return [...DASHBOARD_PREFIX, cities.join(",")] as const;
}

export function historyKey(filters: HistoryFilters) {
  return [...WEATHER_PREFIX, filters] as const;
}
