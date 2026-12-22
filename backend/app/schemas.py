"""Pydantic response/request schemas for the Phase 4A API (mirrors app.models ORM columns)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

SeverityLiteral = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ActionLiteral = Literal["Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate"]
CaseSortLiteral = Literal["risk_desc", "risk_asc", "opened_desc", "opened_asc"]  # Phase 4A legacy
CaseSortField = Literal[
    "risk_score",
    "cyber_score",
    "financial_score",
    "network_score",
    "total_amount",
    "opened_at",
    "updated_at",
    "severity",
    "status",
    "case_id",
    "title",
]
SortOrder = Literal["asc", "desc"]


# ---------------------------------------------------------------- Errors
class ErrorResponse(BaseModel):
    """Body of every HTTPException / handled error response ({"detail": "..."})."""

    detail: str


# ---------------------------------------------------------------- Auth
class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class InvestigatorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    expires_in_seconds: int
    investigator: InvestigatorOut


# ---------------------------------------------------------------- Health
class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database_connected: bool
    database_backend: str


# ---------------------------------------------------------------- Cases
class CaseListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    case_id: str
    title: str
    scenario: str
    victim_user_id: str
    primary_account_id: str
    status: str
    severity: str
    cyber_score: float
    financial_score: float
    network_score: float
    risk_score: float
    recommended_action: str
    current_action: str
    total_amount: float
    mule_network_id: Optional[str]
    opened_at: datetime
    updated_at: datetime
    is_demo_case: bool


class CaseListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[CaseListItem]


class CaseDetail(CaseListItem):
    summary: str
    shap_reasons: Optional[Dict[str, Any]]
    anomaly_details: Optional[Dict[str, Any]]
    attack_chain: Optional[Dict[str, Any]]


class CaseEventOut(BaseModel):
    id: int
    case_id: str
    seq_order: int
    stage: str
    event_type: str
    timestamp: datetime
    title: str
    description: str
    entity_type: str
    entity_id: str
    severity: str
    metadata: Optional[Dict[str, Any]]


class CaseTimelineResponse(BaseModel):
    case_id: str
    event_count: int
    events: List[CaseEventOut]
    # Phase 4C additions (stored by the Phase 3 case builder; None when not stored)
    first_event_at: Optional[datetime] = None
    last_event_at: Optional[datetime] = None
    attack_chain: Optional[Dict[str, Any]] = None
    evidence_availability: Optional[Dict[str, Any]] = None


class ResponseActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    case_id: str
    action: str
    previous_action: str
    actor_username: str
    note: str
    is_simulated: bool
    created_at: datetime


class CaseResponsesResponse(BaseModel):
    case_id: str
    responses: List[ResponseActionOut]


class GraphElements(BaseModel):
    nodes: List[Dict[str, Any]]
    edges: List[Dict[str, Any]]


class CaseGraphResponse(BaseModel):
    case_id: str
    source: Literal["artifact"] = "artifact"
    elements: GraphElements
    metrics: Dict[str, Any]


# ---------------------------------------------------------------- Case risk breakdown
class RiskFactorOut(BaseModel):
    signal: str
    observed: Any
    points: float
    max_points: float
    explanation: str


class RiskPillarOut(BaseModel):
    score: float
    weight: float
    weighted_contribution: float
    factors: List[RiskFactorOut]


class StoredRiskBreakdown(BaseModel):
    """Shape of anomaly_details_json['risk_breakdown'] written by app.engine.risk_scoring."""

    cyber_score: float
    financial_score: float
    network_score: float
    risk_score: float
    weights: Dict[str, float]
    recommended_action: str
    severity: str
    risk_band: str
    pillars: Dict[Literal["cyber", "financial", "network"], RiskPillarOut]


class RiskTopFactor(BaseModel):
    pillar: str
    signal: str
    points: float
    max_points: float
    weighted_points: float
    explanation: str


class RiskConsistency(BaseModel):
    stored_scores_match_breakdown: bool
    risk_band_matches_score: bool


class CaseRiskResponse(BaseModel):
    case_id: str
    risk_score: float
    cyber_score: float
    financial_score: float
    network_score: float
    severity: str
    risk_band: str
    recommended_action: str
    current_action: str
    is_simulated: bool
    breakdown_available: bool
    formula: Optional[str]
    weights: Optional[Dict[str, float]]
    pillars: Optional[Dict[str, RiskPillarOut]]
    top_factors: List[RiskTopFactor]
    explanation: List[str]
    consistency: Optional[RiskConsistency]
    ml_explanations: Optional[Dict[str, Any]]


# ---------------------------------------------------------------- Dashboard
class RiskOverview(BaseModel):
    average_risk_score: float
    min_risk_score: float
    max_risk_score: float
    high_priority_cases: int
    cases_by_severity: Dict[str, int]
    cases_by_recommended_action: Dict[str, int]


class DashboardSummary(BaseModel):
    # Phase 4B fields
    active_cases: int
    critical_cases: int
    total_monitored_accounts: int
    identified_mule_accounts: int
    total_suspicious_transactions: int
    total_amount_involved: float
    risk_overview: RiskOverview
    # Phase 4A fields (kept for backward compatibility)
    total_cases: int
    open_cases: int
    demo_cases: int
    high_priority_cases: int
    total_exposure_amount: float
    average_risk_score: float
    max_risk_score: float
    cases_by_severity: Dict[str, int]
    cases_by_recommended_action: Dict[str, int]
    suspect_mule_accounts: int
    anomalous_logins: int
    total_accounts: int
    total_transactions: int


class RecentCaseItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    case_id: str
    title: str
    severity: str
    risk_score: float
    status: str
    recommended_action: str
    total_amount: float
    opened_at: datetime


class RecentCasesResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[RecentCaseItem]


class RiskTierBucket(BaseModel):
    recommended_action: str
    severity: str
    band: str
    count: int
    percentage: float
    total_amount: float


class RiskDistributionResponse(BaseModel):
    total_cases: int
    tiers: List[RiskTierBucket]
    stored_action_mismatches: int


# ---------------------------------------------------------------- Model runs
class ModelRunOut(BaseModel):
    id: int
    model_name: str
    run_type: str
    precision: Optional[float]
    recall: Optional[float]
    f1: Optional[float]
    roc_auc: Optional[float]
    pr_auc: Optional[float]
    confusion_matrix: Optional[Any]
    feature_importances: Optional[Any]
    metrics_extra: Optional[Any]
    trained_at: datetime
    is_selected: bool
    notes: str


class ModelRunListResponse(BaseModel):
    total: int
    items: List[ModelRunOut]


# ---------------------------------------------------------------- Phase 5: investigation workflow
CaseStatusLiteral = Literal["OPEN", "UNDER_INVESTIGATION", "ESCALATED", "RESOLVED", "CLOSED"]


class AnalystOut(BaseModel):
    """Identity of the investigator who performed an action."""

    username: str
    full_name: str
    role: str


class StatusTransitionOption(BaseModel):
    to_status: str
    label: str
    reason_required: bool
    permitted: bool = Field(description="False when the requesting investigator's role may not perform this transition.")


class CaseWorkflowOut(BaseModel):
    case_id: str
    status: str
    status_label: str
    is_lifecycle_status: bool
    is_terminal: bool
    updated_at: datetime
    can_add_notes: bool
    transitions: List[StatusTransitionOption]


class StatusTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_status: CaseStatusLiteral
    expected_status: str = Field(
        min_length=1, max_length=32, pattern=r"^[A-Z_]+$",
        description="Status the client last saw; the change is rejected with 409 if it has changed since.",
    )
    reason: Optional[str] = Field(default=None, max_length=1000)


class CaseNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=4000)


class CaseNoteOut(BaseModel):
    id: int
    case_id: str
    body: str
    author: AnalystOut
    created_at: datetime


class CaseNotesResponse(BaseModel):
    case_id: str
    notes: List[CaseNoteOut]


class CaseActivityOut(BaseModel):
    id: int
    case_id: str
    activity_type: str
    actor: AnalystOut
    from_status: Optional[str]
    to_status: Optional[str]
    detail: str
    note_id: Optional[int]
    created_at: datetime


class CaseActivityResponse(BaseModel):
    case_id: str
    activities: List[CaseActivityOut]


class StatusTransitionResult(BaseModel):
    workflow: CaseWorkflowOut
    activity: CaseActivityOut


# ---------------------------------------------------------------- Phase 6: analytics & intelligence
class AnalyticsFiltersOut(BaseModel):
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    severities: List[str]
    statuses: List[str]
    risk_categories: List[str]


class AnalyticsAvailability(BaseModel):
    """Unfiltered bounds, so the client can offer a valid date range."""

    total_cases: int
    first_case_date: Optional[date]
    last_case_date: Optional[date]


class StatusCount(BaseModel):
    status: str
    label: str
    count: int


class ResolutionStats(BaseModel):
    resolved_or_closed: int
    active: int
    resolution_rate: Optional[float] = Field(description="Percentage of cases resolved or closed; null when no cases.")
    by_status: List[StatusCount]
    cases_with_resolution_time: int
    avg_hours_to_resolution: Optional[float] = Field(
        description="Mean hours from opening to the first move to RESOLVED (case activity history); null when none."
    )


class IntelligenceMetrics(BaseModel):
    total_cases: int
    active_investigations: int
    critical_cases: int
    high_cases: int
    case_exposure_amount: float
    suspicious_transaction_count: int
    suspicious_transaction_amount: float
    mule_accounts: int
    connected_networks: int
    resolution: ResolutionStats


class PillarMeans(BaseModel):
    cyber: Optional[float]
    financial: Optional[float]
    network: Optional[float]
    overall: Optional[float]


class SeverityBucket(BaseModel):
    severity: str
    count: int
    percentage: Optional[float]
    pillars: Optional[PillarMeans]


class CategoryBucket(BaseModel):
    recommended_action: str
    band: str
    severity: str
    count: int
    percentage: Optional[float]


class TrendBucket(BaseModel):
    start: date
    case_count: int
    critical_count: int
    high_count: int
    avg_risk_score: Optional[float]
    max_risk_score: Optional[float]
    total_amount: Optional[float]


class RiskTrend(BaseModel):
    granularity: Literal["day", "week"]
    buckets: List[TrendBucket]


class RiskAnalytics(BaseModel):
    by_severity: List[SeverityBucket]
    pillars_overall: Optional[PillarMeans]
    by_category: List[CategoryBucket]
    uncategorised_cases: int
    trend: RiskTrend


class ConnectedAccount(BaseModel):
    account_id: str
    mule_probability: float
    mule_network_id: Optional[str]
    fan_in: int
    fan_out: int
    connections: int
    inflow_amount: float
    outflow_amount: float
    transaction_count: int
    case_count: int


class NetworkActivity(BaseModel):
    mule_network_id: str
    case_count: int
    suspect_account_count: int
    transaction_count: int
    inflow_amount: float


class ChannelPattern(BaseModel):
    channel: str
    transaction_count: int
    amount: float


class HopPattern(BaseModel):
    hop_number: int
    transaction_count: int
    amount: float


class CircularCycle(BaseModel):
    accounts: List[str]
    length: int
    case_ids: List[str]


class CircularPatterns(BaseModel):
    cases_with_cycles: int
    distinct_cycles: int
    accounts_in_cycles: int
    cycles: List[CircularCycle]


class NetworkIntelligence(BaseModel):
    mule_probability_threshold: float
    fan_threshold: int
    top_accounts: List[ConnectedAccount]
    suspect_account_count: int
    fan_in_accounts: int
    fan_out_accounts: int
    pass_through_accounts: int
    networks: List[NetworkActivity]
    channels: List[ChannelPattern]
    hops: List[HopPattern]
    circular: CircularPatterns


class AnalyticsResponse(BaseModel):
    filters: AnalyticsFiltersOut
    available: AnalyticsAvailability
    case_count: int
    intelligence: IntelligenceMetrics
    risk: RiskAnalytics
    network: NetworkIntelligence
