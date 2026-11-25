import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { DASHBOARD_PREFIX, WEATHER_PREFIX } from "../lib/queryKeys";
import type { DashboardData, Observation, WeatherSocketEvent } from "../lib/types";

export type SocketStatus = "connecting" | "connected" | "reconnecting";

const SOCKET_PATH = "/ws/weather/";
/** Application-level heartbeat: the consumer answers {event:"pong"}. */
const PING_INTERVAL_MS = 25_000;
/** Two unanswered pongs and the socket is declared dead, close or no close. */
const MAX_MISSED_PONGS = 2;
/** Capped exponential backoff: 1s, 2s, 4s … 30s. */
const BACKOFF_BASE_MS = 1_000;
const BACKOFF_CAP_MS = 30_000;

function socketUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${SOCKET_PATH}`;
}

/**
 * Fold one pushed observation into the cached dashboard payload.
 *
 * Cards get the fresh snapshot; the series gets the raw point so the chart moves
 * the moment a row lands, even though the backend serves bucket averages. The next
 * poll replaces it with the properly downsampled series. Points older than the
 * window are dropped so a tab left open for a day cannot grow without bound.
 */
function applyObservation(cached: DashboardData | undefined, observation: Observation): DashboardData | undefined {
  if (!cached) {
    return cached;
  }
  const tracked = cached.cities.some((item) => item.city === observation.city);
  if (!tracked) {
    // The consumer broadcasts every city; this page only compares its own pair.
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
      },
    ])
    .sort((left, right) => left.timestamp.localeCompare(right.timestamp));

  return {
    ...cached,
    // A live frame is proof that a row exists, so no_data cannot still hold.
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
    // A malformed frame is noise, not an outage: the poll covers it.
  }
  return null;
}

/**
 * One socket for the whole page (S5/S7: "conexión WebSocket y actualización
 * automática", S15: "reconexión robusta").
 *
 * The effect owns everything: opening, the heartbeat interval, the backoff timer,
 * and their teardown. StrictMode mounts it twice, so the second mount closes the
 * first socket before opening another, and `disposed` stops any late callback of a
 * retired socket from touching state or scheduling work.
 */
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
      // A new row changes the history page and its total, so that query refetches.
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
          // Silent through two heartbeats: recycle it instead of pretending to be
          // connected. onclose below drives the backoff.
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

      candidate.onerror = () => {
        // The browser always follows an error with close; reconnect lives there.
      };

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
