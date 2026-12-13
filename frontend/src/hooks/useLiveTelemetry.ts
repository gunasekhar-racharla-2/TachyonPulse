import { useCallback, useEffect, useRef, useState } from "react";
import { buildWsMetricsUrl, getDefaultWsIntervalMs } from "../services/apiClient";
import type {
  TelemetryPoint,
  WsConnectionStatus,
  WsErrorMessage,
  WsTelemetryMessage,
} from "../types/telemetry";
import { bytesToMb, formatTimeShort } from "../utils/formatters";

const MAX_HISTORY_POINTS = 60;

export interface LiveTelemetryState {
  status: WsConnectionStatus;
  telemetry: WsTelemetryMessage | null;
  history: TelemetryPoint[];
  lastUpdatedAt: string | null;
  errorMessage: string | null;
  reconnectAttempt: number;
  isPaused: boolean;
  selectedPid: number | null;
  switchingToPid: number | null;
  intervalMs: number;
  selectPid: (pid: number | null) => void;
  setIntervalMs: (ms: number) => void;
  pause: () => void;
  resume: () => void;
  reconnectNow: () => void;
}

export function useLiveTelemetry(initialPid: number | null = null): LiveTelemetryState {
  const [status, setStatus] = useState<WsConnectionStatus>("connecting");
  const [telemetry, setTelemetry] = useState<WsTelemetryMessage | null>(null);
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [reconnectAttempt, setReconnectAttempt] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const [selectedPid, setSelectedPid] = useState<number | null>(initialPid);
  const [switchingToPid, setSwitchingToPid] = useState<number | null>(null);
  const [intervalMs, setIntervalMsState] = useState<number>(getDefaultWsIntervalMs);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const pausedRef = useRef(false);
  const attemptRef = useRef(0);
  const selectedPidRef = useRef<number | null>(initialPid);
  const pendingSwitchPidRef = useRef<number | null>(null);
  const intervalMsRef = useRef<number>(intervalMs);

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const closeActiveSocket = useCallback(() => {
    const ws = wsRef.current;
    wsRef.current = null;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close();
      }
    }
  }, []);

  const connect = useCallback(() => {
    if (!mountedRef.current || pausedRef.current) {
      return;
    }
    clearReconnectTimer();
    closeActiveSocket();

    setStatus(attemptRef.current > 0 ? "reconnecting" : "connecting");
    const url = buildWsMetricsUrl(selectedPidRef.current, intervalMsRef.current);

    let ws: WebSocket;
    try {
      ws = new WebSocket(url);
    } catch (err) {
      setStatus("error");
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to initialize WebSocket connection.",
      );
      return;
    }

    wsRef.current = ws;

    ws.onopen = () => {
      if (!mountedRef.current) {
        ws.close();
        return;
      }
      attemptRef.current = 0;
      setReconnectAttempt(0);
      setStatus("connected");
      setErrorMessage(null);
    };

    ws.onmessage = (event: MessageEvent<string>) => {
      if (!mountedRef.current) {
        return;
      }
      try {
        const parsed = JSON.parse(event.data) as
          | WsTelemetryMessage
          | WsErrorMessage
          | { type: "pong"; timestamp: string };

        if (parsed.type === "telemetry") {
          const isNewPidFrame =
            pendingSwitchPidRef.current !== null &&
            parsed.target_pid === pendingSwitchPidRef.current;
          if (isNewPidFrame) {
            pendingSwitchPidRef.current = null;
            setSwitchingToPid(null);
          }

          setTelemetry(parsed);
          setLastUpdatedAt(parsed.timestamp);
          setErrorMessage(null);

          const point: TelemetryPoint = {
            timeLabel: formatTimeShort(parsed.timestamp),
            timestamp: parsed.timestamp,
            systemCpu: parsed.resources.system.cpu_percent,
            processCpu: parsed.resources.process.cpu_percent,
            processMemoryMb: bytesToMb(parsed.resources.process.memory_rss_bytes),
            systemMemoryPct: parsed.resources.system.memory_percent,
            eventLoopLagMs: parsed.async_metrics ? parsed.async_metrics.current_lag_ms : null,
            activeThreads: parsed.resources.process.num_threads,
            activeAsyncTasks: parsed.async_metrics ? parsed.async_metrics.active_task_count : null,
          };

          setHistory((prev) => {
            if (isNewPidFrame) {
              return [point];
            }
            const next = [...prev, point];
            return next.length > MAX_HISTORY_POINTS
              ? next.slice(next.length - MAX_HISTORY_POINTS)
              : next;
          });
        } else if (parsed.type === "error" || parsed.type === "shutdown") {
          pendingSwitchPidRef.current = null;
          setSwitchingToPid(null);
          setErrorMessage(`${parsed.code}: ${parsed.message}`);
          if (parsed.type === "shutdown") {
            setStatus("reconnecting");
          }
        }
      } catch {
        setErrorMessage("Received malformed telemetry payload from WebSocket.");
      }
    };

    ws.onerror = () => {
      if (!mountedRef.current) {
        return;
      }
      setStatus("error");
      setErrorMessage("WebSocket transport error. Attempting to reconnect...");
    };

    ws.onclose = () => {
      if (!mountedRef.current || pausedRef.current) {
        return;
      }
      if (wsRef.current !== ws) {
        return;
      }
      wsRef.current = null;
      attemptRef.current += 1;
      setReconnectAttempt(attemptRef.current);
      setStatus("reconnecting");
      const delayMs = Math.min(10000, 1000 * 2 ** Math.min(attemptRef.current - 1, 4));
      reconnectTimerRef.current = window.setTimeout(() => {
        connect();
      }, delayMs);
    };
  }, [clearReconnectTimer, closeActiveSocket]);

  useEffect(() => {
    mountedRef.current = true;
    connect();
    return () => {
      mountedRef.current = false;
      clearReconnectTimer();
      closeActiveSocket();
    };
  }, [clearReconnectTimer, closeActiveSocket, connect]);

  const selectPid = useCallback(
    (pid: number | null) => {
      if (selectedPidRef.current !== pid) {
        pendingSwitchPidRef.current = pid;
        setSwitchingToPid(pid);
      }
      selectedPidRef.current = pid;
      setSelectedPid(pid);
      setErrorMessage(null);

      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: "set_pid", pid }));
      } else if (!pausedRef.current) {
        attemptRef.current = 0;
        connect();
      }
    },
    [connect],
  );

  const setIntervalMs = useCallback((ms: number) => {
    const bounded = Math.max(500, Math.min(10000, Math.round(ms)));
    intervalMsRef.current = bounded;
    setIntervalMsState(bounded);
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: "set_interval", interval_ms: bounded }));
    }
  }, []);

  const pause = useCallback(() => {
    pausedRef.current = true;
    setIsPaused(true);
    clearReconnectTimer();
    closeActiveSocket();
    setStatus("disconnected");
  }, [clearReconnectTimer, closeActiveSocket]);

  const resume = useCallback(() => {
    pausedRef.current = false;
    setIsPaused(false);
    attemptRef.current = 0;
    setReconnectAttempt(0);
    connect();
  }, [connect]);

  const reconnectNow = useCallback(() => {
    pausedRef.current = false;
    setIsPaused(false);
    attemptRef.current = 0;
    setReconnectAttempt(0);
    connect();
  }, [connect]);

  return {
    status,
    telemetry,
    history,
    lastUpdatedAt,
    errorMessage,
    reconnectAttempt,
    isPaused,
    selectedPid,
    switchingToPid,
    intervalMs,
    selectPid,
    setIntervalMs,
    pause,
    resume,
    reconnectNow,
  };
}
