import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { CITIES_KEY } from "../lib/queryKeys";
import type { CitiesResponse } from "../lib/types";

export function useCities() {
  return useQuery({
    queryKey: CITIES_KEY,
    queryFn: () => api.get<CitiesResponse>("/api/cities/"),
    staleTime: 5 * 60_000,
  });
}
