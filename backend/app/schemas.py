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
    # Account security state (filled by app.routers.auth.investigator_out).
    permissions: List[str] = []
    mfa_enabled: bool = False
    must_change_password: bool = False
    mfa_enrollment_required: bool = False
    restriction: Optional[Literal["password_change_required", "mfa_enrollment_required"]] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    expires_in_seconds: int
    investigator: InvestigatorOut


class MfaChallengeResponse(BaseModel):
    """Password accepted; a second factor is required. Send `challenge_token` to POST /api/auth/mfa/verify."""

    mfa_required: Literal[True] = True
    challenge_token: str
    expires_at: datetime


_USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._-]{2,63}$"
_PASSWORD = Field(min_length=1, max_length=256)


class MfaVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_token: str = Field(min_length=10, max_length=2048)
    code: Optional[str] = Field(default=None, min_length=6, max_length=10)
    recovery_code: Optional[str] = Field(default=None, min_length=8, max_length=32)


class PasswordConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = _PASSWORD


class MfaCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=6, max_length=10)


class MfaProtectedRequest(BaseModel):
    """Password plus a current TOTP code or an unused recovery code."""

    model_config = ConfigDict(extra="forbid")

    password: str = _PASSWORD
    code: Optional[str] = Field(default=None, min_length=6, max_length=10)
    recovery_code: Optional[str] = Field(default=None, min_length=8, max_length=32)


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    issuer: str
    account_name: str


class RecoveryCodesResponse(BaseModel):
    recovery_codes: List[str]


class MfaStatusResponse(BaseModel):
    mfa_enabled: bool
    setup_pending: bool
    required_for_role: bool
    recovery_codes_remaining: int


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = _PASSWORD
    new_password: str = Field(min_length=1, max_length=256)


class SessionOut(BaseModel):
    id: str
    created_at: datetime
    expires_at: datetime
    client_ip: Optional[str]
    user_agent: Optional[str]
    mfa_verified: bool
    current: bool


class SessionListResponse(BaseModel):
    sessions: List[SessionOut]


# ---------------------------------------------------------------- Admin: user management
class AdminUserOut(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool
    mfa_enabled: bool
    locked: bool
    locked_until: Optional[datetime]
    last_login_at: Optional[datetime]
    created_at: datetime
    active_sessions: int


class AdminUserListResponse(BaseModel):
    users: List[AdminUserOut]
    roles: List[Dict[str, str]]


class AdminUserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(pattern=_USERNAME_PATTERN, description="3-64 characters: lowercase letters, digits, . _ -")
    full_name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=32)
    temporary_password: str = Field(min_length=1, max_length=256)


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    role: Optional[str] = Field(default=None, min_length=1, max_length=32)
    is_active: Optional[bool] = None


class AdminPasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temporary_password: str = Field(min_length=1, max_length=256)


class AuthEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    event_type: str
    outcome: str
    user_id: Optional[int]
    username: Optional[str]
    actor_user_id: Optional[int]
    client_ip: Optional[str]
    user_agent: Optional[str]
    detail: str


class AuthEventListResponse(BaseModel):
    events: List[AuthEventOut]
    total: int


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


# ---------------------------------------------------------------- Phase 7: model intelligence
class ArtifactOut(BaseModel):
    name: str = Field(description="Path relative to the artifacts directory.")
    status: Literal["VERIFIED", "MISSING", "NOT_DEPLOYED", "INTEGRITY_FAILED", "INCOMPATIBLE", "NOT_CONFIGURED"] = Field(
        description="Integrity against the committed manifest (app/artifact_integrity.py). Model files are never loaded."
    )
    required: bool = Field(description="True when the API reads this artifact; model files and reference outputs are optional.")
    kind: Literal["model_file", "serving_output", "reference_output"]
    detail: str
    size_bytes: Optional[int]
    modified_at: Optional[datetime]
    sha256: Optional[str] = Field(description="First 12 hex characters of the file's SHA-256.")


class ArtifactManifestOut(BaseModel):
    status: Literal["LOADED", "MISSING", "INVALID", "UNSUPPORTED"]
    detail: str
    manifest_version: int
    generated_at: Optional[str]
    artifact_count: int
    training_requirements: Dict[str, str] = Field(description="Library versions the model files were produced with.")


class ModelCard(BaseModel):
    key: str
    name: str
    task: Literal["anomaly_detection", "mule_detection", "validation"]
    role: Literal["IN_USE", "CANDIDATE", "VALIDATION"]
    version: str
    trained_at: Optional[datetime]
    learning: str
    purpose: str
    output: str
    feature_count: int
    features: List[str]
    status: Literal["AVAILABLE", "ARTIFACT_MISSING", "INTEGRITY_FAILED", "INCOMPATIBLE", "NOT_CONFIGURED", "OUT_OF_SYNC"] = Field(
        description="AVAILABLE only when every artifact the API reads for this model is verified and in sync with the database."
    )
    artifacts: List[ArtifactOut]
    details: Dict[str, Any]


