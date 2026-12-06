"use client";

import { useEffect, useRef, useState } from "react";

import { useApi, useApiReady } from "@/components/api-provider";
import { API_URL, ERROR_MESSAGES, errorFor, messageOf } from "@/lib/api";
import { readSse } from "@/lib/sse";
import { humanStep } from "@/lib/steps";

import { FeedbackButtons } from "./feedback";

const EJEMPLOS = [
  "¿A cuánto está la soja en pizarra?",
  "¿Cuánta merma tienen 30 t de soja con 15,3 % de humedad?",
  "¿Cuánto tiene vendido La Lechuza de maíz?",
  "Si cubro 250 t de soja con futuros, ¿cómo queda el escenario si el precio baja 10 USD?",
] as const;

type Turn = {
  id: number;
  pregunta: string;
  pasos: string[];
  respuesta: string;
  fuentes: string[];
  estado: "corriendo" | "listo" | "error";
  error?: string;
  runId?: number;
  cached?: boolean;
};

type StepData = { tool?: string; argumentos?: Record<string, unknown> };
type TokenData = { texto?: string };
type SourcesData = { fuentes?: string[] };
type DoneData = { run_id?: number; cached?: boolean };
type ErrorData = { code?: string; message?: string };

export function Chat() {
  const ready = useApiReady();
  const { recheck } = useApi();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pregunta, setPregunta] = useState("");
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.estado === "corriendo");

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  function update(id: number, change: (turn: Turn) => Turn) {
    setTurns((all) => all.map((t) => (t.id === id ? change(t) : t)));
  }

  async function ask(text: string) {
    const question = text.trim();
    if (question.length < 3 || busy) return;
    const id = nextId.current++;
    setPregunta("");
    setTurns((all) => [
      ...all,
      { id, pregunta: question, pasos: [], respuesta: "", fuentes: [], estado: "corriendo" },
    ]);
    const fail = (message: string) =>
      update(id, (t) => ({ ...t, estado: "error", error: message }));

    let response: Response;
    try {
      response = await fetch(`${API_URL}/agent`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ pregunta: question }),
      });
    } catch {
      recheck(); // the server may have gone to sleep: show the waking notice
      return fail(ERROR_MESSAGES.offline);
    }
    if (!response.ok || !response.body) {
      let detail: unknown = null;
      try {
        detail = ((await response.json()) as { detail?: unknown }).detail;
      } catch {
        // no JSON body
      }
      return fail(errorFor(response.status, detail).message);
    }

    try {
      for await (const { event, data } of readSse(response.body)) {
        if (event === "step") {
          const step = data as StepData;
          const line = humanStep(step.tool ?? "", step.argumentos ?? {});
          update(id, (t) => ({ ...t, pasos: [...t.pasos, line] }));
        } else if (event === "token") {
          const chunk = (data as TokenData).texto ?? "";
          update(id, (t) => ({ ...t, respuesta: t.respuesta + chunk }));
        } else if (event === "sources") {
          update(id, (t) => ({ ...t, fuentes: (data as SourcesData).fuentes ?? [] }));
        } else if (event === "done") {
          const done = data as DoneData;
          update(id, (t) => ({ ...t, estado: "listo", runId: done.run_id, cached: done.cached }));
        } else if (event === "error") {
          const error = data as ErrorData;
          return fail(error.code === "quota" ? ERROR_MESSAGES.quota : (error.message ?? ERROR_MESSAGES.server));
        }
      }
    } catch (error) {
      return fail(messageOf(error));
    }
    update(id, (t) => (t.estado === "corriendo" ? { ...t, estado: "listo" } : t));
  }

  return (
    <div className="mt-4 flex flex-col gap-4">
      <ol className="flex flex-col gap-4" aria-label="Conversación">
        {turns.map((turn) => (
          <li key={turn.id} className="flex flex-col gap-2">
            <p className="self-end rounded-lg bg-stone-900 px-3 py-2 text-white sm:max-w-[80%]">
              {turn.pregunta}
            </p>
            <Answer turn={turn} />
          </li>
        ))}
      </ol>
      <div ref={bottom} />

      <form
        className="sticky bottom-0 -mx-4 border-t border-stone-200 bg-stone-50 px-4 pb-4 pt-3"
        onSubmit={(event) => {
          event.preventDefault();
          void ask(pregunta);
        }}
      >
        {turns.length === 0 && (
          <div className="mb-3">
            <p id="ejemplos" className="mb-2 text-sm text-stone-700">
              Probá con una de estas:
            </p>
            <ul aria-labelledby="ejemplos" className="flex flex-wrap gap-2">
              {EJEMPLOS.map((ejemplo) => (
                <li key={ejemplo}>
                  <button
                    type="button"
                    disabled={!ready}
                    onClick={() => void ask(ejemplo)}
                    className="rounded-full border border-stone-300 bg-white px-3 py-1.5 text-left text-sm hover:border-stone-500 disabled:opacity-50"
                  >
                    {ejemplo}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <label htmlFor="pregunta" className="sr-only">
          Tu pregunta
        </label>
        <div className="flex gap-2">
          <input
            id="pregunta"
            value={pregunta}
            onChange={(e) => setPregunta(e.target.value)}
            maxLength={500}
            autoComplete="off"
            placeholder={ready ? "Escribí tu pregunta…" : "Esperando al servidor…"}
            className="min-w-0 flex-1 rounded-md border border-stone-300 bg-white px-3 py-2"
          />
          <button
            type="submit"
            disabled={!ready || busy || pregunta.trim().length < 3}
            className="rounded-md bg-stone-900 px-4 py-2 font-medium text-white disabled:opacity-50"
          >
            {busy ? "Pensando…" : "Preguntar"}
          </button>
        </div>
      </form>
    </div>
  );
}

function Answer({ turn }: { turn: Turn }) {
  const running = turn.estado === "corriendo";
  return (
    <div className="rounded-lg border border-stone-200 bg-white p-3 sm:max-w-[90%]">
      {turn.pasos.length > 0 && (
        <ol aria-label="Pasos" className="mb-2 space-y-0.5 text-sm text-stone-600">
          {turn.pasos.map((paso, i) => (
            <li key={i} aria-live={running && i === turn.pasos.length - 1 ? "polite" : undefined}>
              {paso}
            </li>
          ))}
        </ol>
      )}
      {running && turn.pasos.length === 0 && !turn.respuesta && (
        <p className="text-sm text-stone-600" role="status">
          Pensando…
        </p>
      )}
      {turn.respuesta && (
        <p className="whitespace-pre-line" aria-busy={running}>
          {turn.respuesta}
        </p>
      )}
      {turn.error && (
        <p role="alert" className="text-sm text-red-800">
          {turn.error}
        </p>
      )}
      {turn.fuentes.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-stone-700">
            Fuentes ({turn.fuentes.length})
          </summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-stone-700">
            {turn.fuentes.map((fuente) => (
              <li key={fuente}>{fuente}</li>
            ))}
          </ul>
        </details>
      )}
      {turn.estado === "listo" && turn.runId !== undefined && (
        <FeedbackButtons runId={turn.runId} />
      )}
    </div>
  );
}
