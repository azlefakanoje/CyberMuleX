"""Pydantic response/request schemas for the Phase 4A API (mirrors app.models ORM columns)."""
from __future__ import annotations

from datetime import datetime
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