class EvaluatedModel(BaseModel):
    model_name: str
    is_selected: bool
    precision: Optional[float]
    recall: Optional[float]
    f1: Optional[float]
    roc_auc: Optional[float]
    pr_auc: Optional[float]
    confusion_matrix: Optional[List[List[int]]]
    cv_f1_mean: Optional[float]
    cv_roc_auc_mean: Optional[float]


class EvaluationRegime(BaseModel):
    key: str
    task: Literal["anomaly_detection", "mule_detection"]
    title: str
    method: str
    rigor: Literal["optimistic", "moderate", "conservative"]
    recommended: bool
    caveat: str
    source_artifact: str
    generated_at: Optional[datetime]
    sample_count: Optional[int]
    positive_count: Optional[int]
    data: Literal["synthetic"]
    label_source: str
    models: List[EvaluatedModel]


class SyncCheck(BaseModel):
    key: str
    label: str
    status: Literal["IN_SYNC", "OUT_OF_SYNC", "UNAVAILABLE"]
    checked: int
    mismatched: int
    artifact_rows: int


class FeatureImportance(BaseModel):
    feature: str
    label: str
    mean_abs_shap: Optional[float]


class GlobalImportance(BaseModel):
    key: str
    title: str
    note: str
    features: List[FeatureImportance]


class MuleFeatureDoc(BaseModel):
    feature: str
    label: str
    description: str


class AnomalyFeatureDoc(MuleFeatureDoc):
    post_login: bool


class FeatureDocs(BaseModel):
    mule: List[MuleFeatureDoc]
    anomaly: List[AnomalyFeatureDoc]


class Limitation(BaseModel):
    key: str
    title: str
    detail: str


class ModelOverviewResponse(BaseModel):
    generated_at: datetime
    data_notice: str
    selected_mule_model: Optional[str]
    artifact_manifest: ArtifactManifestOut
    models: List[ModelCard]
    evaluations: List[EvaluationRegime]
    sync_checks: List[SyncCheck]
    global_importance: List[GlobalImportance]
    features: FeatureDocs
    limitations: List[Limitation]


class ScoredAccount(BaseModel):
    account_id: str
    mule_probability: float
    flagged: bool
    mule_network_id: Optional[str]
    split: Optional[Literal["train", "test"]]
    case_count: int


class ScoredAccountList(BaseModel):
    total: int
    threshold: float
    items: List[ScoredAccount]


class ShapReasonOut(BaseModel):
    feature: str
    label: str
    description: str
    value: Optional[float]
    shap_value: float
    direction: Literal["INCREASES_RISK", "DECREASES_RISK"]


class CandidateProbability(BaseModel):
    model_name: str
    probability: float


class LinkedCase(BaseModel):
    case_id: str
    status: str


class AccountExplanation(BaseModel):
    account_id: str
    account_type: str
    mule_network_id: Optional[str]
    model_name: Optional[str]
    explainer_type: Optional[str]
    mule_probability: float
    threshold: float
    prediction: Literal["FLAGGED", "NOT_FLAGGED"]
    split: Optional[Literal["train", "test"]]
    base_value: Optional[float]
    reasons: List[ShapReasonOut]
    reasons_are_partial: bool
    feature_count: int
    candidate_probabilities: List[CandidateProbability]
    linked_cases: List[LinkedCase]
    explanation_available: bool


class ScoredLogin(BaseModel):
    login_id: str
    account_id: str
    timestamp: datetime
    anomaly_score: float
    flagged: bool
    case_id: Optional[str]


class ScoredLoginList(BaseModel):
    total: int
    flag_threshold: Optional[float]
    items: List[ScoredLogin]


class AnomalyFactor(BaseModel):
    feature: str
    label: str
    description: str
    kind: Literal["flag", "number"]
    value: float
    population_share: Optional[float]
    percentile: Optional[float]
    unusual: bool
    comparison: str
    post_login: bool


class LoginExplanation(BaseModel):
    login_id: str
    account_id: str
    timestamp: datetime
    login_hour: int
    location: str
    anomaly_score: float
    flagged: bool
    flag_threshold: Optional[float]
    rank: int
    population: int
    case_id: Optional[str]
    model_name: str
    method: str
    unusual_rule: str
    factors: List[AnomalyFactor]
    explanation_available: bool
