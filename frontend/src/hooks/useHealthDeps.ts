import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { HEALTH_KEY } from "../lib/queryKeys";
import type { HealthDeps } from "../lib/types";

export function useHealthDeps() {
  return useQuery({
    queryKey: HEALTH_KEY,
    queryFn: () => api.get<HealthDeps>("/api/health/deps/"),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}
