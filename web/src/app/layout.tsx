import type { Metadata, Viewport } from "next";
import Link from "next/link";

import { ApiProvider } from "@/components/api-provider";
import { Nav } from "@/components/nav";
import { ServerStatus } from "@/components/server-status";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "granos-copilot", template: "%s · granos-copilot" },
  description:
    "Prototipo de copiloto con IA para la mesa comercial de una corredora de granos ficticia.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="es-AR">
      <body className="min-h-dvh">
        <a
          href="#contenido"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2"
        >
          Ir al contenido
        </a>
        <ApiProvider>
          <header className="sticky top-0 z-40 border-b border-stone-200 bg-white/95 backdrop-blur">
            <p className="bg-stone-900 px-4 py-1.5 text-center text-xs text-white sm:text-sm">
              Prototipo sobre una corredora ficticia. Los precios marcados son ilustrativos.
            </p>
            <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-2">
              <Link href="/" className="font-semibold tracking-tight">
                granos-copilot
              </Link>
              <Nav />
            </div>
            <ServerStatus />
          </header>
          <main id="contenido" className="mx-auto max-w-6xl px-4 py-6">
            {children}
          </main>
        </ApiProvider>
      </body>
    </html>
  );
}
