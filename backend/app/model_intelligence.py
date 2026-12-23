"""Model intelligence: what the existing ML system is, how it was evaluated, and why it scored a record.

Strictly read-only. Everything comes from what the Phase 2 pipelines already produced:
  * models/metrics.json, account_shap.json, mule_predictions.csv, anomaly_scores.json (v1, in use)
  * models_v2/metrics_v2.json (hardened leakage-aware re-evaluation; validation only)
  * logins.anomaly_score / accounts.mule_probability / model_runs in the database
Model pickles (*.joblib) are never loaded: they are training-only. Every artifact's integrity is checked
against the committed manifest (app/artifact_integrity.py) and reported, never assumed.
Generator ground-truth labels (is_mule_label, is_attack_label) are never returned to clients; they
appear only inside the stored evaluation metrics, which are clearly marked as synthetic.
"""
from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import artifact_integrity as integrity
from app.config import ARTIFACTS_DIR, BACKEND_DIR
from app.ml.features import (
    ANOMALY_FEATURE_COLUMNS,
    MULE_FEATURE_COLUMNS,
    MULE_FEATURE_LABELS,
    build_login_anomaly_features,
    load_tables_as_dataframes,
)
from app.models import Account, Case, LoginEvent, ModelRun, Transaction

logger = logging.getLogger("cybermulex.model_intelligence")

MODELS_DIR = ARTIFACTS_DIR / "models"
MODELS_V2_DIR = ARTIFACTS_DIR / "models_v2"
MULE_THRESHOLD = 0.5  # threshold used by mule_models.py (metrics "threshold") and the dashboard
SYNTHETIC_LABEL_SOURCE = "Synthetic generator labels (not real investigation outcomes)"

# ------------------------------------------------------------------ feature documentation (matches app/ml/features.py)
MULE_FEATURE_DESCRIPTIONS: Dict[str, str] = {
    "in_tx_count": "Number of transfers the account received.",
    "out_tx_count": "Number of transfers the account sent.",
    "total_in_amount": "Sum of amounts received (INR).",
    "total_out_amount": "Sum of amounts sent (INR).",
    "in_out_ratio": "Received ÷ (sent + ₹1,000), capped at 10. High values mean money arrives but does not leave.",
    "net_flow_ratio": "(Received − sent) ÷ (total volume + ₹1,000). Near 0 means money passes straight through.",
    "unique_in_counterparties": "Distinct accounts that sent money to this account (fan-in).",
    "unique_out_counterparties": "Distinct accounts this account sent money to (fan-out).",
    "total_counterparties": "Distinct accounts on either side of its transfers.",
    "fan_in_ratio": "Distinct senders ÷ inbound transfers (1 = every transfer from a different sender).",
    "fan_out_ratio": "Distinct receivers ÷ outbound transfers.",
    "velocity_per_day": "Transfers per day over the span between the first and last transfer (minimum 1 day).",
    "rapid_pass_through_count": "Inbound transfers followed by an outbound transfer within 60 minutes.",
    "rapid_pass_through_ratio": "Share of inbound transfers forwarded within 60 minutes.",
    "min_pass_through_minutes": "Shortest delay from an inbound to the next outbound transfer (1,440 when none).",
    "tx_burst_1h_max": "Most transfers inside any 1-hour window.",
    "circular_tx_count": "Transfers lying on short directed cycles (up to 4 accounts) in the transfer graph.",
    "circular_partner_count": "Distinct accounts it shares such cycles with.",
    "new_beneficiary_in_count": "Times other customers newly added this account as a beneficiary.",
    "avg_tx_amount": "Average transfer amount, in and out (INR).",
    "amount_cv": "Standard deviation ÷ mean of its transfer amounts (volatility).",
    "account_age_days": "Age of the owning customer's relationship, in days.",
    "balance_to_outflow_ratio": "Current balance ÷ (total sent + ₹1,000), capped at 25. Low values mean little is kept.",
}

ANOMALY_FEATURE_DOCS: Dict[str, Tuple[str, str]] = {
    "hour_sin": ("Login hour (sine)", "Login hour encoded on a 24-hour circle (with hour_cos) so 23:00 and 01:00 are close."),
    "hour_cos": ("Login hour (cosine)", "Second half of the circular login-hour encoding."),
    "is_off_hour": ("Off-hour login", "Login between 23:00 and 05:59."),
    "is_new_device": ("New device", "Login from a device not seen before for this customer."),
    "is_unknown_ip": ("Unknown IP", "Login from an IP address not seen before for this customer."),
    "is_unusual_location": ("Unusual location", "Login from outside the customer's usual locations."),
    "is_vpn_or_proxy": ("VPN or proxy", "The IP address is a known VPN or proxy."),
    "ip_reputation_score": ("IP reputation risk", "0–1 risk score of the IP address (higher is riskier)."),
    "mfa_missing": ("MFA missing", "The login did not use multi-factor authentication."),
    "failed_attempts_before": ("Failed attempts before", "Failed login attempts immediately before this login."),
    "tx_amount_after_2h": (
        "Amount sent within 2 h",
        "Total sent from the account in the 2 hours after the login (INR). Uses information from after the login.",
    ),
    "amount_to_avg_ratio": (
        "Amount vs usual",
        "Amount sent within 2 h ÷ the account's average transfer (minimum ₹500). Uses information from after the login.",
    ),
}
POST_LOGIN_FEATURES = ("tx_amount_after_2h", "amount_to_avg_ratio")

