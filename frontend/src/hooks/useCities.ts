import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { CITIES_KEY } from "../lib/queryKeys";
import type { CitiesResponse } from "../lib/types";

/**
 * Known cities plus the backend's per-request cap. The list is a union of cities
 * with stored rows and cities being tracked, so it changes rarely: caching it for
 * a few minutes keeps the pickers from refetching on every dashboard poll.
 */
export function useCities() {
  return useQuery({
    queryKey: CITIES_KEY,
    queryFn: () => api.get<CitiesResponse>("/api/cities/"),
    staleTime: 5 * 60_000,
  });
}
