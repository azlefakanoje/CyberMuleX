/**
 * Test-only GET /api/dashboard/analytics payloads following backend/app/schemas.py AnalyticsResponse.
 * Numbers are internally consistent (counts add up) and used only by the test suite.
 */
import type { AnalyticsResponse } from "../api/types";

export function analyticsFixture(overrides: Partial<AnalyticsResponse> = {}): AnalyticsResponse {
  return {
    filters: { date_from: null, date_to: null, severities: [], statuses: [], risk_categories: [] },
    available: { total_cases: 6, first_case_date: "2026-12-01", last_case_date: "2026-12-04" },
    case_count: 6,
    intelligence: {
      total_cases: 6,
      active_investigations: 5,
      critical_cases: 3,
      high_cases: 2,
      case_exposure_amount: 412000.5,
      suspicious_transaction_count: 21,
      suspicious_transaction_amount: 1350000,
      mule_accounts: 7,
      connected_networks: 2,
      resolution: {
        resolved_or_closed: 1,
        active: 5,
        resolution_rate: 16.67,
        by_status: [
          { status: "OPEN", label: "Open", count: 3 },
          { status: "UNDER_INVESTIGATION", label: "Under investigation", count: 1 },
          { status: "ESCALATED", label: "Escalated", count: 1 },
          { status: "RESOLVED", label: "Resolved", count: 1 },
          { status: "CLOSED", label: "Closed", count: 0 },
        ],
        cases_with_resolution_time: 1,
        avg_hours_to_resolution: 6.5,
      },
    },
    risk: {
      by_severity: [
        { severity: "LOW", count: 1, percentage: 16.67, pillars: { cyber: 20, financial: 10, network: 5, overall: 11 } },
        { severity: "MEDIUM", count: 0, percentage: 0, pillars: null },
        { severity: "HIGH", count: 2, percentage: 33.33, pillars: { cyber: 75, financial: 60, network: 55, overall: 62 } },
        { severity: "CRITICAL", count: 3, percentage: 50, pillars: { cyber: 95.5, financial: 90, network: 92.25, overall: 92.6 } },
      ],
      pillars_overall: { cyber: 76.17, financial: 68.33, network: 68.71, overall: 70.98 },
      by_category: [
        { recommended_action: "Monitor", band: "0-20", severity: "LOW", count: 1, percentage: 16.67 },
        { recommended_action: "Verify", band: "21-40", severity: "MEDIUM", count: 0, percentage: 0 },
        { recommended_action: "Step-up auth", band: "41-60", severity: "MEDIUM", count: 0, percentage: 0 },
        { recommended_action: "Hold", band: "61-80", severity: "HIGH", count: 2, percentage: 33.33 },
        { recommended_action: "Block+Investigate", band: "81-100", severity: "CRITICAL", count: 3, percentage: 50 },
      ],
      uncategorised_cases: 0,
      trend: {
        granularity: "day",
        buckets: [
          { start: "2026-12-01", case_count: 2, critical_count: 1, high_count: 1, avg_risk_score: 80.5, max_risk_score: 94, total_amount: 150000 },
          { start: "2026-12-02", case_count: 0, critical_count: 0, high_count: 0, avg_risk_score: null, max_risk_score: null, total_amount: 0 },
          { start: "2026-12-03", case_count: 3, critical_count: 2, high_count: 1, avg_risk_score: 70, max_risk_score: 97.65, total_amount: 250000.5 },
          { start: "2026-12-04", case_count: 1, critical_count: 0, high_count: 0, avg_risk_score: 11, max_risk_score: 11, total_amount: 12000 },
        ],
      },
    },
    network: {
      mule_probability_threshold: 0.5,
      fan_threshold: 3,
      top_accounts: [
        { account_id: "ACC-M022", mule_probability: 0.9991, mule_network_id: "MNET-04", fan_in: 6, fan_out: 3, connections: 8, inflow_amount: 503832.04, outflow_amount: 331594.05, transaction_count: 9, case_count: 3 },
        { account_id: "ACC-M019", mule_probability: 0.9997, mule_network_id: "MNET-03", fan_in: 4, fan_out: 3, connections: 7, inflow_amount: 227971.01, outflow_amount: 147381.95, transaction_count: 7, case_count: 2 },
      ],
      suspect_account_count: 7,
      fan_in_accounts: 2,
      fan_out_accounts: 1,
      pass_through_accounts: 5,
      networks: [
        { mule_network_id: "MNET-03", case_count: 3, suspect_account_count: 4, transaction_count: 12, inflow_amount: 400000 },
        { mule_network_id: "MNET-04", case_count: 2, suspect_account_count: 3, transaction_count: 9, inflow_amount: 650000 },
      ],
      channels: [
        { channel: "UPI", transaction_count: 12, amount: 700000 },
        { channel: "IMPS", transaction_count: 9, amount: 650000 },
      ],
      hops: [
        { hop_number: 1, transaction_count: 8, amount: 600000 },
        { hop_number: 2, transaction_count: 13, amount: 750000 },
      ],
      circular: {
        cases_with_cycles: 2,
        distinct_cycles: 1,
        accounts_in_cycles: 3,
        cycles: [{ accounts: ["ACC-M901", "ACC-M904", "ACC-M905"], length: 3, case_ids: ["CMX-1024", "CMX-1003"] }],
      },
    },
    ...overrides,
  };
}

/** The same shape with no matching cases (what the backend returns for an empty slice). */
export function emptyAnalyticsFixture(): AnalyticsResponse {
  const base = analyticsFixture();
  return {
    ...base,
    case_count: 0,
    intelligence: {
      ...base.intelligence,
      total_cases: 0,
      active_investigations: 0,
      critical_cases: 0,
      high_cases: 0,
      case_exposure_amount: 0,
      suspicious_transaction_count: 0,
      suspicious_transaction_amount: 0,
      mule_accounts: 0,
      connected_networks: 0,
      resolution: { ...base.intelligence.resolution, resolved_or_closed: 0, active: 0, resolution_rate: null, cases_with_resolution_time: 0, avg_hours_to_resolution: null, by_status: base.intelligence.resolution.by_status.map((s) => ({ ...s, count: 0 })) },
    },
  };
}