# Presentation rule for "unusual" (stated in every login explanation; not a model output).
FLAG_RARE_SHARE = 0.20  # a yes/no factor is unusual when fewer than 20% of logins have it
NUMERIC_UNUSUAL_PERCENTILE = 95.0  # a numeric factor is unusual at or above the 95th percentile


# ------------------------------------------------------------------ artifacts
_json_cache: Dict[Tuple[str, int, int], Any] = {}
REQUIREMENTS_FILE = BACKEND_DIR / "requirements.txt"


def _stamp(path: Path) -> Optional[Tuple[str, int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def artifact_info(path: Path, manifest: Optional[integrity.Manifest] = None, pins: Optional[Dict[str, str]] = None) -> dict:
    """Integrity status of one artifact against the manifest (see app/artifact_integrity.py; never unpickled)."""
    manifest = manifest if manifest is not None else integrity.load_manifest(ARTIFACTS_DIR)
    pins = pins if pins is not None else integrity.training_pins(REQUIREMENTS_FILE)
    return integrity.artifact_status(ARTIFACTS_DIR, path.relative_to(ARTIFACTS_DIR).as_posix(), manifest, pins)


def _v2_model_files(manifest: integrity.Manifest) -> List[str]:
    """The v2 model files: the manifest's inventory (its paths are validated) plus any present on disk.

    Listing from the manifest keeps the card the same whether or not the training-only files are deployed;
    absent ones are reported as NOT_DEPLOYED instead of disappearing.
    """
    listed = {rel for rel in manifest.entries if rel.startswith("models_v2/") and rel.endswith(".joblib")}
    on_disk = {f"models_v2/{p.name}" for p in MODELS_V2_DIR.glob("*.joblib")}
    return sorted(listed | on_disk)


def card_status(infos: List[dict], out_of_sync: bool) -> str:
    """A model is AVAILABLE only with evidence: every artifact the API reads for it is verified and in sync."""
    required = [a for a in infos if a["required"]]
    if any(a["status"] == integrity.INTEGRITY_FAILED for a in infos):
        return "INTEGRITY_FAILED"  # any tampered or unsafe file, served or not
    if any(a["status"] == integrity.INCOMPATIBLE for a in required):
        return "INCOMPATIBLE"
    if any(a["status"] == integrity.MISSING for a in required):
        return "ARTIFACT_MISSING"
    if not required or any(a["status"] == integrity.NOT_CONFIGURED for a in required):
        return "NOT_CONFIGURED"
    if out_of_sync:
        return "OUT_OF_SYNC"
    return "AVAILABLE"


def read_json(path: Path) -> Optional[Any]:
    """Parsed JSON artifact (cached by mtime/size), or None when missing or invalid."""
    stamp = _stamp(path)
    if stamp is None:
        return None
    if stamp not in _json_cache:
        try:
            _json_cache[stamp] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.error("Artifact %s could not be read: %s", path.name, exc)
            return None
    return _json_cache[stamp]


def read_predictions(path: Optional[Path] = None) -> Optional[Dict[str, dict]]:
    """mule_predictions.csv keyed by account, WITHOUT the generator label column."""
    path = path or MODELS_DIR / "mule_predictions.csv"
    if not path.is_file():
        return None
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            rows = {}
            for r in csv.DictReader(fh):
                r.pop("is_mule_label", None)
                rows[r["account_id"]] = r
            return rows
    except (OSError, KeyError, csv.Error) as exc:
        logger.error("mule_predictions.csv could not be read: %s", exc)
        return None


def _num(d: Any, key: str) -> Optional[float]:
    v = d.get(key) if isinstance(d, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _parse_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    # metrics.json writes naive UTC (train.py: datetime.now(timezone.utc).replace(tzinfo=None)); metrics_v2.json writes an explicit offset.
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _cm(value: Any) -> Optional[List[List[int]]]:
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r) for r in value)
    ):
        return value
    return None


def _metric_block(d: Any) -> dict:
    return {
        "precision": _num(d, "precision"),
        "recall": _num(d, "recall"),
        "f1": _num(d, "f1"),
        "roc_auc": _num(d, "roc_auc"),
        "pr_auc": _num(d, "pr_auc"),
        "confusion_matrix": _cm(d.get("confusion_matrix") if isinstance(d, dict) else None),
    }


def _slug(name: str) -> str:
    return name.lower().replace(" ", "_")


