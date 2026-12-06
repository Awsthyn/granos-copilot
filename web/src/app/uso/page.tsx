import type { Metadata } from "next";

import { Uso } from "./uso";

export const metadata: Metadata = { title: "Uso y calidad" };

export default function UsoPage() {
  return (
    <div>
      <h1 className="text-2xl font-semibold">Uso y calidad</h1>
      <p className="mt-1 text-sm text-stone-700">
        Para la reunión de seguimiento: cuánto se usa el copiloto, qué tan útil le resulta a la
        mesa, cuánto acierta la extracción y cuánto consume de IA.
      </p>
      <Uso />
    </div>
  );
}
