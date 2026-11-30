/**
 * Wire types for the weather API.
 *
 * These mirror the backend responses exactly (backend/weather/views.py,
 * weather/queries.py, weather/services/snapshots.py and weather/services/
 * realtime.py). The backend is the only place a shape is decided, so a change
 * there needs exactly one matching edit here.
 */

/** Where a snapshot came from. See snapshots.SOURCE_* on the backend. */
export type ObservationSource = "live" | "cache" | "db_fallback";

/** Comparable measures exposed by every endpoint and the WebSocket. */
export type Metric = "temperature" | "humidity" | "wind_speed";

/** One observation. Same object on /api/dashboard-data/, /api/weather/ and WS. */
export interface Observation {
  city: string;
  temperature: number;
  humidity: number;
  wind_speed: number;
  timestamp: string;
  age_seconds: number;
  source: ObservationSource;
}

/** Aggregates for the chart window. Absent when the window holds no rows. */
export interface CityStats {
  samples: number;
  min_temperature: number | null;
  max_temperature: number | null;
  avg_temperature: number | null;
  avg_humidity: number | null;
  max_wind_speed: number | null;
  avg_wind_speed: number | null;
}

export type CityStatus = "ok" | "no_data";

export interface CityCoordinates {
  lat: number;
  lon: number;
}

export interface DashboardCity {
  city: string;
  status: CityStatus;
  current: Observation | null;
  stats: CityStats | null;
  coordinates?: CityCoordinates | null;
}

/** Flat, downsampled series point: one row per (city, bucket). */
export interface SeriesPoint {
  timestamp: string;
  city: string;
  temperature: number;
  humidity: number;
  wind_speed: number;
}

export interface DashboardData {
  generated_at: string;
  window_hours: number;
  bucket_seconds: number;
  refresh_interval_seconds: number;
  /** False means nobody set an API key, which is not the same as an outage. */
  provider_configured: boolean;
  degraded: boolean;
  cities: DashboardCity[];
  series: SeriesPoint[];
}

export interface CitiesResponse {
  cities: string[];
  coordinates?: Record<string, CityCoordinates>;
  max_per_request: number;
}

export interface CitySearchResult {
  name: string;
  state: string;
  country: string;
  label: string;
}

export interface CitySearchResponse {
  results: CitySearchResult[];
}

export interface WeatherRecord {
  id: number;
  city: string;
  temperature: number;
  humidity: number;
  wind_speed: number;
  timestamp: string;
}

/** DRF's paginated envelope. `count` is AntD Table's `total`. */
export interface WeatherPage {
  count: number;
  next: string | null;
  previous: string | null;
  results: WeatherRecord[];
}

export interface DependencyReport {
  status: "up" | "down";
  latency_ms?: number;
  detail?: string;
}

export interface HealthDeps {
  postgres: DependencyReport;
  redis: DependencyReport;
  openweather: { configured: boolean; detail: string };
  pipeline: {
    refresh_interval_seconds: number;
    tracked_city_window_minutes: number;
    error_cache_ttl_seconds: number;
    tracked_cities: string[];
  };
  latest_observations: Array<{
    city: string;
    temperature: number;
    timestamp: string;
    age_seconds: number;
  }>;
}

/** Frames served on /ws/weather/. */
export type WeatherSocketEvent =
  | { event: "welcome"; group: string }
  | { event: "pong" }
  | { type: "weather.update"; event: "weather.update"; payload: Observation };
