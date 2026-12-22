/**
 * Test-only API payloads for the dashboard endpoints. They follow the backend response
 * schemas exactly (backend/app/schemas.py) and are used only by the test suite.
 */
import type { DashboardSummary, RecentCaseItem, RecentCasesResponse, RiskDistributionResponse } from "../api/types";

export function summaryFixture(overrides: Partial<DashboardSummary> = {}): DashboardSummary {
  const bySeverity = { LOW: 8, MEDIUM: 0, HIGH: 5, CRITICAL: 20 };
  const byAction = { Monitor: 4, Verify: 4, "Step-up auth": 0, Hold: 5, "Block+Investigate": 20 };
  return {
    active_cases: 31,
    critical_cases: 20,
    total_monitored_accounts: 1240,
    identified_mule_accounts: 57,
    total_suspicious_transactions: 214,
    total_amount_involved: 4204131.37,
    risk_overview: {
      average_risk_score: 71.42,
      min_risk_score: 9.5,
      max_risk_score: 97.65,
      high_priority_cases: 25,
      cases_by_severity: bySeverity,
      cases_by_recommended_action: byAction,
    },
    total_cases: 33,
    open_cases: 31,
    demo_cases: 1,
    high_priority_cases: 25,
    total_exposure_amount: 4204131.37,
    average_risk_score: 71.42,
    max_risk_score: 97.65,
    cases_by_severity: bySeverity,
    cases_by_recommended_action: byAction,
    suspect_mule_accounts: 57,
    anomalous_logins: 96,
    total_accounts: 1240,
    total_transactions: 9800,
    ...overrides,
  };
}

export function distributionFixture(overrides: Partial<RiskDistributionResponse> = {}): RiskDistributionResponse {
  return {
    total_cases: 33,
    tiers: [
      { recommended_action: "Monitor", severity: "LOW", band: "0-20", count: 4, percentage: 12.12, total_amount: 61234.5 },
      { recommended_action: "Verify", severity: "LOW", band: "21-40", count: 4, percentage: 12.12, total_amount: 98000 },
      { recommended_action: "Step-up auth", severity: "MEDIUM", band: "41-60", count: 0, percentage: 0, total_amount: 0 },
      { recommended_action: "Hold", severity: "HIGH", band: "61-80", count: 5, percentage: 15.15, total_amount: 512000.25 },
      {
        recommended_action: "Block+Investigate",
        severity: "CRITICAL",
        band: "81-100",
        count: 20,
        percentage: 60.61,
        total_amount: 3532896.62,
      },
    ],
    stored_action_mismatches: 0,
    ...overrides,
  };
}

export const RECENT_CASE_ITEMS: RecentCaseItem[] = [
  {
    case_id: "CMX-1024",
    title: "Demo ATO & Mule Split — ACC-091",
    severity: "CRITICAL",
    risk_score: 97.65,
    status: "OPEN",
    recommended_action: "Block+Investigate",
    total_amount: 185000,
    opened_at: "2026-12-18T03:17:00",
  },
  {
    case_id: "CMX-1026",
    title: "Routine Alert Review — ACC-083",
    severity: "LOW",
    risk_score: 14.94,
    status: "OPEN",
    recommended_action: "Monitor",
    total_amount: 12068.88,
    opened_at: "2026-12-17T11:42:00",
  },
];

export function recentFixture(items: RecentCaseItem[] = RECENT_CASE_ITEMS, total = 33): RecentCasesResponse {
  return { total, limit: 8, offset: 0, items };
}
