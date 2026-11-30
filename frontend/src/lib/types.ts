export type ObservationSource = "live" | "cache" | "db_fallback";

export type Metric = "temperature" | "humidity" | "wind_speed";

export interface Observation {
  city: string;
  temperature: number;
  humidity: number;
  wind_speed: number;
  timestamp: string;
  age_seconds: number;
  source: ObservationSource;
}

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

export type WeatherSocketEvent =
  | { event: "welcome"; group: string }
  | { event: "pong" }
  | { type: "weather.update"; event: "weather.update"; payload: Observation };