# ------------------------------------------------------------------ evaluations
def evaluations(v1: Optional[dict], v2: Optional[dict]) -> List[dict]:
    out: List[dict] = []
    if isinstance(v1, dict):
        mule = v1.get("mule_models") if isinstance(v1.get("mule_models"), list) else []
        if mule:
            first = mule[0]
            out.append({
                "key": "mule_v1_stratified_holdout",
                "task": "mule_detection",
                "title": "Random stratified hold-out (v1, in use)",
                "method": f"70/30 stratified split of accounts plus 5-fold stratified CV; threshold {MULE_THRESHOLD}.",
                "rigor": "optimistic",
                "recommended": False,
                "caveat": "Accounts from the same mule network can fall on both sides of the split, so the model sees near-copies of test accounts while training. These scores overstate real-world performance.",
                "source_artifact": "models/metrics.json",
                "generated_at": _parse_dt(v1.get("trained_at")),
                "sample_count": int(first.get("test_samples") or 0) or None,
                "positive_count": int(first.get("test_positive_count") or 0) or None,
                "models": [
                    {
                        "model_name": str(m.get("model_name")),
                        "is_selected": bool(m.get("is_selected")),
                        **_metric_block(m),
                        "cv_f1_mean": _num(m, "cv_f1_mean"),
                        "cv_roc_auc_mean": _num(m, "cv_roc_auc_mean"),
                    }
                    for m in mule
                    if isinstance(m, dict)
                ],
            })
        ad = v1.get("anomaly_detection")
        if isinstance(ad, dict):
            out.append({
                "key": "anomaly_v1_in_sample",
                "task": "anomaly_detection",
                "title": "In-sample, all logins (v1, in use)",
                "method": f"Isolation Forest fitted and scored on the same {int(ad.get('total_logins') or 0):,} logins; contamination {ad.get('contamination')}.",
                "rigor": "optimistic",
                "recommended": False,
                "caveat": "Fitted and evaluated on the same logins, using two features from after the login (transfers within 2 h).",
                "source_artifact": "models/metrics.json",
                "generated_at": _parse_dt(v1.get("trained_at")),
                "sample_count": int(ad.get("total_logins") or 0) or None,
                "positive_count": int(ad.get("true_attack_logins") or 0) or None,
                "models": [{"model_name": str(ad.get("model_name", "Isolation Forest")), "is_selected": True, **_metric_block(ad), "cv_f1_mean": None, "cv_roc_auc_mean": None}],
            })

    if isinstance(v2, dict):
        generated = _parse_dt(v2.get("generated_at"))
        grouped = v2.get("mule_detection_grouped") if isinstance(v2.get("mule_detection_grouped"), dict) else {}
        regimes = [
            ("full_features", "mule_v2_grouped_full", "Group-disjoint CV, all features (v2)", "moderate",
             "Accounts are grouped by mule network and customer so no group spans training and test.",
             "Graph features such as counterparties and cycles are still computed on the full transfer graph, so test accounts' connections are visible during training."),
            ("behaviour_only", "mule_v2_grouped_behaviour", "Group-disjoint CV, behaviour only (v2)", "moderate",
             "As above, without account age and new-beneficiary counts (features a generator could make too easy).",
             "Same graph-visibility caveat as the all-features run."),
            ("behaviour_only_inductive_subgraph", "mule_v2_inductive", "Group-disjoint CV, inductive graph (v2)", "conservative",
             "Behaviour features recomputed for each fold from the training accounts' transfer subgraph only.",
             "Closest to scoring genuinely new accounts. Still synthetic data: a measure of method robustness, not real-world performance."),
        ]
        for src, key, title, rigor, method, caveat in regimes:
            block = grouped.get(src)
            if not isinstance(block, dict):
                continue
            models = []
            for m in block.get("models") or []:
                if not isinstance(m, dict):
                    continue
                oof = m.get("oof_pooled") if isinstance(m.get("oof_pooled"), dict) else {}
                models.append({
                    "model_name": str(m.get("model_name")),
                    "is_selected": m.get("model_name") == block.get("best_model_name"),
                    **_metric_block(oof),
                    "cv_f1_mean": _num(m, "cv_f1_mean"),
                    "cv_roc_auc_mean": _num(m, "cv_roc_auc_mean"),
                })
            cm = models[0]["confusion_matrix"] if models else None
            out.append({
                "key": key,
                "task": "mule_detection",
                "title": title,
                "method": f"{method} {block.get('n_splits', 5)}-fold out-of-fold predictions pooled over all accounts.",
                "rigor": rigor,
                "recommended": rigor == "conservative",
                "caveat": caveat,
                "source_artifact": "models_v2/metrics_v2.json",
                "generated_at": generated,
                "sample_count": sum(map(sum, cm)) if cm else None,
                "positive_count": sum(cm[1]) if cm else None,
                "models": models,
            })
        oos = v2.get("anomaly_detection_oos") if isinstance(v2.get("anomaly_detection_oos"), dict) else {}
        for src, key, title, rigor, method, caveat in [
            ("login_only", "anomaly_v2_login_only", "Out-of-fold, login-time features only (v2)", "conservative",
             "Account-disjoint folds; uses only what is known at login time (no transfers after the login).",
             "Closest to scoring a login as it happens. Still synthetic data."),
            ("session_post_transfer", "anomaly_v2_session", "Out-of-fold, with post-login transfers (v2)", "moderate",
             "Account-disjoint folds; includes the two post-login transfer features.",
             "Only valid after the transfer has happened; not usable to stop a transfer in real time."),
        ]:
            block = oos.get(src)
            if not isinstance(block, dict):
                continue
            oof = block.get("oof_pooled") if isinstance(block.get("oof_pooled"), dict) else {}
            cv = block.get("cv_mean_std") if isinstance(block.get("cv_mean_std"), dict) else {}
            out.append({
                "key": key,
                "task": "anomaly_detection",
                "title": title,
                "method": f"{method} Contamination {block.get('contamination')}.",
                "rigor": rigor,
                "recommended": rigor == "conservative",
                "caveat": caveat,
                "source_artifact": "models_v2/metrics_v2.json",
                "generated_at": generated,
                "sample_count": int(block.get("total_logins") or 0) or None,
                "positive_count": int(block.get("true_attack_logins") or 0) or None,
                "models": [{"model_name": "Isolation Forest", "is_selected": True, **_metric_block(oof), "cv_f1_mean": _num(cv, "f1_mean"), "cv_roc_auc_mean": _num(cv, "roc_auc_mean")}],
            })
    for e in out:
        e["data"] = "synthetic"
        e["label_source"] = SYNTHETIC_LABEL_SOURCE
    return out


