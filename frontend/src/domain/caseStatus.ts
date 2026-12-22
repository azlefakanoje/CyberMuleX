/**
 * Investigation lifecycle statuses (backend app/case_workflow.py). Labels and colours only; which
 * transitions are allowed always comes from GET /api/cases/{id}/workflow.
 */
import type { CaseStatus } from "../api/types";

export const CASE_STATUSES: readonly CaseStatus[] = ["OPEN", "UNDER_INVESTIGATION", "ESCALATED", "RESOLVED", "CLOSED"];

const LABELS: Record<CaseStatus, string> = {
  OPEN: "Open",
  UNDER_INVESTIGATION: "Under investigation",
  ESCALATED: "Escalated",
  RESOLVED: "Resolved",
  CLOSED: "Closed",
};

export type StatusTone = "open" | "investigating" | "escalated" | "resolved" | "closed" | "unknown";

const TONES: Record<CaseStatus, StatusTone> = {
  OPEN: "open",
  UNDER_INVESTIGATION: "investigating",
  ESCALATED: "escalated",
  RESOLVED: "resolved",
  CLOSED: "closed",
};

export function isCaseStatus(value: string): value is CaseStatus {
  return (CASE_STATUSES as readonly string[]).includes(value);
}

/** Display label; statuses outside the lifecycle are shown verbatim. */
export function statusLabel(status: string): string {
  return isCaseStatus(status) ? LABELS[status] : status.trim() || "Unknown";
}

export function statusTone(status: string): StatusTone {
  return isCaseStatus(status) ? TONES[status] : "unknown";
}
