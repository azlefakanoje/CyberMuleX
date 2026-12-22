import { apiRequest } from "./client";
import { isValidCaseId } from "./caseInvestigation";
import type {
  CaseActivityResponse,
  CaseNote,
  CaseNotesResponse,
  CaseWorkflow,
  StatusTransitionRequest,
  StatusTransitionResult,
} from "./types";

function workflowPath(caseId: string, suffix: string): string {
  if (!isValidCaseId(caseId)) throw new Error(`Invalid case ID "${caseId}".`);
  return `/api/cases/${encodeURIComponent(caseId)}${suffix}`;
}

/** GET /api/cases/{case_id}/workflow — status and the transitions available to this investigator. */
export function fetchWorkflow(caseId: string, signal?: AbortSignal): Promise<CaseWorkflow> {
  return apiRequest<CaseWorkflow>(workflowPath(caseId, "/workflow"), { signal });
}

/** POST /api/cases/{case_id}/status — 409 if the status changed since `expected_status` was read. */
export function changeCaseStatus(caseId: string, body: StatusTransitionRequest): Promise<StatusTransitionResult> {
  return apiRequest<StatusTransitionResult>(workflowPath(caseId, "/status"), { method: "POST", body });
}

/** GET /api/cases/{case_id}/notes — oldest first. */
export function fetchNotes(caseId: string, signal?: AbortSignal): Promise<CaseNotesResponse> {
  return apiRequest<CaseNotesResponse>(workflowPath(caseId, "/notes"), { signal });
}

/** POST /api/cases/{case_id}/notes — attributed to the signed-in investigator by the backend. */
export function addCaseNote(caseId: string, body: string): Promise<CaseNote> {
  return apiRequest<CaseNote>(workflowPath(caseId, "/notes"), { method: "POST", body: { body } });
}

/** GET /api/cases/{case_id}/activity — chronological investigation history. */
export function fetchActivity(caseId: string, signal?: AbortSignal): Promise<CaseActivityResponse> {
  return apiRequest<CaseActivityResponse>(workflowPath(caseId, "/activity"), { signal });
}
