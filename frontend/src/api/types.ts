/**
 * TypeScript mirrors of the FastAPI Pydantic schemas in backend/app/schemas.py.
 * Field names and optionality match the backend exactly; do not add fields here
 * that the backend does not return.
 *
 * Datetimes arrive as ISO-8601 strings. Database timestamps are naive (no timezone,
 * e.g. "2026-12-18T03:17:00") and must be displayed as recorded; only
 * TokenResponse.expires_at is timezone-aware.
 */

export type IsoDateTime = string;

export type Severity = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type RecommendedAction = "Monitor" | "Verify" | "Step-up auth" | "Hold" | "Block+Investigate";
export type CaseSortField =
  | "risk_score"
  | "cyber_score"
  | "financial_score"
  | "network_score"
  | "total_amount"
  | "opened_at"
  | "updated_at"
  | "severity"
  | "status"
  | "case_id"
  | "title";
export type SortOrder = "asc" | "desc";

// ---------------------------------------------------------------- errors
/** Body of 401/404/500/503 responses. */
export interface ErrorResponse {
  detail: string;
}

/** One entry of a FastAPI 422 validation error body ({ detail: ValidationErrorItem[] }). */
export interface ValidationErrorItem {
  loc: (string | number)[];
  msg: string;
  type: string;
}

// ---------------------------------------------------------------- auth / health
export interface LoginRequest {
  username: string;
  password: string;
}

export interface Investigator {
  id: number;
  username: string;
  full_name: string;
  role: string;
  created_at: IsoDateTime;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_at: IsoDateTime;
  expires_in_seconds: number;
  investigator: Investigator;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  database_connected: boolean;
  database_backend: string;
}

// ---------------------------------------------------------------- cases
export interface CaseListItem {
  case_id: string;
  title: string;
  scenario: string;
  victim_user_id: string;
  primary_account_id: string;
  status: string;
  severity: string;
  cyber_score: number;
  financial_score: number;
  network_score: number;
  risk_score: number;
  recommended_action: string;
  current_action: string;
  total_amount: number;
  mule_network_id: string | null;
  opened_at: IsoDateTime;
  updated_at: IsoDateTime;
  is_demo_case: boolean;
}

export interface CaseListResponse {
  total: number;
  limit: number;
  offset: number;
  items: CaseListItem[];
}

export interface CaseDetail extends CaseListItem {
  summary: string;
  shap_reasons: Record<string, unknown> | null;
  anomaly_details: Record<string, unknown> | null;
  attack_chain: Record<string, unknown> | null;
}

export interface CaseEvent {
  id: number;
  case_id: string;
  seq_order: number;
  stage: string;
  event_type: string;
  timestamp: IsoDateTime;
  title: string;
  description: string;
  entity_type: string;
  entity_id: string;
  severity: string;
  metadata: Record<string, unknown> | null;
}

export interface CaseTimelineResponse {
  case_id: string;
  event_count: number;
  events: CaseEvent[];
  first_event_at: IsoDateTime | null;
  last_event_at: IsoDateTime | null;
  attack_chain: Record<string, unknown> | null;
  evidence_availability: Record<string, unknown> | null;
}

export interface ResponseAction {
  id: number;
  case_id: string;
  action: string;
  previous_action: string;
  actor_username: string;
  note: string;
  is_simulated: boolean;
  created_at: IsoDateTime;
}

export interface CaseResponsesResponse {
  case_id: string;
  responses: ResponseAction[];
}

export interface GraphElements {
  nodes: Record<string, unknown>[];
  edges: Record<string, unknown>[];
}

export interface CaseGraphResponse {
  case_id: string;
  source: "artifact";
  elements: GraphElements;
  metrics: Record<string, unknown>;
}

export interface RiskFactor {
  signal: string;
  observed: unknown;
  points: number;
  max_points: number;
  explanation: string;
}

export interface RiskPillar {
  score: number;
  weight: number;
  weighted_contribution: number;
  factors: RiskFactor[];
}

export interface RiskTopFactor {
  pillar: string;
  signal: string;
  points: number;
  max_points: number;
  weighted_points: number;
  explanation: string;
}

export interface RiskConsistency {
  stored_scores_match_breakdown: boolean;
  risk_band_matches_score: boolean;
}

export interface CaseRiskResponse {
  case_id: string;
  risk_score: number;
  cyber_score: number;
  financial_score: number;
  network_score: number;
  severity: string;
  risk_band: string;
  recommended_action: string;
  current_action: string;
  is_simulated: boolean;
  breakdown_available: boolean;
  formula: string | null;
  weights: Record<string, number> | null;
  pillars: Record<string, RiskPillar> | null;
  top_factors: RiskTopFactor[];
  explanation: string[];
  consistency: RiskConsistency | null;
  ml_explanations: Record<string, unknown> | null;
}

// ---------------------------------------------------------------- dashboard
export interface RiskOverview {
  average_risk_score: number;
  min_risk_score: number;
  max_risk_score: number;
  high_priority_cases: number;
  cases_by_severity: Record<string, number>;
  cases_by_recommended_action: Record<string, number>;
}

export interface DashboardSummary {
  // Phase 4B fields (use these in the UI)
  active_cases: number;
  critical_cases: number;
  total_monitored_accounts: number;
  identified_mule_accounts: number;
  total_suspicious_transactions: number;
  total_amount_involved: number;
  risk_overview: RiskOverview;
  // Phase 4A fields kept by the backend for backward compatibility
  total_cases: number;
  open_cases: number;
  demo_cases: number;
  high_priority_cases: number;
  total_exposure_amount: number;
  average_risk_score: number;
  max_risk_score: number;
  cases_by_severity: Record<string, number>;
  cases_by_recommended_action: Record<string, number>;
  suspect_mule_accounts: number;
  anomalous_logins: number;
  total_accounts: number;
  total_transactions: number;
}

export interface RecentCaseItem {
  case_id: string;
  title: string;
  severity: string;
  risk_score: number;
  status: string;
  recommended_action: string;
  total_amount: number;
  opened_at: IsoDateTime;
}

export interface RecentCasesResponse {
  total: number;
  limit: number;
  offset: number;
  items: RecentCaseItem[];
}

export interface RiskTierBucket {
  recommended_action: string;
  severity: string;
  band: string;
  count: number;
  percentage: number;
  total_amount: number;
}

export interface RiskDistributionResponse {
  total_cases: number;
  tiers: RiskTierBucket[];
  stored_action_mismatches: number;
}
