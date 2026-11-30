import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { dashboardKey } from "../lib/queryKeys";
import type { DashboardData } from "../lib/types";

const FALLBACK_REFRESH_SECONDS = 30;
const MIN_POLL_MS = 10_000;

export function useDashboardData(cities: readonly string[]) {
  return useQuery({
    queryKey: dashboardKey(cities),
    queryFn: () =>
      api.get<DashboardData>("/api/dashboard-data/", { cities: cities.join(",") }),
    enabled: cities.length > 0,
    refetchInterval: (query) => {
      const seconds = query.state.data?.refresh_interval_seconds ?? FALLBACK_REFRESH_SECONDS;
      return Math.max(MIN_POLL_MS, seconds * 1000);
    },
  });
}