# ------------------------------------------------------------------ consistency with the database
def sync_checks(db: Session, v1: Optional[dict], predictions: Optional[Dict[str, dict]], shap: Optional[dict]) -> List[dict]:
    checks: List[dict] = []

    scores = read_json(MODELS_DIR / "anomaly_scores.json")
    if isinstance(scores, dict):
        db_rows = db.execute(select(LoginEvent.login_id, LoginEvent.anomaly_score, LoginEvent.is_anomaly_flag)).all()
        mismatched = sum(
            1 for lid, s, f in db_rows
            if lid not in scores or abs(float(scores[lid].get("anomaly_score", -1)) - float(s)) > 0.01 or bool(scores[lid].get("is_anomaly_flag")) != bool(f)
        )
        checks.append(_check("anomaly_scores", "Login anomaly scores in the database match models/anomaly_scores.json", len(db_rows), mismatched, len(scores)))
    else:
        checks.append(_unavailable("anomaly_scores", "Login anomaly scores in the database match models/anomaly_scores.json"))

    if predictions is not None:
        db_rows = db.execute(select(Account.account_id, Account.mule_probability)).all()
        mismatched = sum(
            1 for aid, p in db_rows
            if aid not in predictions or abs(float(predictions[aid].get("mule_probability") or -1) - float(p)) > 1e-4
        )
        checks.append(_check("mule_probabilities", "Account mule probabilities in the database match models/mule_predictions.csv", len(db_rows), mismatched, len(predictions)))
    else:
        checks.append(_unavailable("mule_probabilities", "Account mule probabilities in the database match models/mule_predictions.csv"))

    per_account = shap.get("per_account") if isinstance(shap, dict) else None
    if isinstance(per_account, dict):
        ids = {a for (a,) in db.execute(select(Account.account_id)).all()}
        missing = len(ids - set(per_account))
        checks.append(_check("shap_coverage", "Every account has stored SHAP reasons in models/account_shap.json", len(ids), missing, len(per_account)))
    else:
        checks.append(_unavailable("shap_coverage", "Every account has stored SHAP reasons in models/account_shap.json"))

    if isinstance(v1, dict):
        stored = {(r.model_name, r.run_type): r for r in db.scalars(select(ModelRun)).all()}
        expected = [*(v1.get("mule_models") or []), v1.get("anomaly_detection") or {}]
        mismatched = 0
        for m in expected:
            run = stored.get((m.get("model_name"), m.get("run_type")))
            if run is None or any(
                abs((getattr(run, k) or 0.0) - (_num(m, k) or 0.0)) > 1e-4 for k in ("precision", "recall", "f1", "roc_auc", "pr_auc")
            ):
                mismatched += 1
        checks.append(_check("model_runs", "model_runs table matches models/metrics.json", len(expected), mismatched, len(stored)))
    else:
        checks.append(_unavailable("model_runs", "model_runs table matches models/metrics.json"))
    return checks


def _check(key: str, label: str, total: int, mismatched: int, artifact_rows: int) -> dict:
    return {
        "key": key,
        "label": label,
        "status": "IN_SYNC" if mismatched == 0 and total > 0 else "OUT_OF_SYNC",
        "checked": total,
        "mismatched": mismatched,
        "artifact_rows": artifact_rows,
    }


def _unavailable(key: str, label: str) -> dict:
    return {"key": key, "label": label, "status": "UNAVAILABLE", "checked": 0, "mismatched": 0, "artifact_rows": 0}


