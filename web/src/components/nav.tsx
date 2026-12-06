"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/chat", label: "Asistente" },
  { href: "/informes", label: "Informes" },
  { href: "/bandeja", label: "Bandeja" },
  { href: "/uso", label: "Uso" },
] as const;

export function Nav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Secciones" className="flex flex-wrap gap-1">
      {LINKS.map(({ href, label }) => {
        const active = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              active ? "bg-stone-900 text-white" : "text-stone-700 hover:bg-stone-200"
            }`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
