import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { DASHBOARD_PREFIX, WEATHER_PREFIX } from "../lib/queryKeys";
import type { DashboardData, Observation, WeatherSocketEvent } from "../lib/types";

export type SocketStatus = "connecting" | "connected" | "reconnecting";

const SOCKET_PATH = "/ws/weather/";
const PING_INTERVAL_MS = 25_000;
const MAX_MISSED_PONGS = 2;
const BACKOFF_BASE_MS = 1_000;
const BACKOFF_CAP_MS = 30_000;

function socketUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${SOCKET_PATH}`;
}

function applyObservation(cached: DashboardData | undefined, observation: Observation): DashboardData | undefined {
  if (!cached) {
    return cached;
  }
  const tracked = cached.cities.some((item) => item.city === observation.city);
  if (!tracked) {
    return cached;
  }

  const cutoff = Date.now() - cached.window_hours * 3_600_000;
  const series = cached.series
    .filter(
      (point) =>
        point.timestamp !== observation.timestamp &&
        new Date(point.timestamp).getTime() >= cutoff,
    )
    .concat([
      {
        timestamp: observation.timestamp,
        city: observation.city,
        temperature: observation.temperature,
        humidity: observation.humidity,
        wind_speed: observation.wind_speed,
        estimated: false,
      },
    ])
    .sort((left, right) => left.timestamp.localeCompare(right.timestamp));

  return {
    ...cached,
    cities: cached.cities.map((item) =>
      item.city === observation.city
        ? { ...item, current: observation, status: "ok" as const }
        : item,
    ),
    series,
  };
}

function parseFrame(raw: unknown): WeatherSocketEvent | null {
  if (typeof raw !== "string") {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as Partial<WeatherSocketEvent> | null;
    if (parsed && typeof parsed === "object" && typeof parsed.event === "string") {
      return parsed as WeatherSocketEvent;
    }
  } catch {
    return null;
  }
  return null;
}

export function useWeatherSocket(): SocketStatus {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<SocketStatus>("connecting");

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let heartbeatTimer: number | undefined;
    let attempt = 0;
    let missedPongs = 0;

    const stopHeartbeat = () => {
      if (heartbeatTimer !== undefined) {
        window.clearInterval(heartbeatTimer);
        heartbeatTimer = undefined;
      }
    };

    const dropSocket = () => {
      const dying = socket;
      socket = null;
      stopHeartbeat();
      if (!dying) {
        return;
      }
      dying.onopen = null;
      dying.onmessage = null;
      dying.onerror = null;
      dying.onclose = null;
      if (dying.readyState === WebSocket.CONNECTING || dying.readyState === WebSocket.OPEN) {
        dying.close();
      }
    };

    const scheduleReconnect = () => {
      if (disposed || reconnectTimer !== undefined) {
        return;
      }
      const delay = Math.min(BACKOFF_BASE_MS * 2 ** attempt, BACKOFF_CAP_MS);
      attempt += 1;
      setStatus("reconnecting");
      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = undefined;
        open();
      }, delay);
    };

    const handleMessage = (raw: unknown) => {
      const frame = parseFrame(raw);
      if (!frame) {
        return;
      }
      if (frame.event === "pong") {
        missedPongs = 0;
        return;
      }
      if (frame.event !== "weather.update") {
        return;
      }
      const observation = frame.payload;
      if (!observation || typeof observation.city !== "string") {
        return;
      }
      queryClient.setQueriesData<DashboardData>(
        { queryKey: DASHBOARD_PREFIX },
        (cached) => applyObservation(cached, observation),
      );
      queryClient.invalidateQueries({ queryKey: WEATHER_PREFIX });
    };

    const open = () => {
      if (disposed) {
        return;
      }
      dropSocket();
      missedPongs = 0;

      let candidate: WebSocket;
      try {
        candidate = new WebSocket(socketUrl());
      } catch {
        scheduleReconnect();
        return;
      }
      socket = candidate;

      const tick = () => {
        if (disposed || socket !== candidate || candidate.readyState !== WebSocket.OPEN) {
          return;
        }
        if (missedPongs >= MAX_MISSED_PONGS) {
          candidate.close();
          return;
        }
        missedPongs += 1;
        try {
          candidate.send(JSON.stringify({ event: "ping" }));
        } catch {
          candidate.close();
        }
      };

      candidate.onopen = () => {
        if (disposed || socket !== candidate) {
          return;
        }
        attempt = 0;
        missedPongs = 0;
        setStatus("connected");
        heartbeatTimer = window.setInterval(tick, PING_INTERVAL_MS);
      };

      candidate.onmessage = (event: MessageEvent<unknown>) => {
        if (socket !== candidate) {
          return;
        }
        handleMessage(event.data);
      };

      candidate.onerror = () => undefined;

      candidate.onclose = () => {
        if (disposed || socket !== candidate) {
          return;
        }
        stopHeartbeat();
        socket = null;
        scheduleReconnect();
      };
    };

    open();

    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = undefined;
      }
      dropSocket();
    };
  }, [queryClient]);

  return status;
}
