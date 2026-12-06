"use client";

import { useState } from "react";

import { ErrorBox } from "@/components/server-status";
import { useApiData } from "@/components/use-api-data";
import { ERROR_MESSAGES, detailText } from "@/lib/api";
import { fechaHora, fechaLarga } from "@/lib/format";

type Informe = {
  id: number;
  brief_date: string;
  created_at: string;
  titulo: string;
  texto: string;
  fallback: boolean;
  fallback_reason: string | null;
  stale: boolean;
  snapshot_date: string;
};

type GenerarResultado = { brief_date: string; cached: boolean; fallback: boolean };

export function Informes() {
  const { ready, data: informes, error: loadError, reload } =
    useApiData<Informe[]>("/briefs?limit=30");
  const [error, setError] = useState("");
  const [generando, setGenerando] = useState(false);
  const [aviso, setAviso] = useState("");

  async function generar() {
    setGenerando(true);
    setAviso("");
    setError("");
    try {
      const response = await fetch("/api/informes/hoy", { method: "POST" });
      const body = (await response.json()) as Partial<GenerarResultado> & { detail?: unknown };
      if (!response.ok) {
        setError(
          response.status === 429 ? ERROR_MESSAGES.quota : (detailText(body.detail) ?? ERROR_MESSAGES.server),
        );
        return;
      }
      setAviso(
        body.cached
          ? "El informe de hoy ya estaba generado: no se volvió a llamar a la IA."
          : body.fallback
            ? "Informe generado con la plantilla fija (el texto de la IA no pasó el control)."
            : "Informe de hoy generado.",
      );
      reload();
    } catch {
      setError(ERROR_MESSAGES.offline);
    } finally {
      setGenerando(false);
    }
  }

  return (
    <div className="mt-4 space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => void generar()}
          disabled={!ready || generando}
          className="rounded-md bg-stone-900 px-4 py-2 font-medium text-white disabled:opacity-50"
        >
          {generando ? "Generando… (puede tardar unos segundos)" : "Generar el de hoy"}
        </button>
        <p role="status" className="text-sm text-stone-700">
          {aviso}
        </p>
      </div>

      {error && <ErrorBox message={error} />}
      {loadError && <ErrorBox message={loadError} onRetry={reload} />}
      {ready && informes === null && !loadError && <p className="text-stone-600">Cargando…</p>}
      {informes?.length === 0 && (
        <p className="text-stone-700">Todavía no hay informes. Generá el de hoy.</p>
      )}

      <ol className="space-y-3">
        {informes?.map((informe) => (
          <li key={informe.id}>
            <article className="rounded-lg border border-stone-200 bg-white p-4">
              <header className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-semibold first-letter:uppercase">
                  {fechaLarga(informe.brief_date)}
                </h2>
                <p className="text-xs text-stone-600">
                  Generado el {fechaHora(informe.created_at)}
                </p>
              </header>
              <div className="mt-1 flex flex-wrap gap-2">
                {informe.fallback ? (
                  <Badge tone="warn" title={informe.fallback_reason ?? undefined}>
                    Fallback: plantilla fija
                  </Badge>
                ) : (
                  <Badge tone="ok">Texto de la IA verificado</Badge>
                )}
                {informe.stale && (
                  <Badge tone="warn">Datos del {fechaLarga(informe.snapshot_date)}</Badge>
                )}
              </div>
              {informe.fallback && informe.fallback_reason && (
                <p className="mt-1 text-xs text-stone-600">Motivo: {informe.fallback_reason}</p>
              )}
              <p className="mt-3 whitespace-pre-line text-sm">{informe.texto}</p>
            </article>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Badge({
  tone,
  title,
  children,
}: {
  tone: "ok" | "warn";
  title?: string;
  children: React.ReactNode;
}) {
  const style =
    tone === "ok"
      ? "border-green-300 bg-green-50 text-green-900"
      : "border-amber-300 bg-amber-50 text-amber-950";
  return (
    <span title={title} className={`rounded border px-2 py-0.5 text-xs font-medium ${style}`}>
      {children}
    </span>
  );
}
