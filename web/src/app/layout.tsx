import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "granos-copilot",
  description:
    "Prototipo de copiloto con IA para la mesa comercial de una corredora de granos ficticia.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="es-AR">
      <body>{children}</body>
    </html>
  );
}
