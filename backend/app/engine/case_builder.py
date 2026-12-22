from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import ARTIFACTS_DIR, DATA_DIR, MODELS_DIR
from app.database import SessionLocal, create_tables
from app.engine.forensics import reconstruct_case_forensics
from app.engine.graph_builder import build_case_evidence_graph
from app.engine.risk_scoring import calculate_case_risk
from app.models import (
    Account,
    AccountChange,
    Beneficiary,
    Case,
    CaseEvent,
    IPAddress,
    LoginEvent,
    ResponseAction,
    Transaction,
)

logger = logging.getLogger("cybermulex.engine.cases")
ENGINE_ARTIFACTS_DIR = ARTIFACTS_DIR / "engine"
GRAPHS_DIR = ENGINE_ARTIFACTS_DIR / "graphs"


def _load_shap_lookup() -> Dict[str, Any]:
    """Load existing v1 per-account SHAP reasons strictly read-only (never modifies v1)."""
    shap_path = MODELS_DIR / "account_shap.json"
    if not shap_path.exists():
        return {"model_name": "UNAVAILABLE", "explainer_type": "UNAVAILABLE", "per_account": {}}
    return json.loads(shap_path.read_text(encoding="utf-8"))


def _gather_risk_evidence(
    db: Session,
    case_id: str,
    primary_account_id: str,
    graph_metrics: Dict[str, Any],
) -> Dict[str, Any]:
    primary_acc = db.query(Account).filter(Account.account_id == primary_account_id).first()
    if primary_acc is None:
        raise ValueError(f"Primary account '{primary_account_id}' not found in DB for case '{case_id}'.")

    logins = (
        db.query(LoginEvent)
        .filter(LoginEvent.case_id == case_id)
        .order_by(LoginEvent.timestamp.asc())
        .all()
    )
    ips_map = (
        {
            i.ip_address: i
            for i in db.query(IPAddress)
            .filter(IPAddress.ip_address.in_({lg.ip_address for lg in logins}))
            .all()
        }
        if logins
        else {}
    )
    acc_changes_count = db.query(AccountChange).filter(AccountChange.case_id == case_id).count()
    new_ben_count = (
        db.query(Beneficiary)
        .filter(Beneficiary.case_id == case_id, Beneficiary.is_newly_added.is_(True))
        .count()
    )
    direct_txs = (
        db.query(Transaction)
        .filter(
            Transaction.case_id == case_id,
            Transaction.sender_account_id == primary_account_id,
        )
        .order_by(Transaction.timestamp.asc())
        .all()
    )

    counterparty_ids = list(graph_metrics.get("linked_counterparties", []))
    cp_probs: List[float] = []
    if counterparty_ids:
        cp_accs = db.query(Account).filter(Account.account_id.in_(counterparty_ids)).all()
        cp_probs = [float(a.mule_probability) for a in cp_accs]

    mins_to_first_tx: float | None = None
    if logins and direct_txs:
        diff_min = (direct_txs[0].timestamp - logins[0].timestamp).total_seconds() / 60.0
        if diff_min >= 0:
            mins_to_first_tx = diff_min

    return {
        "max_login_anomaly_score": max((float(lg.anomaly_score) for lg in logins), default=0.0),
        "any_new_device": any(bool(lg.is_new_device) for lg in logins),
        "any_unknown_ip": any(bool(lg.is_unknown_ip) for lg in logins),
        "any_unusual_location": any(bool(lg.is_unusual_location) for lg in logins),
        "any_vpn_or_proxy": any(
            bool(ips_map[lg.ip_address].is_vpn_or_proxy)
            for lg in logins
            if lg.ip_address in ips_map
        ),
        "max_ip_reputation_score": max(
            (
                float(ips_map[lg.ip_address].ip_reputation_score)
                for lg in logins
                if lg.ip_address in ips_map
            ),
            default=0.0,
        ),
        "any_mfa_missing": any(not bool(lg.mfa_used) for lg in logins),
        "max_failed_attempts": max((int(lg.failed_attempts_before) for lg in logins), default=0),
        "account_change_count": int(acc_changes_count),
        "total_direct_amount": round(sum(float(t.amount) for t in direct_txs), 2),
        "account_avg_tx_amount": float(primary_acc.avg_tx_amount),
        "new_beneficiary_count": int(new_ben_count),
        "direct_tx_count": int(len(direct_txs)),
        "minutes_login_to_first_tx": mins_to_first_tx,
        "max_counterparty_mule_prob": max(cp_probs, default=0.0),
        "mean_counterparty_mule_prob": (sum(cp_probs) / len(cp_probs)) if cp_probs else 0.0,
        "max_hop_depth": int(graph_metrics.get("max_hop_depth", 0)),
        "suspect_mule_count": int(graph_metrics.get("suspect_mule_count", 0)),
        "circular_cycle_count": int(graph_metrics.get("circular_cycle_count", 0)),
    }


