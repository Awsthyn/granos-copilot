"use client";

import { useState } from "react";

import { ErrorBox } from "@/components/server-status";
import { useApiData } from "@/components/use-api-data";
import { API_URL, ERROR_MESSAGES, errorFor } from "@/lib/api";
import { fechaHora } from "@/lib/format";

import { Revision } from "./revision";
import type { ExtraccionDetalle, ExtraccionResumen } from "./types";

export function Bandeja() {
  const {
    ready,
    data: pendientes,
    error,
    reload,
    setData: setPendientes,
  } = useApiData<ExtraccionResumen[]>("/extractions?estado=pendiente_revision&limit=100");
  const [seleccion, setSeleccion] = useState<string | null>(null);
  const [aviso, setAviso] = useState("");


  function resolved(id: string, message: string) {
    setAviso(message);
    const rest = (pendientes ?? []).filter((e) => e.id !== id);
    setPendientes(() => rest);
    setSeleccion(rest[0]?.id ?? null);
  }

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[18rem_1fr]">
      <aside className="space-y-4">
        <Upload
          disabled={!ready}
          onCreated={(detalle) => {
            setAviso("");
            setPendientes((all) => [
              {
                id: detalle.id,
                created_at: detalle.created_at,
                origen: detalle.origen,
                archivo_nombre: detalle.archivo_nombre,
                estado: detalle.estado,
                productor:
                  detalle.resultado.productor.razon_social ??
                  detalle.resultado.campos.productor?.valor ??
                  null,
                alertas: detalle.resultado.alertas.length,
              },
              ...(all ?? []),
            ]);
            setSeleccion(detalle.id);
          }}
        />
        <section aria-labelledby="pendientes">
          <h2 id="pendientes" className="mb-2 font-semibold">
            Pendientes {pendientes ? `(${pendientes.length})` : ""}
          </h2>
          {error && <ErrorBox message={error} onRetry={reload} />}
          {ready && pendientes === null && !error && <p className="text-stone-600">Cargando…</p>}
          {pendientes?.length === 0 && (
            <p className="text-sm text-stone-700">No hay nada pendiente de revisión.</p>
          )}
          <ul className="space-y-1">
            {pendientes?.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  onClick={() => {
                    setAviso("");
                    setSeleccion(e.id);
                  }}
                  aria-current={seleccion === e.id ? "true" : undefined}
                  className={`w-full rounded-md border px-3 py-2 text-left text-sm ${
                    seleccion === e.id
                      ? "border-stone-900 bg-white"
                      : "border-stone-200 bg-white hover:border-stone-400"
                  }`}
                >
                  <span className="block font-medium">
                    {e.productor ?? "Productor sin identificar"}
                  </span>
                  <span className="block text-xs text-stone-600">
                    {e.origen === "pdf" ? (e.archivo_nombre ?? "PDF") : "Mail"} ·{" "}
                    {fechaHora(e.created_at)}
                  </span>
                  {e.alertas > 0 && (
                    <span className="mt-1 inline-block rounded bg-amber-100 px-1.5 text-xs text-amber-950">
                      {e.alertas} {e.alertas === 1 ? "alerta" : "alertas"}
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </section>
      </aside>

      <section aria-label="Revisión" className="min-w-0">
        <p role="status" className="mb-2 text-sm text-green-900">
          {aviso}
        </p>
        {seleccion ? (
          <Revision key={seleccion} id={seleccion} onResolved={resolved} />
        ) : (
          <p className="rounded-lg border border-dashed border-stone-300 p-6 text-center text-stone-600">
            Elegí una confirmación de la lista para revisarla.
          </p>
        )}
      </section>
    </div>
  );
}

function Upload({
  disabled,
  onCreated,
}: {
  disabled: boolean;
  onCreated: (detalle: ExtraccionDetalle) => void;
}) {
  const [modo, setModo] = useState<"pdf" | "mail">("pdf");
  const [archivo, setArchivo] = useState<File | null>(null);
  const [texto, setTexto] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    const form = new FormData();
    if (modo === "pdf") {
      if (!archivo) return;
      if (archivo.size > 2 * 1024 * 1024) {
        setError("El PDF supera los 2 MB.");
        return;
      }
      form.append("archivo", archivo, archivo.name);
    } else {
      if (!texto.trim()) return;
      form.append("texto", texto);
    }
    setEnviando(true);
    setError("");
    try {
      const response = await fetch(`${API_URL}/extractions`, { method: "POST", body: form });
      if (!response.ok) {
        let detail: unknown = null;
        try {
          detail = ((await response.json()) as { detail?: unknown }).detail;
        } catch {
          // no JSON body
        }
        setError(errorFor(response.status, detail).message);
        return;
      }
      onCreated((await response.json()) as ExtraccionDetalle);
      setArchivo(null);
      setTexto("");
    } catch {
      setError(ERROR_MESSAGES.offline);
    } finally {
      setEnviando(false);
    }
  }

  return (
    <details className="rounded-lg border border-stone-200 bg-white p-3">
      <summary className="cursor-pointer font-semibold">Cargar un documento</summary>
      <form
        className="mt-3 space-y-3 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <fieldset className="flex gap-4">
          <legend className="sr-only">Tipo de documento</legend>
          {(["pdf", "mail"] as const).map((m) => (
            <label key={m} className="flex items-center gap-1">
              <input
                type="radio"
                name="modo"
                checked={modo === m}
                onChange={() => setModo(m)}
              />
              {m === "pdf" ? "PDF" : "Texto de un mail"}
            </label>
          ))}
        </fieldset>
        {modo === "pdf" ? (
          <div>
            <label htmlFor="archivo" className="block font-medium">
              PDF (hasta 2 MB)
            </label>
            <input
              id="archivo"
              type="file"
              accept="application/pdf"
              onChange={(e) => setArchivo(e.target.files?.[0] ?? null)}
              className="mt-1 block w-full text-sm"
            />
          </div>
        ) : (
          <div>
            <label htmlFor="mail" className="block font-medium">
              Texto del mail (hasta 10.000 caracteres)
            </label>
            <textarea
              id="mail"
              value={texto}
              maxLength={10_000}
              rows={5}
              onChange={(e) => setTexto(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 p-2"
            />
          </div>
        )}
        {error && (
          <p role="alert" className="text-red-800">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={disabled || enviando || (modo === "pdf" ? !archivo : !texto.trim())}
          className="rounded-md bg-stone-900 px-3 py-1.5 font-medium text-white disabled:opacity-50"
        >
          {enviando ? "Leyendo el documento…" : "Extraer"}
        </button>
      </form>
    </details>
  );
}
