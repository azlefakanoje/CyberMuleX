from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.preprocessing import StandardScaler

from app.ml.features import ANOMALY_FEATURE_COLUMNS


@dataclass
class AnomalyResult:
    """Isolation Forest model, per-login scores, and honest evaluation metrics."""

    model: IsolationForest
    scaler: StandardScaler
    scored_logins: pd.DataFrame
    metrics: Dict[str, object]


def train_isolation_forest(
    login_features: pd.DataFrame,
    seed: int = 42,
    contamination: float = 0.04,
    model_path: Path | None = None,
) -> AnomalyResult:
    """Fit Isolation Forest on observable login features (unsupervised).

    Evaluation against `is_attack_label` happens strictly AFTER fitting to report
    real Precision, Recall, F1, ROC-AUC, and PR-AUC.
    """
    if login_features.empty:
        raise ValueError("login_features DataFrame is empty.")
    missing = [c for c in ANOMALY_FEATURE_COLUMNS if c not in login_features.columns]
    if missing:
        raise ValueError(f"Missing anomaly feature columns: {missing}")

    X = login_features[ANOMALY_FEATURE_COLUMNS].to_numpy(dtype=float)
    y_true = login_features["is_attack_label"].to_numpy(dtype=int)

    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    model = IsolationForest(
        n_estimators=200,
        contamination=contamination,
        max_samples="auto",
        random_state=seed,
    )
    model.fit(X_scaled)

    # Higher raw score from decision_function means more normal -> invert for anomaly severity.
    raw_normality = model.decision_function(X_scaled)
    raw_anomaly = -raw_normality
    preds = (model.predict(X_scaled) == -1).astype(int)

    # Robust min-max scaling to 0..100 so normal logins sit low and severe ATO logins approach 95-100
    low = float(np.percentile(raw_anomaly, 1))
    high = float(np.percentile(raw_anomaly, 99.8))
    if high - low < 1e-9:
        scores_0_100 = np.zeros_like(raw_anomaly)
    else:
        scores_0_100 = np.clip((raw_anomaly - low) / (high - low) * 100.0, 0.0, 100.0)

    scored = login_features[
        [
            "login_id",
            "user_id",
            "account_id",
            "case_id",
            "timestamp",
            "location_city",
            "location_country",
            "login_hour",
            "is_new_device",
            "is_unknown_ip",
            "is_unusual_location",
            "is_vpn_or_proxy",
            "ip_reputation_score",
            "mfa_missing",
            "failed_attempts_before",
            "tx_amount_after_2h",
            "amount_to_avg_ratio",
            "is_attack_label",
        ]
    ].copy()
    scored["raw_anomaly_score"] = np.round(raw_anomaly, 5)
    scored["anomaly_score"] = np.round(scores_0_100, 2)
    scored["is_anomaly_flag"] = preds.astype(bool)

    precision = float(precision_score(y_true, preds, zero_division=0))
    recall = float(recall_score(y_true, preds, zero_division=0))
    f1 = float(f1_score(y_true, preds, zero_division=0))
    roc_auc = float(roc_auc_score(y_true, raw_anomaly)) if len(np.unique(y_true)) > 1 else 0.0
    pr_auc = (
        float(average_precision_score(y_true, raw_anomaly))
        if len(np.unique(y_true)) > 1
        else 0.0
    )
    cm = confusion_matrix(y_true, preds).tolist()

    metrics: Dict[str, object] = {
        "model_name": "Isolation Forest",
        "run_type": "anomaly_detection",
        "contamination": contamination,
        "total_logins": int(len(login_features)),
        "flagged_anomalies": int(preds.sum()),
        "true_attack_logins": int(y_true.sum()),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
        "confusion_matrix": cm,
        "feature_columns": list(ANOMALY_FEATURE_COLUMNS),
    }

    if model_path is not None:
        model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "model": model,
                "scaler": scaler,
                "feature_columns": list(ANOMALY_FEATURE_COLUMNS),
                "score_low": low,
                "score_high": high,
            },
            model_path,
        )

    return AnomalyResult(
        model=model,
        scaler=scaler,
        scored_logins=scored,
        metrics=metrics,
    )
