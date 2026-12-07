"use client";

import { useEffect, useRef, useState } from "react";

import { ErrorBox } from "@/components/server-status";
import { API_URL, apiFetch, messageOf, postJson } from "@/lib/api";

import type { CampoValidado, Confianza, ExtraccionDetalle, ProductorEncontrado } from "./types";

type Campo =
  | "grano"
  | "tipo_operacion"
  | "toneladas"
  | "precio"
  | "moneda"
  | "fecha_cierre"
  | "entrega_desde"
  | "entrega_hasta"
  | "condiciones";

type Option = { value: string; label: string };

const CAMPOS: { name: Campo; label: string; kind: "select" | "number" | "date" | "text"; options?: Option[] }[] = [
  {
    name: "grano",
    label: "Grano",
    kind: "select",
    options: [
      { value: "soja", label: "Soja" },
      { value: "maiz", label: "Maíz" },
      { value: "trigo", label: "Trigo" },
      { value: "girasol", label: "Girasol" },
    ],
  },
  {
    name: "tipo_operacion",
    label: "Tipo de operación",
    kind: "select",
    options: [
      { value: "venta_disponible", label: "Venta disponible" },
      { value: "venta_forward", label: "Venta forward" },
      { value: "a_fijar", label: "A fijar" },
    ],
  },
  { name: "toneladas", label: "Toneladas", kind: "number" },
  { name: "precio", label: "Precio por tonelada", kind: "number" },
  {
    name: "moneda",
    label: "Moneda",
    kind: "select",
    options: [
      { value: "USD", label: "USD" },
      { value: "ARS", label: "ARS" },
    ],
  },
  { name: "fecha_cierre", label: "Fecha de cierre", kind: "date" },
  { name: "entrega_desde", label: "Entrega desde", kind: "date" },
  { name: "entrega_hasta", label: "Entrega hasta", kind: "date" },
  { name: "condiciones", label: "Condiciones", kind: "text" },
];

const REVISOR_KEY = "granos.revisor";

const CONFIANZA_STYLE: Record<Confianza, string> = {
  alta: "border-stone-300",
  media: "border-amber-500 ring-2 ring-amber-200",
  baja: "border-red-600 ring-2 ring-red-200",
};

export function Revision({
  id,
  onResolved,
}: {
  id: string;
  onResolved: (id: string, message: string) => void;
}) {
  const [detalle, setDetalle] = useState<ExtraccionDetalle | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<ExtraccionDetalle>(`/extractions/${id}`, { signal: controller.signal })
      .then(setDetalle)
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(err));
      });
    return () => controller.abort();
  }, [id]);

  if (error) return <ErrorBox message={error} />;
  if (!detalle) return <p className="text-stone-600">Cargando…</p>;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Documento detalle={detalle} />
      <Formulario detalle={detalle} onResolved={onResolved} />
    </div>
  );
}

function Documento({ detalle }: { detalle: ExtraccionDetalle }) {
  const pdfUrl = `${API_URL}/extractions/${detalle.id}/pdf`;
  return (
    <section aria-labelledby="documento" className="min-w-0 rounded-lg border border-stone-200 bg-white p-3">
      <h2 id="documento" className="mb-2 font-semibold">
        {detalle.origen === "pdf" ? `Documento: ${detalle.archivo_nombre ?? "PDF"}` : "Mail recibido"}
      </h2>
      {detalle.tiene_pdf ? (
        <>
          <iframe
            src={pdfUrl}
            title="Documento original en PDF"
            className="hidden h-[70vh] w-full rounded border border-stone-200 sm:block"
          />
          <p className="mt-2 text-sm">
            <a href={pdfUrl} target="_blank" rel="noreferrer" className="underline">
              Abrir el PDF en otra pestaña
            </a>
          </p>
          <details className="mt-2 text-sm">
            <summary className="cursor-pointer text-stone-700">Texto que leyó la IA</summary>
            <pre className="mt-1 whitespace-pre-wrap font-sans text-stone-800">{detalle.texto_fuente}</pre>
          </details>
        </>
      ) : (
        <pre className="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded bg-stone-50 p-3 font-sans text-sm">
          {detalle.texto_fuente}
        </pre>
      )}
    </section>
  );
}

