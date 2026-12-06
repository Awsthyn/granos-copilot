// Calls to the FastAPI backend from the browser, with errors people can understand.

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

export type ApiErrorKind =
  | "quota" // the LLM provider's free quota ran out
  | "rate_limit" // too many requests from this connection
  | "offline" // the server did not answer (asleep, network)
  | "not_found"
  | "conflict"
  | "invalid"
  | "server";

export const ERROR_MESSAGES: Record<ApiErrorKind, string> = {
  quota:
    "Se agotó la cuota gratuita de Gemini por ahora. Probá de nuevo en unos minutos; si es la cuota diaria, mañana.",
  rate_limit: "Hiciste muchas consultas seguidas. Esperá un rato y probá de nuevo.",
  offline:
    "No pudimos conectar con el servidor. Puede estar despertando (tarda ~1 minuto) o sin conexión.",
  not_found: "No encontramos lo que buscabas; puede que ya no exista.",
  conflict: "Esto ya fue resuelto por otra persona o en otra pestaña.",
  invalid: "Hay datos inválidos en el pedido.",
  server: "El servidor tuvo un problema. Probá de nuevo en un rato.",
};

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | undefined;

  constructor(kind: ApiErrorKind, message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }
}

/** FastAPI puts the reason in `detail`: a string, or a list of validation errors. */
export function detailText(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        item && typeof item === "object" && "msg" in item ? String(item.msg) : null,
      )
      .filter((m): m is string => Boolean(m));
    return messages.length ? messages.join("; ") : null;
  }
  return null;
}

/** Maps an HTTP status (+ the API's detail) to a kind and a message for the UI. */
export function errorFor(status: number, detail: unknown): ApiError {
  const text = detailText(detail);
  if (status === 429) {
    const quota = text?.toLowerCase().includes("cuota") ?? false;
    const kind = quota ? "quota" : "rate_limit";
    return new ApiError(kind, ERROR_MESSAGES[kind], status);
  }
  if (status === 404) return new ApiError("not_found", text ?? ERROR_MESSAGES.not_found, status);
  if (status === 409) return new ApiError("conflict", ERROR_MESSAGES.conflict, status);
  if (status === 413 || status === 415 || status === 422) {
    return new ApiError("invalid", text ?? ERROR_MESSAGES.invalid, status);
  }
  if (status === 502 || status === 503 || status === 504) {
    return new ApiError("server", text ?? ERROR_MESSAGES.server, status);
  }
  return new ApiError("server", ERROR_MESSAGES.server, status);
}

async function readDetail(response: Response): Promise<unknown> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return body.detail;
  } catch {
    return null;
  }
}

/** fetch() against the API: throws ApiError, returns parsed JSON (or null for 204). */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError("offline", ERROR_MESSAGES.offline);
  }
  if (!response.ok) throw errorFor(response.status, await readDetail(response));
  if (response.status === 204) return null as T;
  return (await response.json()) as T;
}

export function postJson<T>(path: string, body: unknown, init?: RequestInit): Promise<T> {
  return apiFetch<T>(path, {
    ...init,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return ERROR_MESSAGES.server;
}
