"""Builds the read-only risk breakdown for a case from values stored by the Phase 3 case builder.

Nothing here recalculates or persists risk: scores, factors, points and explanations are taken
verbatim from Case columns and anomaly_details_json['risk_breakdown'] (written by
app.engine.risk_scoring.calculate_case_risk). classify_risk_tier is used only to check consistency.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from pydantic import ValidationError

from app.dependencies import parse_json_column
from app.engine.risk_scoring import classify_risk_tier
from app.models import Case
from app.schemas import (
    CaseRiskResponse,
    RiskConsistency,
    RiskTopFactor,
    StoredRiskBreakdown,
)

logger = logging.getLogger("cybermulex.case_risk")

PILLAR_ORDER = ("cyber", "financial", "network")
TOP_FACTOR_LIMIT = 5
SCORE_TOLERANCE = 0.01


def _malformed(case_id: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"Stored risk breakdown for case '{case_id}' is malformed.",
    )


def _load_breakdown(case: Case) -> tuple[Optional[StoredRiskBreakdown], Optional[bool]]:
    details = parse_json_column(case.anomaly_details_json, "anomaly_details_json", case.case_id)
    if details is None:
        return None, None
    if not isinstance(details, dict):
        logger.error("anomaly_details_json for case %s is not an object.", case.case_id)
        raise _malformed(case.case_id)
    is_simulated = details.get("is_simulated")
    raw = details.get("risk_breakdown")
    if raw is None:
        return None, is_simulated if isinstance(is_simulated, bool) else None
    try:
        return StoredRiskBreakdown.model_validate(raw), is_simulated if isinstance(is_simulated, bool) else None
    except ValidationError as exc:
        logger.error("risk_breakdown for case %s failed validation: %s", case.case_id, exc)
        raise _malformed(case.case_id) from exc


def _top_factors(breakdown: StoredRiskBreakdown) -> List[RiskTopFactor]:
    ranked: List[RiskTopFactor] = []
    for pillar_name in PILLAR_ORDER:
        pillar = breakdown.pillars.get(pillar_name)
        if pillar is None:
            continue
        for f in pillar.factors:
            if f.points <= 0:
                continue
            ranked.append(
                RiskTopFactor(
                    pillar=pillar_name,
                    signal=f.signal,
                    points=f.points,
                    max_points=f.max_points,
                    weighted_points=round(pillar.weight * f.points, 2),
                    explanation=f.explanation,
                )
            )
    ranked.sort(key=lambda t: (-t.weighted_points, t.pillar, t.signal))
    return ranked[:TOP_FACTOR_LIMIT]


def build_case_risk(case: Case) -> CaseRiskResponse:
    breakdown, stored_is_simulated = _load_breakdown(case)
    ml_explanations: Optional[Dict[str, Any]] = parse_json_column(
        case.shap_reasons_json, "shap_reasons_json", case.case_id
    )
    if ml_explanations is not None and not isinstance(ml_explanations, dict):
        logger.error("shap_reasons_json for case %s is not an object.", case.case_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Stored ML explanations for case '{case.case_id}' are malformed.",
        )

    tier = classify_risk_tier(case.risk_score)
    # The platform never executes real actions; stored flag is used when present.
    is_simulated = True if stored_is_simulated is None else stored_is_simulated
    overall_line = (
        f"Overall risk {case.risk_score:.2f}/100 falls in band {tier['band']} "
        f"({case.severity} severity); recommended SIMULATED response: {case.recommended_action}."
    )

    if breakdown is None:
        return CaseRiskResponse(
            case_id=case.case_id,
            risk_score=case.risk_score,
            cyber_score=case.cyber_score,
            financial_score=case.financial_score,
            network_score=case.network_score,
            severity=case.severity,
            risk_band=tier["band"],
            recommended_action=case.recommended_action,
            current_action=case.current_action,
            is_simulated=is_simulated,
            breakdown_available=False,
            formula=None,
            weights=None,
            pillars=None,
            top_factors=[],
            explanation=[overall_line, "A detailed factor breakdown is not stored for this case."],
            consistency=None,
            ml_explanations=ml_explanations,
        )

    w = breakdown.weights
    formula = (
        f"risk = {w.get('cyber', 0):.2f} x cyber + {w.get('financial', 0):.2f} x financial "
        f"+ {w.get('network', 0):.2f} x network"
    )
    top = _top_factors(breakdown)
    explanation = [
        f"Overall risk {breakdown.risk_score:.2f}/100 = "
        f"{w.get('cyber', 0):.2f} x cyber {breakdown.cyber_score:.2f} + "
        f"{w.get('financial', 0):.2f} x financial {breakdown.financial_score:.2f} + "
        f"{w.get('network', 0):.2f} x network {breakdown.network_score:.2f}.",
        overall_line,
    ]
    for name in PILLAR_ORDER:
        pillar = breakdown.pillars.get(name)
        if pillar is not None:
            explanation.append(
                f"{name.capitalize()} pillar scored {pillar.score:.2f}/100 "
                f"(weighted contribution {pillar.weighted_contribution:.2f})."
            )
    explanation += [f"[{t.pillar}] {t.explanation}" for t in top]

    scores_match = (
        abs(breakdown.risk_score - case.risk_score) <= SCORE_TOLERANCE
        and abs(breakdown.cyber_score - case.cyber_score) <= SCORE_TOLERANCE
        and abs(breakdown.financial_score - case.financial_score) <= SCORE_TOLERANCE
        and abs(breakdown.network_score - case.network_score) <= SCORE_TOLERANCE
        and breakdown.recommended_action == case.recommended_action
    )
    return CaseRiskResponse(
        case_id=case.case_id,
        risk_score=case.risk_score,
        cyber_score=case.cyber_score,
        financial_score=case.financial_score,
        network_score=case.network_score,
        severity=case.severity,
        risk_band=breakdown.risk_band,
        recommended_action=case.recommended_action,
        current_action=case.current_action,
        is_simulated=is_simulated,
        breakdown_available=True,
        formula=formula,
        weights=dict(w),
        pillars={k: breakdown.pillars[k] for k in PILLAR_ORDER if k in breakdown.pillars},
        top_factors=top,
        explanation=explanation,
        consistency=RiskConsistency(
            stored_scores_match_breakdown=scores_match,
            risk_band_matches_score=tier["band"] == breakdown.risk_band,
        ),
        ml_explanations=ml_explanations,
    )
