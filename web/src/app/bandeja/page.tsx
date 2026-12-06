import type { Metadata } from "next";

import { Bandeja } from "./bandeja";

export const metadata: Metadata = { title: "Bandeja de confirmaciones" };

export default function BandejaPage() {
  return (
    <div>
      <h1 className="text-2xl font-semibold">Bandeja de confirmaciones</h1>
      <p className="mt-1 text-sm text-stone-700">
        Lo que la IA leyó de cada PDF o mail. Nada se carga hasta que lo aprobás: revisá los
        campos resaltados (pasá el mouse para ver de dónde salió cada dato).
      </p>
      <Bandeja />
    </div>
  );
}
