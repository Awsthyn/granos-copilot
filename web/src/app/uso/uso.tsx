"use client";

import { useState } from "react";

import { ErrorBox } from "@/components/server-status";
import { useApiData } from "@/components/use-api-data";
import { fechaCorta, fechaHora, numero } from "@/lib/format";

type Usage = {
  desde: string;
  hasta: string;
  consultas_por_dia: { fecha: string; consultas: number; errores: number }[];
  consultas_total: number;
  feedback: { positivos: number; negativos: number; porcentaje_positivo: number | null };
  comentarios_negativos: {
    run_id: number;
    fecha: string;
    pregunta: string;
    respuesta: string | null;
    comentario: string | null;
  }[];
  informes: { generados: number; fallbacks: number };
  extraccion: {
    precision_por_campo: { campo: string; revisados: number; correctos: number; precision: number }[];
    revisadas: number;
    aprobadas: number;
    rechazadas: number;
    pendientes: number;
    tiempo_medio_revision_segundos: number | null;
  };
  llm_por_feature: {
    feature: string;
    llamadas: number;
    errores: number;
    tokens_entrada: number;
    tokens_salida: number;
    latencia_media_ms: number | null;
  }[];
  notas: string[];
};

const PERIODOS = [7, 30, 90] as const;

const FEATURES: Record<string, string> = {
  agent: "Asistente",
  brief: "Informe diario",
  extraction: "Extracción de confirmaciones",
  rag: "Consulta de normas",
};

const CAMPOS: Record<string, string> = {
  productor: "Productor",
  grano: "Grano",
  tipo_operacion: "Tipo de operación",
  toneladas: "Toneladas",
  precio: "Precio",
  moneda: "Moneda",
  fecha_cierre: "Fecha de cierre",
  entrega_desde: "Entrega desde",
  entrega_hasta: "Entrega hasta",
  condiciones: "Condiciones",
};

function duracion(segundos: number | null): string {
  if (segundos === null) return "—";
  if (segundos < 60) return `${numero(segundos)} s`;
  if (segundos < 3600) return `${numero(segundos / 60, 1)} min`;
  return `${numero(segundos / 3600, 1)} h`;
}

/** Every day of the period, with 0 for days without questions (the API only lists active days). */
function allDays(usage: Usage): { fecha: string; consultas: number; errores: number }[] {
  const byDay = new Map(usage.consultas_por_dia.map((d) => [d.fecha, d]));
  const days = [];
  const end = new Date(`${usage.hasta}T00:00:00Z`);
  for (let d = new Date(`${usage.desde}T00:00:00Z`); d <= end; d.setUTCDate(d.getUTCDate() + 1)) {
    const fecha = d.toISOString().slice(0, 10);
    days.push(byDay.get(fecha) ?? { fecha, consultas: 0, errores: 0 });
  }
  return days;
}

export function Uso() {
  const [dias, setDias] = useState<(typeof PERIODOS)[number]>(30);
  const { ready, data: usage, error, reload } = useApiData<Usage>(`/metrics/usage?dias=${dias}`);


  return (
    <div className="mt-4 space-y-6">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Período">
        <span className="text-sm text-stone-700">Período:</span>
        {PERIODOS.map((p) => (
          <button
            key={p}
            type="button"
            aria-pressed={dias === p}
            onClick={() => setDias(p)}
            className={`rounded-md border px-3 py-1 text-sm ${
              dias === p ? "border-stone-900 bg-stone-900 text-white" : "border-stone-300 bg-white"
            }`}
          >
            Últimos {p} días
          </button>
        ))}
      </div>

      {error && <ErrorBox message={error} onRetry={reload} />}
      {ready && !usage && !error && <p className="text-stone-600">Cargando…</p>}
      {usage && <Report usage={usage} />}
    </div>
  );
}

