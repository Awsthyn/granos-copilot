"use client";

import { useApi } from "./api-provider";

/** Shown under the header on every page while the API is waking up or unreachable. */
export function ServerStatus() {
  const { status, recheck } = useApi();

  if (status === "ok") return null;

  if (status === "unconfigured") {
    return (
      <Notice tone="error">
        Falta configurar <code>NEXT_PUBLIC_API_URL</code> en la web.
      </Notice>
    );
  }
  if (status === "error") {
    return (
      <Notice tone="error">
        No pudimos conectar con el servidor.{" "}
        <button type="button" onClick={recheck} className="font-semibold underline">
          Reintentar
        </button>
      </Notice>
    );
  }
  return (
    <Notice tone="waiting">
      {status === "waking"
        ? "Despertando el servidor, puede tardar ~1 minuto. El plan gratuito lo apaga cuando nadie lo usa."
        : "Conectando con el servidor…"}
    </Notice>
  );
}

function Notice({ tone, children }: { tone: "waiting" | "error"; children: React.ReactNode }) {
  const styles =
    tone === "error"
      ? "border-red-300 bg-red-50 text-red-900"
      : "border-amber-300 bg-amber-50 text-amber-950";
  return (
    <div role="status" aria-live="polite" className={`border-b px-4 py-2 text-sm ${styles}`}>
      <p className="mx-auto max-w-6xl">{children}</p>
    </div>
  );
}

/** Inline error box for a failed request, with an optional retry. */
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
      <p>{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-2 font-semibold underline">
          Reintentar
        </button>
      )}
    </div>
  );
}