# ------------------------------------------------------------------ overview
def overview(db: Session) -> dict:
    v1 = read_json(MODELS_DIR / "metrics.json")
    v2 = read_json(MODELS_V2_DIR / "metrics_v2.json")
    shap = read_json(MODELS_DIR / "account_shap.json")
    predictions = read_predictions()
    checks = sync_checks(db, v1, predictions, shap)
    check_by_key = {c["key"]: c for c in checks}
    manifest = integrity.load_manifest(ARTIFACTS_DIR)
    pins = integrity.training_pins(REQUIREMENTS_FILE)

    v1_trained = _parse_dt(v1.get("trained_at")) if isinstance(v1, dict) else None
    v2_generated = _parse_dt(v2.get("generated_at")) if isinstance(v2, dict) else None
    selected = v1.get("best_mule_model") if isinstance(v1, dict) else None
    if selected is None:
        # metrics.json missing: the in-use model is still identifiable from its stored outputs.
        selected = (shap.get("model_name") if isinstance(shap, dict) else None) or next(
            (r.get("selected_model") for r in (predictions or {}).values() if r.get("selected_model")), None
        )
    explainer = (v1.get("shap_explainer") if isinstance(v1, dict) else None) or (shap.get("explainer_type") if isinstance(shap, dict) else None) or "SHAP"
    ad = v1.get("anomaly_detection") if isinstance(v1, dict) and isinstance(v1.get("anomaly_detection"), dict) else {}

    split_counts = {"train": 0, "test": 0}
    for r in (predictions or {}).values():
        if r.get("split") in split_counts:
            split_counts[r["split"]] += 1

    def card(key, name, task, role, version, trained, learning, purpose, output, features, artifacts, sync_keys=(), details=None):
        infos = [artifact_info(p, manifest, pins) for p in artifacts]
        out_of_sync = [check_by_key[k] for k in sync_keys if check_by_key.get(k, {}).get("status") == "OUT_OF_SYNC"]
        status = card_status(infos, bool(out_of_sync))
        return {
            "key": key, "name": name, "task": task, "role": role, "version": version, "trained_at": trained,
            "learning": learning, "purpose": purpose, "output": output, "feature_count": len(features),
            "features": list(features), "status": status, "artifacts": infos, "details": details or {},
        }

    models = [
        card(
            "isolation_forest", "Isolation Forest", "anomaly_detection", "IN_USE", "Phase 2 v1", v1_trained,
            "Unsupervised: trained without labels.",
            "Flags logins that look unlike the customer population (account takeover signal).",
            f"logins.anomaly_score (0–100, rank-scaled between the 1st and 99.8th percentile) and is_anomaly_flag for the top {ad.get('contamination', 0.04):.0%} of logins.",
            ANOMALY_FEATURE_COLUMNS,
            [MODELS_DIR / "isolation_forest.joblib", MODELS_DIR / "anomaly_scores.json", MODELS_DIR / "metrics.json"],
            ("anomaly_scores",),
            {"contamination": ad.get("contamination"), "scored_logins": ad.get("total_logins"), "flagged_logins": ad.get("flagged_anomalies")},
        )
    ]
    mule_entries = [m for m in ((v1.get("mule_models") or []) if isinstance(v1, dict) else []) if isinstance(m, dict)]
    if not any(m.get("model_name") == selected for m in mule_entries) and selected:
        # Training metadata is missing, but this model still produces accounts.mule_probability.
        mule_entries.insert(0, {"model_name": selected, "threshold": MULE_THRESHOLD})
    for m in mule_entries:
        name = str(m.get("model_name"))
        is_sel = name == selected
        artifacts = [MODELS_DIR / f"{_slug(name)}_mule.joblib"]
        if is_sel:
            artifacts += [MODELS_DIR / "mule_predictions.csv", MODELS_DIR / "account_shap.json", MODELS_DIR / "mule_features_snapshot.csv", MODELS_DIR / "metrics.json"]
        if name == "XGBoost":
            artifacts.append(MODELS_DIR / "xgboost_shap.json")
        if not is_sel:
            artifacts.append(MODELS_DIR / "metrics.json")  # where a candidate's evaluation comes from
        models.append(card(
            f"mule_{_slug(name)}", name, "mule_detection", "IN_USE" if is_sel else "CANDIDATE", "Phase 2 v1", v1_trained,
            "Supervised on synthetic generator labels.",
            "Estimates how likely an account is a money mule from its transfer behaviour." if is_sel
            else "Compared against the selected model on the same split; not used for scoring.",
            f"accounts.mule_probability (0–1); flagged at ≥ {MULE_THRESHOLD}. Explained with SHAP ({explainer})." if is_sel
            else "Probabilities stored in mule_predictions.csv for comparison only.",
            MULE_FEATURE_COLUMNS,
            artifacts,
            ("mule_probabilities", "shap_coverage", "model_runs") if is_sel else ("model_runs",),
            {"train_accounts": split_counts["train"], "test_accounts": split_counts["test"], "threshold": m.get("threshold")} if is_sel else {"threshold": m.get("threshold")},
        ))
    if isinstance(v2, dict):
        models.append(card(
            "v2_validation", "Hardened v2 validation models", "validation", "VALIDATION", str(v2.get("pipeline_version", "v2")), v2_generated,
            "Re-trained per fold for evaluation only.",
            "Leakage-aware re-evaluation of the same model types (group-disjoint folds, login-time-only anomaly features, inductive graph features).",
            "Evaluation metrics and held-out SHAP summaries only; these models do not score any record in the app.",
            MULE_FEATURE_COLUMNS,
            [MODELS_V2_DIR / "metrics_v2.json", *(ARTIFACTS_DIR / rel for rel in _v2_model_files(manifest))],
        ))

    global_importance = []
    if isinstance(shap, dict) and isinstance(shap.get("global_importance"), list):
        global_importance.append({
            "key": "in_use_all_accounts",
            "title": f"{shap.get('model_name', selected)} (in use) — all {len(shap.get('per_account') or {})} accounts",
            "note": "Mean |SHAP| over every scored account, including the accounts the model was trained on.",
            "features": [_importance(f) for f in shap["global_importance"] if isinstance(f, dict)],
        })
    held = (((v2 or {}).get("mule_detection_grouped") or {}).get("full_features") or {}).get("shap_test_only_summary") if isinstance(v2, dict) else None
    if isinstance(held, dict) and isinstance(held.get("top_global_features"), list):
        global_importance.append({
            "key": "v2_held_out",
            "title": f"{held.get('model_name')} (v2) — {held.get('test_sample_count')} held-out accounts only",
            "note": "Mean |SHAP| computed only on accounts the fold's model never saw.",
            "features": [_importance(f) for f in held["top_global_features"] if isinstance(f, dict)],
        })

    in_sample_share = round(100.0 * split_counts["train"] / max(1, sum(split_counts.values())), 1)
    evals = evaluations(v1, v2)
    by_key = {e["key"]: e for e in evals}

    def _sel(key: str) -> dict:
        models = (by_key.get(key) or {}).get("models") or []
        return next((m for m in models if m["is_selected"]), models[0] if models else {})

    strict_mule = _sel("mule_v2_inductive")
    strict_anomaly = _sel("anomaly_v2_login_only")
    v1_mule = _sel("mule_v1_stratified_holdout")
    gap_text = (
        f"The v1 mule metrics (F1 {v1_mule.get('f1')}) come from a random split where related accounts appear in both training and test. "
        f"The strictest v2 run (inductive graph) gives F1 {strict_mule.get('f1')} and precision {strict_mule.get('precision')}, the more realistic expectation."
        if v1_mule.get("f1") is not None and strict_mule.get("f1") is not None
        else "The in-use evaluation artifact (models/metrics.json) is missing, so the in-use model's own evaluation cannot be shown."
        if not isinstance(v1, dict)
        else "The v1 mule metrics come from a random split where related accounts appear in both training and test, so they are optimistic."
    )
    fp_text = (
        f" In the strictest v2 anomaly run (login-time features only), {round(100 * (1 - strict_anomaly['precision']))}% of flagged logins were normal."
        if strict_anomaly.get("precision") is not None
        else ""
    )
    limitations = [
        {"key": "synthetic", "title": "Synthetic data only",
         "detail": "Every metric is measured against labels created by the data generator, not confirmed fraud outcomes. None of these numbers describe real-world performance."},
        {"key": "optimistic_v1", "title": "The in-use evaluation is optimistic",
         "detail": gap_text},
        {"key": "in_sample_scores", "title": f"{in_sample_share}% of mule probabilities are in-sample",
         "detail": f"{split_counts['train']} of {sum(split_counts.values())} accounts were part of the model's training data, so their probabilities are more confident than a new account's would be."},
        {"key": "false_positives", "title": "Expected false positives",
         "detail": "The anomaly detector always flags its top share of logins by design (contamination), so some flagged logins are legitimate: travel, new phones, VPN use." + fp_text + " High-volume legitimate accounts (merchants, payroll) can resemble mule fan-in/fan-out."},
        {"key": "post_login_features", "title": "Anomaly scores use post-login information",
         "detail": "Two of the twelve anomaly features look at transfers in the 2 hours after the login, so the in-use score cannot be produced at the moment of login."},
        {"key": "relative_scores", "title": "Anomaly scores are relative ranks",
         "detail": "0–100 is a rescaling of the Isolation Forest output against this population, not a probability. The same login could score differently against a different population."},
        {"key": "partial_shap", "title": "Stored SHAP reasons are partial",
         "detail": "Only the top 5 contributions per account (of 23 features) are stored, so they explain the main drivers but do not sum to the full prediction."},
        {"key": "not_confirmation", "title": "Predictions are not findings",
         "detail": "A high score means the behaviour resembles the synthetic mule/attack patterns. Only an investigation can confirm fraud; scores never trigger any action."},
    ]

    return {
        "generated_at": datetime.now(timezone.utc),
        "data_notice": "All models were trained and evaluated on synthetic data. Metrics are not real-world performance.",
        "selected_mule_model": selected,
        "artifact_manifest": integrity.manifest_summary(manifest),
        "models": models,
        "evaluations": evals,
        "sync_checks": checks,
        "global_importance": global_importance,
        "features": {
            "mule": [{"feature": f, "label": MULE_FEATURE_LABELS.get(f, f), "description": MULE_FEATURE_DESCRIPTIONS.get(f, "")} for f in MULE_FEATURE_COLUMNS],
            "anomaly": [
                {"feature": f, "label": ANOMALY_FEATURE_DOCS.get(f, (f, ""))[0], "description": ANOMALY_FEATURE_DOCS.get(f, ("", ""))[1], "post_login": f in POST_LOGIN_FEATURES}
                for f in ANOMALY_FEATURE_COLUMNS
            ],
        },
        "limitations": limitations,
    }


