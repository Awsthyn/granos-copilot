"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { API_URL } from "@/lib/api";
import { type HealthStatus, WAKE_HINT_MS, waitForHealth } from "@/lib/health";

type ApiState = {
  status: HealthStatus | "unconfigured";
  /** Ask /health again (after an error, or when a request failed because the server slept). */
  recheck: () => void;
};

const ApiContext = createContext<ApiState>({ status: "checking", recheck: () => {} });

/** Wakes the API once per visit (Render Free sleeps when idle) and tells pages when it answers. */
export function ApiProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<HealthStatus>("checking");
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (!API_URL) return;
    const controller = new AbortController();
    const wakeHint = setTimeout(() => setStatus("waking"), WAKE_HINT_MS);
    waitForHealth(API_URL, controller.signal)
      .then((healthy) => setStatus(healthy ? "ok" : "error"))
      .catch(() => {
        // aborted: unmounted or a new check started
      })
      .finally(() => clearTimeout(wakeHint));
    return () => {
      clearTimeout(wakeHint);
      controller.abort();
    };
  }, [run]);

  const recheck = useCallback(() => {
    setStatus("checking");
    setRun((n) => n + 1);
  }, []);

  return (
    <ApiContext value={{ status: API_URL ? status : "unconfigured", recheck }}>
      {children}
    </ApiContext>
  );
}

export function useApi(): ApiState {
  return useContext(ApiContext);
}

/** True once the API answered /health: pages wait for this before loading data. */
export function useApiReady(): boolean {
  return useApi().status === "ok";
}
