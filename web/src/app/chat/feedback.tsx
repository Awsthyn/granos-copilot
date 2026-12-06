"use client";

import { useState } from "react";

import { messageOf, postJson } from "@/lib/api";

type Valor = "positivo" | "negativo";

/** 👍 / 👎 under an answer, with an optional comment. Voting again replaces the vote. */
export function FeedbackButtons({ runId }: { runId: number }) {
  const [valor, setValor] = useState<Valor | null>(null);
  const [comentario, setComentario] = useState("");
  const [estado, setEstado] = useState<"idle" | "enviando" | "enviado" | "error">("idle");
  const [error, setError] = useState("");

  async function send(next: Valor, text: string | null) {
    setValor(next);
    setEstado("enviando");
    try {
      await postJson(`/feedback`, { run_id: runId, valor: next, comentario: text });
      setEstado("enviado");
    } catch (err) {
      setError(messageOf(err));
      setEstado("error");
    }
  }

  const fieldId = `comentario-${runId}`;
  return (
    <div className="mt-3 border-t border-stone-100 pt-2 text-sm">
      <div className="flex items-center gap-2" role="group" aria-label="¿Te sirvió la respuesta?">
        <span className="text-stone-700">¿Te sirvió?</span>
        {(["positivo", "negativo"] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={valor === v}
            aria-label={v === "positivo" ? "Me sirvió" : "No me sirvió"}
            onClick={() => void send(v, comentario.trim() || null)}
            className={`rounded-md border px-2 py-1 ${
              valor === v ? "border-stone-900 bg-stone-100" : "border-stone-300"
            }`}
          >
            <span aria-hidden="true">{v === "positivo" ? "👍" : "👎"}</span>
          </button>
        ))}
        <span role="status" className="text-stone-600">
          {estado === "enviado" && "¡Gracias!"}
        </span>
      </div>
      {valor && (
        <form
          className="mt-2 flex flex-col gap-2 sm:flex-row"
          onSubmit={(event) => {
            event.preventDefault();
            void send(valor, comentario.trim() || null);
          }}
        >
          <label htmlFor={fieldId} className="sr-only">
            Comentario (opcional)
          </label>
          <input
            id={fieldId}
            value={comentario}
            onChange={(e) => setComentario(e.target.value)}
            maxLength={1000}
            placeholder={
              valor === "negativo" ? "¿Qué estuvo mal? (opcional)" : "Comentario (opcional)"
            }
            className="min-w-0 flex-1 rounded-md border border-stone-300 px-2 py-1"
          />
          <button
            type="submit"
            disabled={estado === "enviando" || !comentario.trim()}
            className="rounded-md border border-stone-300 px-3 py-1 disabled:opacity-50"
          >
            Enviar comentario
          </button>
        </form>
      )}
      {estado === "error" && (
        <p role="alert" className="mt-1 text-red-800">
          {error}
        </p>
      )}
    </div>
  );
}