def _importance(f: dict) -> dict:
    feature = str(f.get("feature"))
    return {"feature": feature, "label": str(f.get("label") or MULE_FEATURE_LABELS.get(feature, feature)), "mean_abs_shap": _num(f, "mean_abs_shap")}


# ------------------------------------------------------------------ account (mule) explanations
def _account_cases(db: Session, account_ids: List[str]) -> Dict[str, List[Tuple[str, str]]]:
    if not account_ids:
        return {}
    rows = db.execute(
        select(Transaction.sender_account_id, Transaction.receiver_account_id, Case.case_id, Case.status)
        .join(Case, Case.case_id == Transaction.case_id)
        .where((Transaction.sender_account_id.in_(account_ids)) | (Transaction.receiver_account_id.in_(account_ids)))
    ).all()
    out: Dict[str, set] = {}
    wanted = set(account_ids)
    for s, r, cid, status in rows:
        for a in (s, r):
            if a in wanted:
                out.setdefault(a, set()).add((cid, status))
    return {a: sorted(v) for a, v in out.items()}


def list_scored_accounts(db: Session, limit: int, query: Optional[str]) -> dict:
    stmt = select(Account.account_id, Account.mule_probability, Account.mule_network_id)
    count_stmt = select(func.count()).select_from(Account)
    if query:
        stmt = stmt.where(Account.account_id.ilike(f"%{query}%"))
        count_stmt = count_stmt.where(Account.account_id.ilike(f"%{query}%"))
    rows = db.execute(stmt.order_by(Account.mule_probability.desc(), Account.account_id).limit(limit)).all()
    predictions = read_predictions() or {}
    cases = _account_cases(db, [r[0] for r in rows])
    return {
        "total": int(db.scalar(count_stmt) or 0),
        "threshold": MULE_THRESHOLD,
        "items": [
            {
                "account_id": a,
                "mule_probability": round(float(p), 4),
                "flagged": float(p) >= MULE_THRESHOLD,
                "mule_network_id": n,
                "split": (predictions.get(a) or {}).get("split"),
                "case_count": len(cases.get(a, [])),
            }
            for a, p, n in rows
        ],
    }


