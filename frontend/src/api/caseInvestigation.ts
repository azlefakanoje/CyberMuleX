import { apiRequest } from "./client";
import type { CaseDetail, CaseGraphResponse, CaseResponsesResponse, CaseRiskResponse, CaseTimelineResponse } from "./types";

/**
 * Same rule the backend applies to the {case_id} path parameter (app/routers/cases.py CaseIdPath).
 * IDs that fail it are rejected locally instead of being sent to the API.
 */
export const CASE_ID_PATTERN = /^[A-Za-z0-9_-]{1,32}$/;

export function isValidCaseId(caseId: string): boolean {
  return CASE_ID_PATTERN.test(caseId);
}

function casePath(caseId: string, suffix = ""): string {
  if (!isValidCaseId(caseId)) {
    throw new Error(`Invalid case ID "${caseId}".`);
  }
  return `/api/cases/${encodeURIComponent(caseId)}${suffix}`;
}

/** GET /api/cases/{case_id} — case record with SHAP reasons, anomaly details and attack chain. */
export function fetchCaseDetail(caseId: string, signal?: AbortSignal): Promise<CaseDetail> {
  return apiRequest<CaseDetail>(casePath(caseId), { signal });
}

/** GET /api/cases/{case_id}/risk — stored pillar breakdown, factors and ML explanations. */
export function fetchCaseRisk(caseId: string, signal?: AbortSignal): Promise<CaseRiskResponse> {
  return apiRequest<CaseRiskResponse>(casePath(caseId, "/risk"), { signal });
}

/** GET /api/cases/{case_id}/timeline — chronological forensic events and the attack chain. */
export function fetchCaseTimeline(caseId: string, signal?: AbortSignal): Promise<CaseTimelineResponse> {
  return apiRequest<CaseTimelineResponse>(casePath(caseId, "/timeline"), { signal });
}

/** GET /api/cases/{case_id}/graph — saved evidence-graph artifact (404 when none was generated). */
export function fetchCaseGraph(caseId: string, signal?: AbortSignal): Promise<CaseGraphResponse> {
  return apiRequest<CaseGraphResponse>(casePath(caseId, "/graph"), { signal });
}

/** GET /api/cases/{case_id}/responses — simulated response actions, newest first (read-only). */
export function fetchCaseResponses(caseId: string, signal?: AbortSignal): Promise<CaseResponsesResponse> {
  return apiRequest<CaseResponsesResponse>(casePath(caseId, "/responses"), { signal });
}
