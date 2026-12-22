from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_validate, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from app.ml.features import MULE_FEATURE_COLUMNS


@dataclass
class MuleTrainingOutput:
    """Artifacts, held-out comparison metrics, and per-account probabilities."""

    models: Dict[str, Any]
    metrics_by_model: List[Dict[str, Any]]
    best_model_name: str
    X_train: pd.DataFrame
    X_test: pd.DataFrame
    y_train: pd.Series
    y_test: pd.Series
    account_predictions: pd.DataFrame


def _evaluate_binary(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    y_pred = (y_prob >= threshold).astype(int)
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "confusion_matrix": confusion_matrix(y_true, y_pred).tolist(),
        "threshold": threshold,
    }


def train_and_compare_mule_models(
    mule_features: pd.DataFrame,
    seed: int = 42,
    test_size: float = 0.30,
    models_dir: Path | None = None,
) -> MuleTrainingOutput:
    """Train Logistic Regression, Random Forest, and XGBoost on identical splits.

    Reports held-out Precision, Recall, F1, ROC-AUC, PR-AUC, Confusion Matrix,
    plus 5-fold Stratified Cross-Validation means to guard against small-sample variance.
    """
    if mule_features.empty:
        raise ValueError("mule_features DataFrame is empty.")
    missing = [c for c in MULE_FEATURE_COLUMNS if c not in mule_features.columns]
    if missing:
        raise ValueError(f"Missing mule feature columns: {missing}")

    X = mule_features[MULE_FEATURE_COLUMNS].copy()
    y = mule_features["is_mule_label"].astype(int).copy()

    if len(np.unique(y)) < 2:
        raise ValueError("Mule label column must contain both normal (0) and mule (1) classes.")

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=test_size,
        random_state=seed,
        stratify=y,
    )

    neg_count = int((y_train == 0).sum())
    pos_count = int((y_train == 1).sum())
    scale_pos_weight = float(neg_count / max(pos_count, 1))

    candidates: Dict[str, Any] = {
        "Logistic Regression": Pipeline(
            steps=[
                ("scaler", StandardScaler()),
                (
                    "clf",
                    LogisticRegression(
                        C=0.6,
                        max_iter=2000,
                        class_weight="balanced",
                        random_state=seed,
                    ),
                ),
            ]
        ),
        "Random Forest": RandomForestClassifier(
            n_estimators=250,
            max_depth=7,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=seed,
            n_jobs=1,
        ),
        "XGBoost": XGBClassifier(
            n_estimators=180,
            max_depth=4,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            reg_lambda=1.5,
            scale_pos_weight=scale_pos_weight,
            eval_metric="logloss",
            random_state=seed,
            n_jobs=1,
        ),
    }

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    metrics_list: List[Dict[str, Any]] = []

    for name, model in candidates.items():
        # Honest 5-fold CV on full observable dataset
        cv_scores = cross_validate(
            model,
            X,
            y,
            cv=cv,
            scoring=["precision", "recall", "f1", "roc_auc"],
            n_jobs=1,
        )
        # Fit strictly on X_train, evaluate on unseen X_test
        model.fit(X_train, y_train)
        y_prob_test = model.predict_proba(X_test)[:, 1]
        test_metrics = _evaluate_binary(y_test.to_numpy(), y_prob_test, threshold=0.5)

        entry: Dict[str, Any] = {
            "model_name": name,
            "run_type": "mule_detection",
            "train_samples": int(len(X_train)),
            "test_samples": int(len(X_test)),
            "test_positive_count": int(y_test.sum()),
            **test_metrics,
            "cv_precision_mean": round(float(np.mean(cv_scores["test_precision"])), 4),
            "cv_recall_mean": round(float(np.mean(cv_scores["test_recall"])), 4),
            "cv_f1_mean": round(float(np.mean(cv_scores["test_f1"])), 4),
            "cv_roc_auc_mean": round(float(np.mean(cv_scores["test_roc_auc"])), 4),
            "is_selected": False,
        }
        metrics_list.append(entry)

    # Select best model dynamically: prioritize held-out F1, then held-out ROC-AUC, then CV ROC-AUC
    best_entry = max(
        metrics_list,
        key=lambda m: (m["f1"], m["roc_auc"], m["cv_roc_auc_mean"]),
    )
    best_entry["is_selected"] = True
    best_model_name = str(best_entry["model_name"])
    best_model = candidates[best_model_name]

    # Generate account-level probabilities from ALL 3 models for comparison transparency
    pred_df = mule_features[
        ["account_id", "user_id", "mule_network_id", "is_mule_label"]
    ].copy()
    test_idx = set(X_test.index.tolist())
    pred_df["split"] = [
        "test" if idx in test_idx else "train" for idx in mule_features.index.tolist()
    ]
    for name, model in candidates.items():
        col_key = name.lower().replace(" ", "_") + "_prob"
        pred_df[col_key] = np.round(model.predict_proba(X)[:, 1], 4)

    pred_df["mule_probability"] = np.round(best_model.predict_proba(X)[:, 1], 4)
    pred_df["selected_model"] = best_model_name

    if models_dir is not None:
        models_dir.mkdir(parents=True, exist_ok=True)
        for name, model in candidates.items():
            fname = name.lower().replace(" ", "_") + "_mule.joblib"
            joblib.dump(
                {
                    "model_name": name,
                    "model": model,
                    "feature_columns": list(MULE_FEATURE_COLUMNS),
                },
                models_dir / fname,
            )

    return MuleTrainingOutput(
        models=candidates,
        metrics_by_model=metrics_list,
        best_model_name=best_model_name,
        X_train=X_train,
        X_test=X_test,
        y_train=y_train,
        y_test=y_test,
        account_predictions=pred_df,
    )