function initialValues(detalle: ExtraccionDetalle): Record<Campo, string> {
  const values = {} as Record<Campo, string>;
  for (const { name } of CAMPOS) values[name] = detalle.resultado.campos[name]?.valor ?? "";
  return values;
}

function Formulario({
  detalle,
  onResolved,
}: {
  detalle: ExtraccionDetalle;
  onResolved: (id: string, message: string) => void;
}) {
  const { resultado } = detalle;
  const [values, setValues] = useState(() => initialValues(detalle));
  const [productor, setProductor] = useState<{ id: string; nombre: string } | null>(
    resultado.productor.id && resultado.productor.razon_social
      ? { id: resultado.productor.id, nombre: resultado.productor.razon_social }
      : null,
  );
  // Rendered only in the browser (after the extraction loads), so localStorage is available.
  const [revisor, setRevisor] = useState(() => window.localStorage.getItem(REVISOR_KEY) ?? "");
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState("");
  const approveRef = useRef<() => void>(() => {});

  const documentAlerts = resultado.alertas.filter((a) => a.campo === null);
  const fieldAlerts = (campo: string) => resultado.alertas.filter((a) => a.campo === campo);

  function rememberRevisor(): string | null {
    const name = revisor.trim();
    if (!name) {
      setError("Completá quién revisa.");
      document.getElementById("revisor")?.focus();
      return null;
    }
    window.localStorage.setItem(REVISOR_KEY, name);
    return name;
  }

  async function approve() {
    if (enviando) return;
    const name = rememberRevisor();
    if (!name) return;
    if (!productor) {
      setError("Elegí el productor.");
      document.getElementById("productor-buscar")?.focus();
      return;
    }
    setEnviando(true);
    setError("");
    try {
      const body = {
        revisado_por: name,
        productor_id: productor.id,
        ...values,
        precio: values.precio.trim() || null,
        condiciones: values.condiciones.trim() || null,
      };
      const result = await postJson<{ campos_corregidos: string[] }>(
        `/extractions/${detalle.id}/approve`,
        body,
      );
      const n = result.campos_corregidos.length;
      onResolved(
        detalle.id,
        `Aprobada y cargada como operación${n ? ` (${n} ${n === 1 ? "campo corregido" : "campos corregidos"})` : ""}.`,
      );
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setEnviando(false);
    }
  }

  async function reject() {
    const name = rememberRevisor();
    if (!name) return;
    if (!motivo.trim()) {
      setError("Escribí el motivo del rechazo.");
      document.getElementById("motivo")?.focus();
      return;
    }
    setEnviando(true);
    setError("");
    try {
      await postJson(`/extractions/${detalle.id}/reject`, {
        revisado_por: name,
        motivo: motivo.trim(),
      });
      onResolved(detalle.id, "Rechazada. No se cargó ninguna operación.");
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setEnviando(false);
    }
  }

  useEffect(() => {
    approveRef.current = () => void approve();
  });
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        approveRef.current();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <section aria-labelledby="propuesta" className="min-w-0 rounded-lg border border-stone-200 bg-white p-3">
      <h2 id="propuesta" className="font-semibold">
        Datos propuestos
      </h2>
      <p className="mb-3 text-xs text-stone-600">
        <span className="mr-2 inline-block rounded border-2 border-amber-500 px-1">confianza media</span>
        <span className="inline-block rounded border-2 border-red-600 px-1">confianza baja o vacío</span>
      </p>

      {resultado.error && (
        <ErrorBox message="La IA no pudo leer este documento: cargá los datos a mano." />
      )}
      {documentAlerts.length > 0 && (
        <ul className="mb-3 space-y-1">
          {documentAlerts.map((a, i) => (
            <li
              key={i}
              role="alert"
              className={`rounded-md border p-2 text-sm ${
                a.codigo === "posible_inyeccion"
                  ? "border-red-400 bg-red-50 text-red-900"
                  : "border-amber-300 bg-amber-50 text-amber-950"
              }`}
            >
              {a.codigo === "posible_inyeccion" && <strong>Atención: </strong>}
              {a.mensaje}
            </li>
          ))}
        </ul>
      )}

      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          void approve();
        }}
      >
        <ProductorField
          campo={resultado.campos.productor}
          candidatos={resultado.productor.candidatos}
          alertas={fieldAlerts("productor").map((a) => a.mensaje)}
          value={productor}
          onChange={setProductor}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          {CAMPOS.map((def) => (
            <Field
              key={def.name}
              def={def}
              campo={resultado.campos[def.name]}
              alertas={fieldAlerts(def.name).map((a) => a.mensaje)}
              value={values[def.name]}
              onChange={(v) => setValues((all) => ({ ...all, [def.name]: v }))}
            />
          ))}
        </div>

        <div>
          <label htmlFor="revisor" className="block text-sm font-medium">
            Revisado por
          </label>
          <input
            id="revisor"
            value={revisor}
            onChange={(e) => setRevisor(e.target.value)}
            maxLength={120}
            autoComplete="name"
            className="mt-1 w-full rounded-md border border-stone-300 px-2 py-1.5"
          />
        </div>

        {error && (
          <p role="alert" className="text-sm text-red-800">
            {error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={enviando}
            aria-keyshortcuts="Control+Enter Meta+Enter"
            className="rounded-md bg-green-800 px-4 py-2 font-medium text-white disabled:opacity-50"
          >
            Aprobar y cargar
          </button>
          <span className="text-xs text-stone-600">
            Atajo: <kbd className="rounded border px-1">Ctrl</kbd> +{" "}
            <kbd className="rounded border px-1">Enter</kbd>
          </span>
        </div>
      </form>

      <details className="mt-4 border-t border-stone-100 pt-3">
        <summary className="cursor-pointer text-sm font-medium text-red-900">Rechazar</summary>
        <div className="mt-2 space-y-2">
          <label htmlFor="motivo" className="block text-sm font-medium">
            Motivo del rechazo
          </label>
          <textarea
            id="motivo"
            value={motivo}
            onChange={(e) => setMotivo(e.target.value)}
            maxLength={1000}
            rows={2}
            className="w-full rounded-md border border-stone-300 p-2 text-sm"
          />
          <button
            type="button"
            disabled={enviando}
            onClick={() => void reject()}
            className="rounded-md border border-red-800 px-3 py-1.5 text-sm font-medium text-red-900 disabled:opacity-50"
          >
            Rechazar
          </button>
        </div>
      </details>
    </section>
  );
}

function confianzaDe(campo: CampoValidado | undefined, value: string): Confianza {
  if (!campo) return "baja";
  if (campo.valor === null) return value ? "alta" : "baja"; // empty until the reviewer fills it
  return campo.confianza;
}

/** Wrapper that highlights doubtful fields and shows the evidence on hover or focus. */
function Evidence({
  id,
  campo,
  alertas,
  confianza,
  className = "",
  children,
}: {
  id: string;
  campo: CampoValidado | undefined;
  alertas: string[];
  confianza: Confianza;
  className?: string;
  children: React.ReactNode;
}) {
  const evidencia = campo?.evidencia
    ? `Del documento: “${campo.evidencia}”`
    : "El documento no trae este dato (o la IA no lo pudo respaldar).";
  return (
    <div className={`group relative ${className}`}>
      {children}
      <p id={`${id}-evidencia`} className="sr-only">
        {evidencia}
      </p>
      {confianza !== "alta" && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute left-0 top-full z-10 mt-1 hidden w-72 max-w-[85vw] rounded-md bg-stone-900 p-2 text-xs text-white shadow-lg group-hover:block group-focus-within:block"
        >
          {evidencia}
        </div>
      )}
      {alertas.map((mensaje, i) => (
        <p key={i} className="mt-1 text-xs text-amber-950">
          {mensaje}
        </p>
      ))}
    </div>
  );
}