def _collect_case_shap_reasons(
    shap_data: Dict[str, Any],
    linked_counterparties: List[str],
    suspect_mule_accounts: List[str],
    mule_probs: Dict[str, float],
) -> Dict[str, Any]:
    per_account = shap_data.get("per_account", {})
    targets = suspect_mule_accounts if suspect_mule_accounts else linked_counterparties
    # Rank by ML mule probability descending, show top linked accounts
    targets_sorted = sorted(targets, key=lambda a: mule_probs.get(a, 0.0), reverse=True)[:5]

    accounts_payload: List[Dict[str, Any]] = []
    for acc_id in targets_sorted:
        if acc_id in per_account:
            accounts_payload.append(
                {
                    "account_id": acc_id,
                    "mule_probability": round(mule_probs.get(acc_id, 0.0), 4),
                    "reasons": per_account[acc_id],
                }
            )
    return {
        "model_name": shap_data.get("model_name", "UNAVAILABLE"),
        "explainer_type": shap_data.get("explainer_type", "UNAVAILABLE"),
        "availability": "AVAILABLE" if accounts_payload else "NOT_OBSERVED",
        "accounts": accounts_payload,
    }


def _build_case_summary_text(
    case_id: str,
    primary_account_id: str,
    total_direct_amount: float,
    risk: Dict[str, Any],
    graph_metrics: Dict[str, Any],
    forensics: Dict[str, Any],
) -> str:
    detected_stages = [
        s["stage"] for s in forensics["attack_chain"]["stages"] if s["status"] == "DETECTED"
    ]
    stage_str = " -> ".join(detected_stages) if detected_stages else "No attack stages detected"
    return (
        f"Case {case_id} ({primary_account_id}): Rs {total_direct_amount:,.2f} direct outflow, "
        f"Risk {risk['risk_score']:.2f}/100 ({risk['recommended_action']} — SIMULATED). "
        f"Stages observed: {stage_str}. "
        f"Suspect mule accounts: {graph_metrics['suspect_mule_count']}, "
        f"circular cycles: {graph_metrics['circular_cycle_count']}."
    )


