import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { HEALTH_KEY } from "../lib/queryKeys";
import type { HealthDeps } from "../lib/types";

/**
 * Dependency report for the health strip. The backend never calls the external
 * provider here, so polling it is cheap, but it is diagnostics rather than
 * content: one minute is enough freshness for a status strip.
 */
export function useHealthDeps() {
  return useQuery({
    queryKey: HEALTH_KEY,
    queryFn: () => api.get<HealthDeps>("/api/health/deps/"),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}