function Field({
  def,
  campo,
  alertas,
  value,
  onChange,
}: {
  def: (typeof CAMPOS)[number];
  campo: CampoValidado | undefined;
  alertas: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  const id = `campo-${def.name}`;
  const confianza = confianzaDe(campo, value);
  const style = `mt-1 w-full rounded-md border px-2 py-1.5 ${CONFIANZA_STYLE[confianza]}`;
  const describedBy = `${id}-evidencia`;
  return (
    // Free text (condiciones) spans both columns: half width cut sentences after a few words.
    <Evidence
      id={id}
      campo={campo}
      alertas={alertas}
      confianza={confianza}
      className={def.kind === "text" ? "sm:col-span-2" : ""}
    >
      <label htmlFor={id} className="block text-sm font-medium">
        {def.label}
        {confianza !== "alta" && (
          <span className="ml-1 text-xs font-normal text-stone-600">
            (confianza {confianza})
          </span>
        )}
      </label>
      {def.kind === "select" ? (
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={describedBy} className={style}>
          <option value="">—</option>
          {def.options?.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : def.kind === "text" ? (
        <textarea id={id} value={value} rows={3} onChange={(e) => onChange(e.target.value)} aria-describedby={describedBy} className={style} />
      ) : (
        <input
          id={id}
          type={def.kind === "date" ? "date" : "text"}
          inputMode={def.kind === "number" ? "decimal" : undefined}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={describedBy}
          className={style}
        />
      )}
    </Evidence>
  );
}

function ProductorField({
  campo,
  candidatos,
  alertas,
  value,
  onChange,
}: {
  campo: CampoValidado | undefined;
  candidatos: { id: string; razon_social: string }[];
  alertas: string[];
  value: { id: string; nombre: string } | null;
  onChange: (value: { id: string; nombre: string } | null) => void;
}) {
  const [busqueda, setBusqueda] = useState("");
  const [resultados, setResultados] = useState<ProductorEncontrado[]>([]);
  const [buscando, setBuscando] = useState(false);
  const confianza: Confianza = value ? (campo?.confianza ?? "alta") : "baja";

  async function buscar() {
    if (busqueda.trim().length < 2) return;
    setBuscando(true);
    try {
      setResultados(
        await apiFetch<ProductorEncontrado[]>(`/productores?q=${encodeURIComponent(busqueda.trim())}`),
      );
    } catch {
      setResultados([]);
    } finally {
      setBuscando(false);
    }
  }

  const opciones = [
    ...candidatos.map((c) => ({ id: c.id, nombre: c.razon_social })),
    ...resultados
      .filter((r) => !candidatos.some((c) => c.id === r.id))
      .map((r) => ({ id: r.id, nombre: `${r.razon_social} (${r.localidad})` })),
  ];

  return (
    <Evidence id="campo-productor" campo={campo} alertas={alertas} confianza={confianza}>
      <fieldset aria-describedby="campo-productor-evidencia">
        <legend className="text-sm font-medium">
          Productor
          {confianza !== "alta" && (
            <span className="ml-1 text-xs font-normal text-stone-600">(confianza {confianza})</span>
          )}
        </legend>
        <p className={`mt-1 rounded-md border px-2 py-1.5 ${CONFIANZA_STYLE[confianza]}`}>
          {value ? value.nombre : <span className="text-stone-600">Sin elegir</span>}
          {campo?.valor && (
            <span className="block text-xs text-stone-600">En el documento: “{campo.valor}”</span>
          )}
        </p>
        {opciones.length > 0 && (
          <div className="mt-2">
            <label htmlFor="productor-opciones" className="block text-xs text-stone-700">
              Elegí entre los candidatos
            </label>
            <select
              id="productor-opciones"
              value={value?.id ?? ""}
              onChange={(e) => {
                const elegido = opciones.find((o) => o.id === e.target.value);
                onChange(elegido ?? null);
              }}
              className="mt-1 w-full rounded-md border border-stone-300 px-2 py-1.5"
            >
              <option value="">—</option>
              {opciones.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.nombre}
                </option>
              ))}
            </select>
          </div>
        )}
        <div className="mt-2 flex gap-2">
          <label htmlFor="productor-buscar" className="sr-only">
            Buscar productor por nombre
          </label>
          <input
            id="productor-buscar"
            value={busqueda}
            placeholder="Buscar otro productor…"
            onChange={(e) => setBusqueda(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
                e.preventDefault();
                void buscar();
              }
            }}
            className="min-w-0 flex-1 rounded-md border border-stone-300 px-2 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => void buscar()}
            disabled={buscando}
            className="rounded-md border border-stone-300 px-3 text-sm disabled:opacity-50"
          >
            Buscar
          </button>
        </div>
      </fieldset>
    </Evidence>
  );
}
