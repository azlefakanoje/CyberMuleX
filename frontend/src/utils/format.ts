const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const NAIVE_ISO = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/;

/**
 * Formats a timestamp exactly as recorded by the backend ("2026-12-18T03:17:00" → "18 Dec 2026, 03:17").
 * Database timestamps carry no timezone, so they are formatted from the string itself rather than
 * converted through Date (which would shift them into the browser's timezone).
 */
export function formatRecordedDateTime(value: string | null | undefined, withSeconds = false): string {
  if (!value) return "—";
  const m = NAIVE_ISO.exec(value);
  if (!m) return value;
  const [, year, month, day, hh, mm, ss] = m;
  const monthName = MONTHS[Number(month) - 1];
  if (!monthName) return value;
  const time = withSeconds && ss ? `${hh}:${mm}:${ss}` : `${hh}:${mm}`;
  return `${Number(day)} ${monthName} ${year}, ${time}`;
}

/** Formats an absolute instant (epoch ms) in the viewer's local time, e.g. session expiry. */
export function formatLocalClock(epochMs: number, locale?: string): string {
  return new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" }).format(new Date(epochMs));
}

/** "3 h 12 min", "45 min", "less than a minute" — remaining time until an epoch-ms instant. */
export function formatRemaining(untilEpochMs: number, now: number = Date.now()): string {
  const totalMinutes = Math.floor((untilEpochMs - now) / 60_000);
  if (totalMinutes < 1) return "less than a minute";
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) return `${minutes} min`;
  return minutes === 0 ? `${hours} h` : `${hours} h ${minutes} min`;
}

/** "lead_investigator" → "Lead investigator". */
export function formatRole(role: string): string {
  const words = role.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : role;
}

const INR = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const COUNT = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const PERCENT = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const SCORE = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function finite(value: number): boolean {
  return typeof value === "number" && Number.isFinite(value);
}

/** 4204131.37 → "₹42,04,131.37" (Indian digit grouping). */
export function formatInr(value: number): string {
  return finite(value) ? INR.format(value) : "—";
}

/** 123456 → "1,23,456". */
export function formatCount(value: number): string {
  return finite(value) ? COUNT.format(value) : "—";
}

/** A percentage value as given (0–100) → "12.12%"; never rescales or invents precision. */
export function formatPercent(value: number): string {
  return finite(value) ? `${PERCENT.format(value)}%` : "—";
}

/** Risk score with two decimals: 97.6 → "97.60". */
export function formatScore(value: number): string {
  return finite(value) ? SCORE.format(value) : "—";
}

/** Share of `part` in `total` as a percentage (0 when total is 0), for client-side breakdowns of real counts. */
export function sharePercent(part: number, total: number): number {
  return total > 0 ? (100 * part) / total : 0;
}

/** Viewer's local calendar date of an instant, as "YYYY-MM-DD" (for <time dateTime>). */
export function toLocalIsoDate(epochMs: number): string {
  const d = new Date(epochMs);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Viewer's local date, e.g. "Mon, 21 Dec 2026" (en-IN style). */
export function formatLocalDate(epochMs: number, locale = "en-IN"): string {
  return new Intl.DateTimeFormat(locale, { weekday: "short", day: "numeric", month: "short", year: "numeric" }).format(
    new Date(epochMs),
  );
}
