import { apiRequest, type QueryValue } from "./client";
import type { CaseListItem, CaseListResponse } from "./types";

/** GET /api/cases — one page of cases (backend: limit 1–200, offset ≥ 0). */
export function fetchCases(query: Record<string, QueryValue>, signal?: AbortSignal): Promise<CaseListResponse> {
  return apiRequest<CaseListResponse>("/api/cases", { query, signal });
}

export const CASES_MAX_PAGE_LIMIT = 200;
/** Upper bound on pages fetched for client-side search (200 × 10 = 2,000 cases). */
export const CASES_MAX_PAGES = 10;

export interface AllCasesResult {
  /** Backend total for the filters. */
  total: number;
  items: CaseListItem[];
  /** True when the total exceeded what was fetched (CASES_MAX_PAGES reached). */
  truncated: boolean;
}

/**
 * Every case matching the backend filters and sort, fetched in pages of 200.
 * Used for text search, which the backend does not support.
 */
export async function fetchAllCases(filters: Record<string, QueryValue>, signal?: AbortSignal): Promise<AllCasesResult> {
  const items: CaseListItem[] = [];
  let total = 0;
  for (let page = 0; page < CASES_MAX_PAGES; page += 1) {
    const response = await fetchCases({ ...filters, limit: CASES_MAX_PAGE_LIMIT, offset: page * CASES_MAX_PAGE_LIMIT }, signal);
    total = response.total;
    items.push(...response.items);
    if (response.items.length === 0 || items.length >= total) break;
  }
  return { total, items, truncated: items.length < total };
}
