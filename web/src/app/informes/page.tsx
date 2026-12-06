import type { Metadata } from "next";

import { Informes } from "./informes";

export const metadata: Metadata = { title: "Informes diarios" };

export default function InformesPage() {
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-2xl font-semibold">Informes diarios</h1>
      <p className="mt-1 text-sm text-stone-700">
        El informe de mercado que se manda a los productores por Telegram. Cada número sale de
        los datos guardados; si el texto de la IA no pasa el control, se usa una plantilla fija
        (eso es un “fallback”).
      </p>
      <Informes />
    </div>
  );
}