def account_explanation(db: Session, account_id: str) -> Optional[dict]:
    row = db.execute(select(Account.account_id, Account.mule_probability, Account.mule_network_id, Account.account_type).where(Account.account_id == account_id)).first()
    if row is None:
        return None
    shap = read_json(MODELS_DIR / "account_shap.json")
    predictions = read_predictions() or {}
    pred = predictions.get(account_id) or {}
    reasons = []
    if isinstance(shap, dict) and isinstance(shap.get("per_account"), dict):
        for r in shap["per_account"].get(account_id) or []:
            if not isinstance(r, dict) or _num(r, "shap_value") is None:
                continue
            feature = str(r.get("feature"))
            reasons.append({
                "feature": feature,
                "label": str(r.get("label") or MULE_FEATURE_LABELS.get(feature, feature)),
                "description": MULE_FEATURE_DESCRIPTIONS.get(feature, ""),
                "value": _num(r, "value"),
                "shap_value": _num(r, "shap_value"),
                "direction": "INCREASES_RISK" if _num(r, "shap_value") >= 0 else "DECREASES_RISK",
            })
    candidates = []
    for name in ("logistic_regression", "random_forest", "xgboost"):
        v = pred.get(f"{name}_prob")
        try:
            candidates.append({"model_name": name.replace("_", " ").title().replace("Xgboost", "XGBoost"), "probability": round(float(v), 4)})
        except (TypeError, ValueError):
            continue
    probability = round(float(row.mule_probability), 4)
    return {
        "account_id": account_id,
        "account_type": row.account_type,
        "mule_network_id": row.mule_network_id,
        "model_name": (shap or {}).get("model_name") if isinstance(shap, dict) else None,
        "explainer_type": (shap or {}).get("explainer_type") if isinstance(shap, dict) else None,
        "mule_probability": probability,
        "threshold": MULE_THRESHOLD,
        "prediction": "FLAGGED" if probability >= MULE_THRESHOLD else "NOT_FLAGGED",
        "split": pred.get("split"),
        "base_value": _num(shap, "base_value") if isinstance(shap, dict) else None,
        "reasons": reasons,
        "reasons_are_partial": len(reasons) < len(MULE_FEATURE_COLUMNS),
        "feature_count": len(MULE_FEATURE_COLUMNS),
        "candidate_probabilities": candidates,
        "linked_cases": [{"case_id": c, "status": s} for c, s in _account_cases(db, [account_id]).get(account_id, [])],
        "explanation_available": bool(reasons),
    }


# ------------------------------------------------------------------ login (anomaly) explanations
@dataclass
class _LoginFeatureCache:
    key: Tuple
    frame: pd.DataFrame


