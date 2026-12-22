import { apiRequest } from "./client";
import type { DashboardSummary, RecentCasesResponse, RiskDistributionResponse } from "./types";

/** GET /api/dashboard/summary — headline counts and the risk overview. */
export function fetchDashboardSummary(signal?: AbortSignal): Promise<DashboardSummary> {
  return apiRequest<DashboardSummary>("/api/dashboard/summary", { signal });
}

/** GET /api/dashboard/recent-cases — most recently opened cases first (backend limit 1–100). */
export function fetchRecentCases(limit: number, signal?: AbortSignal): Promise<RecentCasesResponse> {
  return apiRequest<RecentCasesResponse>("/api/dashboard/recent-cases", { query: { limit }, signal });
}

/** GET /api/dashboard/risk-distribution — case counts per backend risk tier. */
export function fetchRiskDistribution(signal?: AbortSignal): Promise<RiskDistributionResponse> {
  return apiRequest<RiskDistributionResponse>("/api/dashboard/risk-distribution", { signal });
}
