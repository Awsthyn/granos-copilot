import Link from "next/link";

const SECCIONES = [
  {
    href: "/chat",
    titulo: "Asistente",
    texto: "Preguntá precios, mermas, lo vendido por un productor o un escenario de cobertura.",
  },
  {
    href: "/informes",
    titulo: "Informes diarios",
    texto: "El informe de mercado que reciben los productores, día por día.",
  },
  {
    href: "/bandeja",
    titulo: "Bandeja de confirmaciones",
    texto: "Revisá lo que se extrajo de cada PDF o mail antes de cargarlo.",
  },
  {
    href: "/uso",
    titulo: "Uso y calidad",
    texto: "Cuánto se usa, qué tan útil resulta y cuánto cuesta.",
  },
] as const;

export default function Home() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Copiloto de la mesa comercial</h1>
        <p className="mt-1 text-stone-700">
          Prototipo con IA para una corredora de granos ficticia. Nada de lo que muestra es una
          recomendación de compra, venta o cobertura.
        </p>
      </div>
      <ul className="grid gap-3 sm:grid-cols-2">
        {SECCIONES.map((s) => (
          <li key={s.href}>
            <Link
              href={s.href}
              className="block h-full rounded-lg border border-stone-200 bg-white p-4 hover:border-stone-400"
            >
              <h2 className="font-semibold">{s.titulo}</h2>
              <p className="mt-1 text-sm text-stone-700">{s.texto}</p>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