_login_cache: Optional[_LoginFeatureCache] = None


def _login_features(db: Session) -> pd.DataFrame:
    """Exact Isolation Forest inputs for every login (rebuilt only when the underlying data changes)."""
    global _login_cache
    key = tuple(
        db.execute(
            select(func.count(LoginEvent.login_id), func.max(LoginEvent.timestamp))
        ).one()
    ) + tuple(db.execute(select(func.count(Transaction.tx_id), func.max(Transaction.timestamp))).one())
    if _login_cache is None or _login_cache.key != key:
        frame = build_login_anomaly_features(load_tables_as_dataframes(db))
        frame = frame.drop(columns=[c for c in ("is_attack_label",) if c in frame.columns])
        _login_cache = _LoginFeatureCache(key, frame.set_index("login_id"))
    return _login_cache.frame


def list_scored_logins(db: Session, limit: int, flagged_only: bool) -> dict:
    stmt = select(LoginEvent.login_id, LoginEvent.account_id, LoginEvent.timestamp, LoginEvent.anomaly_score, LoginEvent.is_anomaly_flag, LoginEvent.case_id)
    count_stmt = select(func.count()).select_from(LoginEvent)
    if flagged_only:
        stmt = stmt.where(LoginEvent.is_anomaly_flag.is_(True))
        count_stmt = count_stmt.where(LoginEvent.is_anomaly_flag.is_(True))
    rows = db.execute(stmt.order_by(LoginEvent.anomaly_score.desc(), LoginEvent.login_id).limit(limit)).all()
    return {
        "total": int(db.scalar(count_stmt) or 0),
        "flag_threshold": _flag_threshold(db),
        "items": [
            {"login_id": l, "account_id": a, "timestamp": t, "anomaly_score": round(float(s), 2), "flagged": bool(f), "case_id": c}
            for l, a, t, s, f, c in rows
        ],
    }


def _flag_threshold(db: Session) -> Optional[float]:
    v = db.scalar(select(func.min(LoginEvent.anomaly_score)).where(LoginEvent.is_anomaly_flag.is_(True)))
    return round(float(v), 2) if v is not None else None


def login_explanation(db: Session, login_id: str) -> Optional[dict]:
    login = db.execute(
        select(LoginEvent.login_id, LoginEvent.account_id, LoginEvent.timestamp, LoginEvent.anomaly_score, LoginEvent.is_anomaly_flag, LoginEvent.case_id, LoginEvent.login_hour, LoginEvent.location_city, LoginEvent.location_country)
        .where(LoginEvent.login_id == login_id)
    ).first()
    if login is None:
        return None
    frame = _login_features(db)
    total = len(frame)
    rank = int(db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.anomaly_score > login.anomaly_score)) or 0) + 1
    factors = []
    if login_id in frame.index:
        row = frame.loc[login_id]
        for f in ANOMALY_FEATURE_COLUMNS:
            if f in ("hour_sin", "hour_cos"):
                continue  # presented through is_off_hour and the login hour itself
            col = frame[f].astype(float)
            value = float(row[f])
            binary = set(col.unique()) <= {0.0, 1.0}
            label, desc = ANOMALY_FEATURE_DOCS[f]
            if binary:
                share = float((col == 1.0).mean())
                unusual = value == 1.0 and share < FLAG_RARE_SHARE
                comparison = f"{share:.1%} of logins have this"
                percentile = None
            else:
                percentile = float((col < value).mean() * 100.0)
                share = None
                unusual = percentile >= NUMERIC_UNUSUAL_PERCENTILE
                comparison = f"Higher than {percentile:.1f}% of logins (median {float(col.median()):,.2f})"
            factors.append({
                "feature": f, "label": label, "description": desc, "kind": "flag" if binary else "number",
                "value": value, "population_share": share, "percentile": percentile,
                "unusual": bool(unusual), "comparison": comparison, "post_login": f in POST_LOGIN_FEATURES,
            })
    factors.sort(key=lambda x: (not x["unusual"], -(x["percentile"] or 0.0), x["population_share"] if x["population_share"] is not None else 1.0))
    return {
        "login_id": login.login_id,
        "account_id": login.account_id,
        "timestamp": login.timestamp,
        "login_hour": login.login_hour,
        "location": ", ".join(p for p in (login.location_city, login.location_country) if p),
        "anomaly_score": round(float(login.anomaly_score), 2),
        "flagged": bool(login.is_anomaly_flag),
        "flag_threshold": _flag_threshold(db),
        "rank": rank,
        "population": total,
        "case_id": login.case_id,
        "model_name": "Isolation Forest",
        "method": "Isolation Forest has no per-feature attribution. Each factor compares this login's model input with all scored logins; rare values are what make a login easy to isolate.",
        "unusual_rule": f"Yes/no factors are unusual when fewer than {FLAG_RARE_SHARE:.0%} of logins share them; numbers at or above the {NUMERIC_UNUSUAL_PERCENTILE:.0f}th percentile.",
        "factors": factors,
        "explanation_available": bool(factors),
    }
