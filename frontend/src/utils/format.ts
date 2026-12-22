const NAIVE_ISO = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?$/;
const HAS_OFFSET = /(?:[zZ]|[+-]\d{2}:?\d{2})$/;

/**
 * Naive timestamps in the case data (cases, events, logins, transactions, graph artifacts) are
 * bank-local wall-clock time: Indian Standard Time, UTC+05:30, which has no daylight saving.
 * Workflow records (notes, activity, session expiry) carry an explicit offset instead.
 */
export const CASE_DATA_UTC_OFFSET_MINUTES = 330;

/** How to read a timestamp without an offset: case data (IST) or a UTC database default. */
export type NaiveZone = "case-data" | "utc";

/** Epoch milliseconds of a backend timestamp, or null when it cannot be read. */
export function parseTimestamp(value: string | null | undefined, naiveZone: NaiveZone = "case-data"): number | null {
  if (!value) return null;
  const text = value.trim();
  if (HAS_OFFSET.test(text)) {
    const ms = Date.parse(text);
    return Number.isNaN(ms) ? null : ms;
  }
  const m = NAIVE_ISO.exec(text);
  if (!m) return null;
  const [, y, mo, d, hh, mm, ss, frac] = m;
  const parts = [Number(y), Number(mo) - 1, Number(d), Number(hh), Number(mm), Number(ss ?? 0)] as const;
  const ms = Date.UTC(...parts, Number((frac ?? "0").padEnd(3, "0").slice(0, 3)));
  // Reject out-of-range fields (e.g. month 13) instead of letting Date roll them over.
  const check = new Date(ms);
  if (
    check.getUTCFullYear() !== parts[0] ||
    check.getUTCMonth() !== parts[1] ||
    check.getUTCDate() !== parts[2] ||
    check.getUTCHours() !== parts[3] ||
    check.getUTCMinutes() !== parts[4] ||
    check.getUTCSeconds() !== parts[5]
  ) {
    return null;
  }
  return naiveZone === "utc" ? ms : ms - CASE_DATA_UTC_OFFSET_MINUTES * 60_000;
}

export interface DateTimeOptions {
  withSeconds?: boolean;
  naiveZone?: NaiveZone;
  /** IANA zone to display in; defaults to the viewer's local time zone. */
  timeZone?: string;
  locale?: string;
}

export interface FormattedDateTime {
  /** "18 Dec 2026, 03:17" in the display time zone. */
  text: string;
  /** Short zone name for the display time zone at that instant, e.g. "IST", "UTC", "GMT-5". */
  zone: string;
  /** Unambiguous ISO-8601 instant for <time dateTime>. */
  iso: string;
  /** Long form for tooltips/screen readers, e.g. "Friday, 18 December 2026 at 3:17:00 am IST". */
  full: string;
}

export function describeDateTime(value: string | null | undefined, options: DateTimeOptions = {}): FormattedDateTime | null {
  const { withSeconds = false, naiveZone = "case-data", timeZone, locale = "en-IN" } = options;
  const ms = parseTimestamp(value, naiveZone);
  if (ms === null) return null;
  const date = new Date(ms);
  const text = new Intl.DateTimeFormat(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    ...(withSeconds ? { second: "2-digit" as const } : {}),
    hourCycle: "h23",
    timeZone,
  }).format(date);
  const zone =
    new Intl.DateTimeFormat(locale, { timeZone, timeZoneName: "short" }).formatToParts(date).find((p) => p.type === "timeZoneName")
      ?.value ?? "";
  const full = new Intl.DateTimeFormat(locale, { dateStyle: "full", timeStyle: "long", timeZone }).format(date);
  return { text, zone, iso: date.toISOString(), full };
}

/**
 * A backend timestamp in the viewer's local time zone, e.g. "18 Dec 2026, 03:17" (no zone label;
 * use describeDateTime or the DateTime component when the zone must be shown). Values that cannot
 * be read are returned unchanged; missing values as "—".
 */
export function formatRecordedDateTime(value: string | null | undefined, withSeconds = false, options: DateTimeOptions = {}): string {
  if (!value) return "—";
  return describeDateTime(value, { ...options, withSeconds })?.text ?? value;
}

/** The same with its zone label: "18 Dec 2026, 03:17 IST" (for plain-text contexts). */
export function formatDateTimeWithZone(value: string | null | undefined, options: DateTimeOptions = {}): string {
  if (!value) return "—";
  const d = describeDateTime(value, options);
  return d ? `${d.text} ${d.zone}`.trim() : value;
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

/**
 * Timezone-aware ISO instant (e.g. "2026-12-22T09:05:00Z") in the viewer's local time:
 * "22 Dec 2026, 14:35". Used for workflow records, which the backend stores in UTC.
 */
export function formatInstant(value: string | null | undefined, locale = "en-IN", timeZone?: string): string {
  if (!value) return "—";
  return describeDateTime(value, { locale, timeZone })?.text ?? value;
}
