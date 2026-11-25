import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { historyKey, type HistoryFilters } from "../lib/queryKeys";
import type { WeatherPage } from "../lib/types";

/**
 * Server-side paginated history (S3: "paginación backend consumida correctamente
 * por el frontend"). DRF's `count` becomes AntD's `total`, so the client never
 * counts rows to learn how many pages exist.
 *
 * keepPreviousData keeps the table filled while the next page is in flight: a
 * page change should not blank the screen.
 */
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
