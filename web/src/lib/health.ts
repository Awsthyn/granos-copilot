// Polls the API's /health until it answers or a deadline passes.
// Render Free puts the API to sleep when idle: the first request can take close to a
// minute while the instance boots, and may fail fast in between, so we retry.

export type HealthStatus = "checking" | "waking" | "ok" | "error";

/** After this long without an answer, the UI tells the user the server is waking up. */
export const WAKE_HINT_MS = 3_000;
/** Total time we keep trying before giving up. */
export const HEALTH_DEADLINE_MS = 90_000;
/** Timeout of a single /health request. */
export const ATTEMPT_TIMEOUT_MS = 30_000;
/** Pause between failed attempts. */
export const RETRY_PAUSE_MS = 3_000;

type HealthBody = { status?: unknown };

async function attempt(url: string, signal: AbortSignal): Promise<boolean> {
  const timeout = AbortSignal.timeout(ATTEMPT_TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      cache: "no-store",
      signal: AbortSignal.any([signal, timeout]),
    });
    if (!response.ok) return false;
    const body = (await response.json()) as HealthBody;
    return body.status === "ok";
  } catch (error) {
    if (signal.aborted) throw error;
    return false; // network error, timeout or invalid JSON: retry
  }
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(signal.reason);
      },
      { once: true },
    );
  });
}

/** Resolves true once /health answers {"status": "ok"}, false after the deadline. */
export async function waitForHealth(apiUrl: string, signal: AbortSignal): Promise<boolean> {
  const url = `${apiUrl.replace(/\/+$/, "")}/health`;
  const deadline = Date.now() + HEALTH_DEADLINE_MS;
  while (Date.now() < deadline) {
    if (await attempt(url, signal)) return true;
    await pause(RETRY_PAUSE_MS, signal);
  }
  return false;
}
