"use client";

import { useEffect, useState } from "react";

import { type HealthStatus, WAKE_HINT_MS, waitForHealth } from "@/lib/health";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

const MESSAGES: Record<HealthStatus, string> = {
  checking: "Consultando el estado del servidor…",
  waking:
    "Despertando el servidor… El plan gratuito lo apaga cuando no se usa, así que puede tardar hasta un minuto.",
  ok: "Servidor en línea.",
  error: "No pudimos conectar con el servidor.",
};

export function ApiStatus() {
  const [status, setStatus] = useState<HealthStatus>("checking");
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (!API_URL) return;
    const controller = new AbortController();
    const wakeHint = setTimeout(() => setStatus("waking"), WAKE_HINT_MS);

    waitForHealth(API_URL, controller.signal)
      .then((healthy) => setStatus(healthy ? "ok" : "error"))
      .catch(() => {
        // Aborted on unmount or retry: nothing to update.
      })
      .finally(() => clearTimeout(wakeHint));

    return () => {
      clearTimeout(wakeHint);
      controller.abort();
    };
  }, [run]);

  if (!API_URL) {
    return (
      <p className="status status-error" role="alert">
        Falta configurar <code>NEXT_PUBLIC_API_URL</code>.
      </p>
    );
  }

  return (
    <div className={`status status-${status}`} aria-live="polite">
      <p>{MESSAGES[status]}</p>
      {status === "error" && (
        <button
          type="button"
          onClick={() => {
            setStatus("checking");
            setRun((n) => n + 1);
          }}
        >
          Reintentar
        </button>
      )}
    </div>
  );
}
