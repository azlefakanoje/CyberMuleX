import { apiRequest, type QueryValue } from "./client";
import type { AnalyticsResponse } from "./types";

/** GET /api/dashboard/analytics — one request returns every section for the filtered slice. */
export function fetchAnalytics(query: Record<string, QueryValue>, signal?: AbortSignal): Promise<AnalyticsResponse> {
  return apiRequest<AnalyticsResponse>("/api/dashboard/analytics", { query, signal });
}
