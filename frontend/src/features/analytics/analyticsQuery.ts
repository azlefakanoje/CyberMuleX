/**
 * URL <-> state <-> API mapping for the intelligence dashboard filters. Every value is validated
 * against what GET /api/dashboard/analytics accepts, so a hand-edited URL never causes a 422.
 */
import type { QueryValue } from "../../api/client";
import type { RecommendedAction, Severity } from "../../api/types";
import { CASE_STATUSES } from "../../domain/caseStatus";

export const ANALYTICS_SEVERITIES: readonly Severity[] = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
export const ANALYTICS_CATEGORIES: readonly RecommendedAction[] = ["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"];
export const ANALYTICS_STATUSES: readonly string[] = CASE_STATUSES;

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export interface AnalyticsQuery {
  from: string | null;
  to: string | null;
  severities: string[];
  statuses: string[];
  categories: string[];
}

export const EMPTY_ANALYTICS_QUERY: AnalyticsQuery = { from: null, to: null, severities: [], statuses: [], categories: [] };

export function isValidIsoDate(value: string): boolean {
  if (!ISO_DATE.test(value)) return false;
  const d = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === value;
}

function pick(params: URLSearchParams, key: string, allowed: readonly string[]): string[] {
  const wanted = new Set(params.getAll(key));
  return allowed.filter((v) => wanted.has(v)); // canonical order, duplicates and unknowns dropped
}

export function parseAnalyticsQuery(params: URLSearchParams): AnalyticsQuery {
  let from = params.get("from");
  let to = params.get("to");
  from = from && isValidIsoDate(from) ? from : null;
  to = to && isValidIsoDate(to) ? to : null;
  if (from && to && from > to) [from, to] = [to, from];
  return {
    from,
    to,
    severities: pick(params, "severity", ANALYTICS_SEVERITIES),
    statuses: pick(params, "status", ANALYTICS_STATUSES),
    categories: pick(params, "category", ANALYTICS_CATEGORIES),
  };
}

export function serializeAnalyticsQuery(q: AnalyticsQuery): URLSearchParams {
  const params = new URLSearchParams();
  if (q.from) params.set("from", q.from);
  if (q.to) params.set("to", q.to);
  q.severities.forEach((v) => params.append("severity", v));
  q.statuses.forEach((v) => params.append("status", v));
  q.categories.forEach((v) => params.append("category", v));
  return params;
}

export function toAnalyticsApiQuery(q: AnalyticsQuery): Record<string, QueryValue> {
  return {
    date_from: q.from,
    date_to: q.to,
    severity: q.severities,
    status: q.statuses,
    risk_category: q.categories,
  };
}

export function hasAnalyticsFilters(q: AnalyticsQuery): boolean {
  return Boolean(q.from || q.to || q.severities.length || q.statuses.length || q.categories.length);
}

/** Toggle a value in a multi-select, keeping the canonical order. */
export function toggleValue(selected: string[], value: string, order: readonly string[]): string[] {
  const next = new Set(selected);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return order.filter((v) => next.has(v));
}

/** ISO date `days` before/after an ISO date (UTC calendar arithmetic, no timezone involved). */
export function shiftIsoDate(value: string, days: number): string {
  const d = new Date(`${value}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
