import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { historyKey, type HistoryFilters } from "../lib/queryKeys";
import type { WeatherPage } from "../lib/types";

export function useWeatherHistory(filters: HistoryFilters) {
  return useQuery({
    queryKey: historyKey(filters),
    queryFn: () =>
      api.get<WeatherPage>("/api/weather/", {
        city: filters.city ?? undefined,
        from: filters.from ?? undefined,
        to: filters.to ?? undefined,
        page: filters.page,
        page_size: filters.pageSize,
      }),
    placeholderData: keepPreviousData,
  });
}
