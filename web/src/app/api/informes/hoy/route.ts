// POST /api/informes/hoy: generates (or returns) today's brief. Runs on the server so the
// bearer token stays here: BRIEF_API_TOKEN is not NEXT_PUBLIC_, so it is never inlined into
// the browser bundle. The page wakes the API first, so this call does not wait a cold start.

export const maxDuration = 60;

const TIMEOUT_MS = 55_000;

function json(status: number, body: Record<string, unknown>): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(): Promise<Response> {
  const apiUrl = (process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
  const token = process.env.BRIEF_API_TOKEN;
  if (!apiUrl || !token) {
    return json(503, {
      detail: "Falta configurar API_URL o BRIEF_API_TOKEN en el servidor de la web.",
    });
  }

  let response: Response;
  try {
    response = await fetch(`${apiUrl}/brief/daily`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    return json(504, {
      detail: "El servidor no respondió a tiempo. Puede estar despertando: probá de nuevo.",
    });
  }

  if (response.status === 401) {
    return json(502, { detail: "El token del servidor de la web no coincide con el de la API." });
  }
  if (!response.ok) {
    let detail = "No se pudo generar el informe.";
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (body.detail === "no prices loaded; run the ingestion first") {
        detail = "No hay precios cargados: primero hay que correr la carga de datos.";
      }
    } catch {
      // keep the generic message
    }
    return json(response.status === 429 ? 429 : 502, { detail });
  }

  const brief = (await response.json()) as {
    brief_date: string;
    cached: boolean;
    fallback: boolean;
  };
  // Only what the page needs: the token and the rest of the response stay on the server.
  return json(200, {
    brief_date: brief.brief_date,
    cached: brief.cached,
    fallback: brief.fallback,
  });
}