function Report({ usage }: { usage: Usage }) {
  const { feedback, informes, extraccion } = usage;
  return (
    <>
      <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="Resumen">
        <Tile label="Consultas al asistente" value={numero(usage.consultas_total)} />
        <Tile
          label="Respuestas útiles (👍)"
          value={feedback.porcentaje_positivo === null ? "—" : `${numero(feedback.porcentaje_positivo, 1)} %`}
          detail={`${feedback.positivos} 👍 · ${feedback.negativos} 👎`}
        />
        <Tile
          label="Informes generados"
          value={numero(informes.generados)}
          detail={`${informes.fallbacks} con plantilla fija (fallback)`}
        />
        <Tile
          label="Confirmaciones revisadas"
          value={numero(extraccion.revisadas)}
          detail={`${extraccion.pendientes} pendientes · revisión media ${duracion(extraccion.tiempo_medio_revision_segundos)}`}
        />
      </ul>

      <DailyChart days={allDays(usage)} />

      <section aria-labelledby="precision" className="rounded-lg border border-stone-200 bg-white p-4">
        <h2 id="precision" className="font-semibold">
          Precisión de la extracción por campo
        </h2>
        <p className="mb-3 text-sm text-stone-700">
          De las confirmaciones aprobadas, en cuántas quien revisó dejó el campo como lo propuso
          la IA. {extraccion.aprobadas} aprobadas, {extraccion.rechazadas} rechazadas.
        </p>
        {extraccion.precision_por_campo.length === 0 ? (
          <p className="text-sm text-stone-600">Todavía no hay confirmaciones aprobadas.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-stone-600">
                <th scope="col" className="py-1 font-medium">Campo</th>
                <th scope="col" className="py-1 font-medium">Precisión</th>
                <th scope="col" className="py-1 text-right font-medium">Sin corregir</th>
              </tr>
            </thead>
            <tbody>
              {extraccion.precision_por_campo.map((p) => (
                <tr key={p.campo} className="border-t border-stone-100">
                  <th scope="row" className="py-1.5 pr-2 text-left font-normal">
                    {CAMPOS[p.campo] ?? p.campo}
                  </th>
                  <td className="w-1/2 py-1.5 pr-2">
                    <div className="flex items-center gap-2">
                      <div className="h-3 flex-1 rounded-sm bg-stone-100" aria-hidden="true">
                        <div
                          className="h-3 rounded-r bg-series"
                          style={{ width: `${p.precision * 100}%` }}
                        />
                      </div>
                      <span className="w-12 text-right tabular-nums">{numero(p.precision * 100)} %</span>
                    </div>
                  </td>
                  <td className="py-1.5 text-right tabular-nums">
                    {p.correctos} de {p.revisados}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section aria-labelledby="negativos" className="rounded-lg border border-stone-200 bg-white p-4">
        <h2 id="negativos" className="font-semibold">
          Respuestas marcadas con 👎
        </h2>
        {usage.comentarios_negativos.length === 0 ? (
          <p className="mt-2 text-sm text-stone-600">Ninguna en el período.</p>
        ) : (
          <ul className="mt-2 divide-y divide-stone-100">
            {usage.comentarios_negativos.map((n) => (
              <li key={n.run_id} className="py-2 text-sm">
                <p className="font-medium">{n.pregunta}</p>
                <p className="text-stone-800">
                  {n.comentario ? `“${n.comentario}”` : <span className="text-stone-600">Sin comentario</span>}
                </p>
                <p className="text-xs text-stone-600">{fechaHora(n.fecha)}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="ia" className="rounded-lg border border-stone-200 bg-white p-4">
        <h2 id="ia" className="font-semibold">
          Consumo de IA por función
        </h2>
        {usage.llm_por_feature.length === 0 ? (
          <p className="mt-2 text-sm text-stone-600">Sin llamadas en el período.</p>
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[36rem] text-sm">
              <thead>
                <tr className="text-left text-stone-600">
                  <th scope="col" className="py-1 font-medium">Función</th>
                  <th scope="col" className="py-1 text-right font-medium">Llamadas</th>
                  <th scope="col" className="py-1 text-right font-medium">Con error</th>
                  <th scope="col" className="py-1 text-right font-medium">Tokens de entrada</th>
                  <th scope="col" className="py-1 text-right font-medium">Tokens de salida</th>
                  <th scope="col" className="py-1 text-right font-medium">Latencia media</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {usage.llm_por_feature.map((f) => (
                  <tr key={f.feature} className="border-t border-stone-100">
                    <th scope="row" className="py-1.5 text-left font-normal">
                      {FEATURES[f.feature] ?? f.feature}
                    </th>
                    <td className="py-1.5 text-right">{numero(f.llamadas)}</td>
                    <td className="py-1.5 text-right">{numero(f.errores)}</td>
                    <td className="py-1.5 text-right">{numero(f.tokens_entrada)}</td>
                    <td className="py-1.5 text-right">{numero(f.tokens_salida)}</td>
                    <td className="py-1.5 text-right">
                      {f.latencia_media_ms === null ? "—" : `${numero(f.latencia_media_ms / 1000, 1)} s`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ul className="list-disc space-y-1 pl-5 text-xs text-stone-600">
        {usage.notas.map((nota) => (
          <li key={nota}>{nota}</li>
        ))}
      </ul>
    </>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <li className="rounded-lg border border-stone-200 bg-white p-4">
      <p className="text-sm text-stone-700">{label}</p>
      <p className="mt-1 text-3xl font-semibold tabular-nums">{value}</p>
      {detail && <p className="mt-1 text-xs text-stone-600">{detail}</p>}
    </li>
  );
}

/** Questions per day: one series, bars with a hover/focus tooltip, and a table view. */
function DailyChart({ days }: { days: { fecha: string; consultas: number; errores: number }[] }) {
  const [tabla, setTabla] = useState(false);
  const max = Math.max(1, ...days.map((d) => d.consultas));
  const labelEvery = Math.ceil(days.length / 10);
  return (
    <section aria-labelledby="por-dia" className="rounded-lg border border-stone-200 bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="por-dia" className="font-semibold">
          Consultas al asistente por día
        </h2>
        <button
          type="button"
          aria-pressed={tabla}
          onClick={() => setTabla((t) => !t)}
          className="text-sm underline"
        >
          {tabla ? "Ver gráfico" : "Ver como tabla"}
        </button>
      </div>
      {tabla ? (
        <table className="mt-2 w-full text-sm tabular-nums">
          <thead>
            <tr className="text-left text-stone-600">
              <th scope="col" className="py-1 font-medium">Día</th>
              <th scope="col" className="py-1 text-right font-medium">Consultas</th>
              <th scope="col" className="py-1 text-right font-medium">Con error</th>
            </tr>
          </thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.fecha} className="border-t border-stone-100">
                <th scope="row" className="py-1 text-left font-normal">{fechaCorta(d.fecha)}</th>
                <td className="py-1 text-right">{d.consultas}</td>
                <td className="py-1 text-right">{d.errores}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="mt-3">
          <div className="flex h-40 items-end gap-[2px] border-b border-stone-300" role="list">
            {days.map((d) => (
              <div
                key={d.fecha}
                role="listitem"
                tabIndex={0}
                aria-label={`${fechaCorta(d.fecha)}: ${d.consultas} consultas`}
                className="group relative flex h-full min-w-0 flex-1 items-end"
              >
                {d.consultas > 0 && (
                  <div
                    className="w-full rounded-t bg-series group-hover:opacity-80"
                    style={{ height: `${(d.consultas / max) * 100}%` }}
                  />
                )}
                <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1 hidden -translate-x-1/2 whitespace-nowrap rounded bg-stone-900 px-2 py-1 text-xs text-white group-hover:block group-focus:block">
                  {fechaCorta(d.fecha)}: {d.consultas} {d.consultas === 1 ? "consulta" : "consultas"}
                  {d.errores > 0 && ` (${d.errores} con error)`}
                </div>
              </div>
            ))}
          </div>
          <div className="mt-1 flex gap-[2px] text-[10px] text-stone-600" aria-hidden="true">
            {days.map((d, i) => (
              <span key={d.fecha} className="min-w-0 flex-1 text-center">
                {i % labelEvery === 0 ? fechaCorta(d.fecha) : ""}
              </span>
            ))}
          </div>
          <p className="mt-1 text-xs text-stone-600">Máximo del período: {max} consultas en un día.</p>
        </div>
      )}
    </section>
  );
}
