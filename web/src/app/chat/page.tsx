import type { Metadata } from "next";

import { Chat } from "./chat";

export const metadata: Metadata = { title: "Asistente" };

export default function ChatPage() {
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-2xl font-semibold">Asistente comercial</h1>
      <p className="mt-1 text-sm text-stone-700">
        Responde con datos de la base y cita la fuente de cada número. Informa y calcula
        escenarios; no recomienda comprar, vender ni cubrirse.
      </p>
      <Chat />
    </div>
  );
}
