import { apiRequest } from "./client";
import { isValidCaseId } from "./caseInvestigation";
import type { AccountExplanation, LoginExplanation, ModelOverviewResponse, ScoredAccountList, ScoredLoginList } from "./types";

/** Same rule as the backend path parameter (^[A-Za-z0-9_-]{1,32}$). */
const validId = isValidCaseId;

export function fetchModelOverview(signal?: AbortSignal): Promise<ModelOverviewResponse> {
  return apiRequest<ModelOverviewResponse>("/api/models/overview", { signal });
}

export function fetchScoredAccounts(query: string, limit: number, signal?: AbortSignal): Promise<ScoredAccountList> {
  return apiRequest<ScoredAccountList>("/api/models/accounts", { query: { q: query || null, limit }, signal });
}

export function fetchAccountExplanation(accountId: string, signal?: AbortSignal): Promise<AccountExplanation> {
  if (!validId(accountId)) throw new Error(`Invalid account ID "${accountId}".`);
  return apiRequest<AccountExplanation>(`/api/models/accounts/${encodeURIComponent(accountId)}/explanation`, { signal });
}

export function fetchScoredLogins(flaggedOnly: boolean, limit: number, signal?: AbortSignal): Promise<ScoredLoginList> {
  return apiRequest<ScoredLoginList>("/api/models/logins", { query: { flagged_only: flaggedOnly, limit }, signal });
}

export function fetchLoginExplanation(loginId: string, signal?: AbortSignal): Promise<LoginExplanation> {
  if (!validId(loginId)) throw new Error(`Invalid login ID "${loginId}".`);
  return apiRequest<LoginExplanation>(`/api/models/logins/${encodeURIComponent(loginId)}/explanation`, { signal });
}
