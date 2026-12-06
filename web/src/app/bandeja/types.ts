// Shapes of the /extractions API (see app/routers/extractions.py and app/extraction/schema.py).

export type Confianza = "alta" | "media" | "baja";

export type CampoValidado = {
  valor: string | null;
  evidencia: string | null;
  confianza: Confianza;
  valor_modelo: string | null;
  alertas: string[];
};

export type Alerta = { codigo: string; campo: string | null; mensaje: string };

export type Candidato = { id: string; razon_social: string; match: string };

export type Resultado = {
  campos: Record<string, CampoValidado>;
  productor: {
    estado: "resuelto" | "ambiguo" | "no_encontrado" | "sin_dato";
    id: string | null;
    razon_social: string | null;
    candidatos: Candidato[];
  };
  alertas: Alerta[];
  error: string | null;
};

export type ExtraccionResumen = {
  id: string;
  created_at: string;
  origen: "pdf" | "mail";
  archivo_nombre: string | null;
  estado: string;
  productor: string | null;
  alertas: number;
};

export type ExtraccionDetalle = Omit<ExtraccionResumen, "productor" | "alertas"> & {
  texto_fuente: string;
  resultado: Resultado;
  tiene_pdf: boolean;
};

export type ProductorEncontrado = {
  id: string;
  razon_social: string;
  localidad: string;
  provincia: string;
  match: string;
};
