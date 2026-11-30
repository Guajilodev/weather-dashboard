import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "../lib/api";
import type { CitySearchResponse } from "../lib/types";

const DEBOUNCE_MS = 300;
const MIN_QUERY_LENGTH = 2;

export function useCitySearch(rawQuery: string) {
  const trimmed = rawQuery.trim();
  const [debounced, setDebounced] = useState(trimmed);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(trimmed), DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [trimmed]);

  const enabled = debounced.length >= MIN_QUERY_LENGTH;

  return useQuery({
    queryKey: ["city-search", debounced.toLowerCase()],
    queryFn: () =>
      api.get<CitySearchResponse>(`/api/cities/search/?q=${encodeURIComponent(debounced)}`),
    enabled,
    staleTime: 10 * 60_000,
    placeholderData: (previous) => (enabled ? previous : undefined),
  });
}