def build_all_cases(
    db: Session,
    case_seeds_path: Path | None = None,
    save_artifacts: bool = True,
) -> Dict[str, Any]:
    """Build or safely update all cases strictly from case_seeds.csv and existing DB records.

    Guarantees:
    - Idempotent: re-running never duplicates cases, case_events, or initial simulated responses.
    - Preserves all Phase 1 base tables, model_runs, v1 artifacts, and v2 artifacts.
    - Never fabricates missing records.
    """
    seeds_file = case_seeds_path or (DATA_DIR / "case_seeds.csv")
    if not seeds_file.exists():
        raise FileNotFoundError(
            f"case_seeds.csv not found at '{seeds_file}'. Phase 1 data must exist first."
        )

    seeds_df = pd.read_csv(seeds_file)
    if seeds_df.empty:
        raise ValueError(f"case_seeds.csv at '{seeds_file}' is empty.")

    shap_data = _load_shap_lookup()
    if save_artifacts:
        GRAPHS_DIR.mkdir(parents=True, exist_ok=True)

    summary_rows: List[Dict[str, Any]] = []
    processed_count = 0
    created_count = 0
    updated_count = 0

    try:
        for row in seeds_df.to_dict(orient="records"):
            case_id = str(row["case_id"])
            primary_account_id = str(row["primary_account_id"])
            victim_user_id = str(row["victim_user_id"])
            title = str(row["title"])
            scenario = str(row["scenario"])
            is_demo = bool(row["is_demo_case"])
            mule_net = (
                None
                if pd.isna(row.get("mule_network_id"))
                else str(row.get("mule_network_id"))
            )
            opened_at = pd.to_datetime(row["opened_at"]).to_pydatetime()

            # 1. Evidence graph (strictly from real DB rows)
            _, cy_payload = build_case_evidence_graph(
                db=db,
                case_id=case_id,
                primary_account_id=primary_account_id,
                victim_user_id=victim_user_id,
            )
            g_metrics = cy_payload["metrics"]

            # 2. Forensic timeline & 3-stage attack chain
            forensics = reconstruct_case_forensics(
                db=db,
                case_id=case_id,
                primary_account_id=primary_account_id,
                circular_accounts=set(g_metrics["circular_accounts"]),
            )

            # 3. Disjoint risk scoring (0.30*cyber + 0.30*financial + 0.40*network)
            risk_evidence = _gather_risk_evidence(
                db=db,
                case_id=case_id,
                primary_account_id=primary_account_id,
                graph_metrics=g_metrics,
            )
            risk = calculate_case_risk(risk_evidence)

            # 4. Attach SHAP explanations for linked counterparty accounts
            cp_ids = list(g_metrics["linked_counterparties"])
            mule_probs: Dict[str, float] = {}
            if cp_ids:
                for acc in db.query(Account).filter(Account.account_id.in_(cp_ids)).all():
                    mule_probs[acc.account_id] = float(acc.mule_probability)
            shap_block = _collect_case_shap_reasons(
                shap_data=shap_data,
                linked_counterparties=cp_ids,
                suspect_mule_accounts=list(g_metrics["suspect_mule_accounts"]),
                mule_probs=mule_probs,
            )

            total_direct_amt = float(risk_evidence["total_direct_amount"])
            summary_text = _build_case_summary_text(
                case_id=case_id,
                primary_account_id=primary_account_id,
                total_direct_amount=total_direct_amt,
                risk=risk,
                graph_metrics=g_metrics,
                forensics=forensics,
            )

            # Use latest real event timestamp as updated_at (no synthetic clock fabrication)
            latest_dt = (
                forensics["events"][-1]["timestamp"]
                if forensics["events"]
                else opened_at
            )

            details_payload = {
                "risk_breakdown": risk,
                "evidence_availability": forensics["evidence_availability"],
                "graph_metrics": {
                    k: v
                    for k, v in g_metrics.items()
                    if k not in ("linked_counterparties", "suspect_mule_accounts")
                },
                "is_simulated": True,
            }

            existing_case = db.query(Case).filter(Case.case_id == case_id).first()
            if existing_case is None:
                case_obj = Case(
                    case_id=case_id,
                    title=title,
                    scenario=scenario,
                    victim_user_id=victim_user_id,
                    primary_account_id=primary_account_id,
                    status="OPEN",
                    severity=risk["severity"],
                    cyber_score=risk["cyber_score"],
                    financial_score=risk["financial_score"],
                    network_score=risk["network_score"],
                    risk_score=risk["risk_score"],
                    recommended_action=risk["recommended_action"],
                    current_action=risk["recommended_action"],
                    total_amount=total_direct_amt,
                    mule_network_id=mule_net,
                    opened_at=opened_at,
                    updated_at=latest_dt,
                    summary=summary_text,
                    is_demo_case=is_demo,
                    shap_reasons_json=json.dumps(shap_block),
                    anomaly_details_json=json.dumps(details_payload),
                    attack_chain_json=json.dumps(forensics["attack_chain"]),
                )
                db.add(case_obj)
                db.flush()
                created_count += 1
            else:
                # Preserve analyst status/current_action if changed later; refresh derived analytics safely
                existing_case.title = title
                existing_case.scenario = scenario
                existing_case.severity = risk["severity"]
                existing_case.cyber_score = risk["cyber_score"]
                existing_case.financial_score = risk["financial_score"]
                existing_case.network_score = risk["network_score"]
                existing_case.risk_score = risk["risk_score"]
                existing_case.recommended_action = risk["recommended_action"]
                existing_case.total_amount = total_direct_amt
                existing_case.mule_network_id = mule_net
                existing_case.updated_at = latest_dt
                existing_case.summary = summary_text
                existing_case.is_demo_case = is_demo
                existing_case.shap_reasons_json = json.dumps(shap_block)
                existing_case.anomaly_details_json = json.dumps(details_payload)
                existing_case.attack_chain_json = json.dumps(forensics["attack_chain"])
                updated_count += 1

            # Idempotently sync case_events (replace this case's derived events atomically)
            db.query(CaseEvent).filter(CaseEvent.case_id == case_id).delete()
            for ev in forensics["events"]:
                db.add(
                    CaseEvent(
                        case_id=case_id,
                        seq_order=int(ev["seq_order"]),
                        stage=str(ev["stage"]),
                        event_type=str(ev["event_type"]),
                        timestamp=ev["timestamp"],
                        title=str(ev["title"]),
                        description=str(ev["description"]),
                        entity_type=str(ev["entity_type"]),
                        entity_id=str(ev["entity_id"]),
                        severity=str(ev["severity"]),
                        metadata_json=json.dumps(ev["metadata"]),
                    )
                )

            # Idempotently insert initial simulated system recommendation ONLY if none exists
            existing_initial_resp = (
                db.query(ResponseAction)
                .filter(
                    ResponseAction.case_id == case_id,
                    ResponseAction.actor_username == "system_risk_engine",
                )
                .first()
            )
            if existing_initial_resp is None:
                db.add(
                    ResponseAction(
                        case_id=case_id,
                        action=risk["recommended_action"],
                        previous_action="UNASSIGNED",
                        actor_username="system_risk_engine",
                        note=(
                            f"Initial SIMULATED recommendation from risk engine "
                            f"(score={risk['risk_score']:.2f}, band={risk['risk_band']})."
                        ),
                        is_simulated=True,
                        created_at=latest_dt,
                    )
                )

            if save_artifacts:
                (GRAPHS_DIR / f"{case_id}.json").write_text(
                    json.dumps(cy_payload, indent=2), encoding="utf-8"
                )

            summary_rows.append(
                {
                    "case_id": case_id,
                    "primary_account_id": primary_account_id,
                    "is_demo_case": is_demo,
                    "total_amount": total_direct_amt,
                    "cyber_score": risk["cyber_score"],
                    "financial_score": risk["financial_score"],
                    "network_score": risk["network_score"],
                    "risk_score": risk["risk_score"],
                    "recommended_action": risk["recommended_action"],
                    "severity": risk["severity"],
                    "risk_band": risk["risk_band"],
                    "event_count": len(forensics["events"]),
                    "graph_nodes": g_metrics["node_count"],
                    "graph_edges": g_metrics["edge_count"],
                    "circular_cycles": g_metrics["circular_cycle_count"],
                    "suspect_mule_count": g_metrics["suspect_mule_count"],
                }
            )
            processed_count += 1

        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    summary_rows.sort(key=lambda r: (-r["risk_score"], r["case_id"]))
    tier_counts: Dict[str, int] = {
        "Monitor": 0,
        "Verify": 0,
        "Step-up auth": 0,
        "Hold": 0,
        "Block+Investigate": 0,
    }
    for r in summary_rows:
        tier_counts[r["recommended_action"]] = tier_counts.get(r["recommended_action"], 0) + 1

    result: Dict[str, Any] = {
        "processed": processed_count,
        "created": created_count,
        "updated": updated_count,
        "tier_distribution": tier_counts,
        "cases_total_in_db": db.query(Case).count(),
        "case_events_total_in_db": db.query(CaseEvent).count(),
        "response_actions_total_in_db": db.query(ResponseAction).count(),
        "cases": summary_rows,
    }

    if save_artifacts:
        (ENGINE_ARTIFACTS_DIR / "cases_summary.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    create_tables()
    with SessionLocal() as db:
        result = build_all_cases(db, save_artifacts=True)

    print("=== CyberMule X — Phase 3 Case Builder Results ===")
    print(
        f"Processed: {result['processed']} (created={result['created']}, updated={result['updated']})"
    )
    print(
        f"DB Totals: cases={result['cases_total_in_db']}, "
        f"case_events={result['case_events_total_in_db']}, "
        f"response_actions={result['response_actions_total_in_db']}"
    )
    print("\nRisk Tier Distribution:")
    for tier, cnt in result["tier_distribution"].items():
        print(f"  - {tier:<20}: {cnt}")

    demo = next((c for c in result["cases"] if c["case_id"] == "CMX-1024"), None)
    if demo:
        print("\nDemo Case CMX-1024 Summary:")
        print(f"  - Account: {demo['primary_account_id']} | Direct Amount: Rs {demo['total_amount']:,.2f}")
        print(
            f"  - Scores: cyber={demo['cyber_score']:.2f}, financial={demo['financial_score']:.2f}, "
            f"network={demo['network_score']:.2f} => RISK={demo['risk_score']:.2f}/100"
        )
        print(f"  - Action (SIMULATED): {demo['recommended_action']} ({demo['severity']}, band {demo['risk_band']})")
        print(
            f"  - Graph: {demo['graph_nodes']} nodes, {demo['graph_edges']} edges, "
            f"{demo['circular_cycles']} circular cycle(s), {demo['suspect_mule_count']} suspect mule(s)"
        )
        print(f"  - Forensic timeline events: {demo['event_count']}")

    print(f"\nPhase 3 artifacts saved to: {ENGINE_ARTIFACTS_DIR}")


if __name__ == "__main__":
    main()
