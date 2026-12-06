// The agent's tool calls, told in plain language for the "what is it doing" line in /chat.

const GRANOS: Record<string, string> = {
  soja: "soja",
  maiz: "maíz",
  trigo: "trigo",
  girasol: "girasol",
  "soja 1ra": "soja de primera",
  "soja 2da": "soja de segunda",
};

function grano(value: unknown): string | null {
  return typeof value === "string" ? (GRANOS[value] ?? value) : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

/** "Consultando precios de soja…" for get_prices({grano: "soja"}); a generic line otherwise. */
export function humanStep(tool: string, args: Record<string, unknown> = {}): string {
  const g = grano(args.grano);
  switch (tool) {
    case "get_prices":
      return g ? `Consultando precios de ${g}…` : "Consultando precios…";
    case "get_position": {
      const productor = text(args.productor);
      return productor
        ? `Buscando lo vendido por ${productor}…`
        : "Buscando la posición del productor…";
    }
    case "calc_merma":
      return g ? `Calculando merma de ${g}…` : "Calculando merma…";
    case "simulate_hedge":
      return g
        ? `Armando un escenario de cobertura de ${g}…`
        : "Armando un escenario de cobertura…";
    case "search_normas":
      return g ? `Buscando en las normas de ${g}…` : "Buscando en las normas…";
    case "campaign_stats": {
      const cultivo = grano(args.cultivo);
      return cultivo
        ? `Consultando estimaciones de campaña de ${cultivo}…`
        : "Consultando estimaciones de campaña…";
    }
    default:
      return "Consultando…";
  }
}
