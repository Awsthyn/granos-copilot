// Dates and numbers the Argentine way, in the brokerage's time zone.

const TZ = "America/Argentina/Buenos_Aires";

/** "2026-12-07" (a calendar date) -> "lunes 7 de diciembre de 2026". */
export function fechaLarga(isoDate: string): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Intl.DateTimeFormat("es-AR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

/** "2026-12-07" -> "7/12". */
export function fechaCorta(isoDate: string): string {
  const [, m, d] = isoDate.split("-").map(Number);
  return `${d}/${m}`;
}

/** A timestamp -> "7/12/2026 14:05" in Buenos Aires time. */
export function fechaHora(timestamp: string): string {
  return new Intl.DateTimeFormat("es-AR", {
    dateStyle: "short",
    timeStyle: "short",
    timeZone: TZ,
  }).format(new Date(timestamp));
}

export function numero(value: number, decimals = 0): string {
  return new Intl.NumberFormat("es-AR", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}
