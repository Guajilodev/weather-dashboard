import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { dashboardKey } from "../lib/queryKeys";
import type { DashboardData } from "../lib/types";

/** Used until the first response reports the backend's own cadence. */
const FALLBACK_REFRESH_SECONDS = 30;
const MIN_POLL_MS = 10_000;

/**
 * Current values, aggregates and the downsampled series for a city pair, in one
 * round trip (S3's /dashboard-data/).
 *
 * No placeholderData on purpose: the response is keyed by city, so keeping the
 * previous pair visible would make the cards look like they belong to the new
 * selection while they still show the old one. The skeleton is the honest state.
 *
 * The WebSocket is the fast path; this interval is the safety net for frames lost
 * to a proxy restart, a laptop sleep or a failed broadcast.
 */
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
