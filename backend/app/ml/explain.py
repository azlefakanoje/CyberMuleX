from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import shap
from sklearn.pipeline import Pipeline

from app.ml.features import MULE_FEATURE_COLUMNS, MULE_FEATURE_LABELS


def _extract_positive_class_shap(raw_values: Any) -> np.ndarray:
    """Normalize SHAP output across XGBoost/RF/Linear/SHAP 0.47 shapes to (n_samples, n_features)."""
    if isinstance(raw_values, list):
        # Older binary classifiers return [class_0_array, class_1_array]
        arr = np.asarray(raw_values[1], dtype=float)
    elif hasattr(raw_values, "values"):
        arr = np.asarray(raw_values.values, dtype=float)
    else:
        arr = np.asarray(raw_values, dtype=float)

    if arr.ndim == 3:
        # RandomForest in SHAP >=0.45 returns (n_samples, n_features, 2)
        arr = arr[:, :, 1]
    if arr.ndim != 2:
        raise ValueError(f"Unexpected SHAP values shape: {arr.shape}")
    return arr


def _build_reason_sentence(feature: str, value: float, shap_val: float) -> str:
    label = MULE_FEATURE_LABELS.get(feature, feature)
    direction = "increases" if shap_val >= 0 else "reduces"
    if abs(value) >= 1000:
        val_str = f"{value:,.0f}"
    elif float(value).is_integer():
        val_str = f"{int(value)}"
    else:
        val_str = f"{value:.2f}"
    return f"{label} ({val_str}) {direction} mule risk"


def compute_shap_explanations(
    model_name: str,
    model: Any,
    mule_features: pd.DataFrame,
    X_background: pd.DataFrame,
    top_k: int = 5,
    output_path: Path | None = None,
) -> Dict[str, Any]:
    """Compute global and per-account SHAP explanations for the selected mule classifier."""
    X_all = mule_features[MULE_FEATURE_COLUMNS].copy()
    X_all_np = X_all.to_numpy(dtype=float)
    X_bg = X_background[MULE_FEATURE_COLUMNS].copy()

    if isinstance(model, Pipeline):
        # Logistic Regression wrapped in StandardScaler + LogisticRegression
        scaler = model.named_steps["scaler"]
        clf = model.named_steps["clf"]
        X_bg_proc = scaler.transform(X_bg)
        X_all_proc = scaler.transform(X_all)
        explainer = shap.LinearExplainer(clf, X_bg_proc)
        raw_shap = explainer.shap_values(X_all_proc)
        explainer_type = "LinearExplainer"
        base_value = float(np.asarray(explainer.expected_value).reshape(-1)[-1])
    else:
        # Random Forest or XGBoost
        explainer = shap.TreeExplainer(model)
        raw_shap = explainer.shap_values(X_all)
        explainer_type = "TreeExplainer"
        ev = np.asarray(explainer.expected_value).reshape(-1)
        base_value = float(ev[-1])

    shap_matrix = _extract_positive_class_shap(raw_shap)
    mean_abs = np.mean(np.abs(shap_matrix), axis=0)
    order = np.argsort(mean_abs)[::-1]

    global_importance: List[Dict[str, Any]] = [
        {
            "feature": MULE_FEATURE_COLUMNS[i],
            "label": MULE_FEATURE_LABELS.get(MULE_FEATURE_COLUMNS[i], MULE_FEATURE_COLUMNS[i]),
            "mean_abs_shap": round(float(mean_abs[i]), 5),
        }
        for i in order
    ]

    per_account: Dict[str, List[Dict[str, Any]]] = {}
    account_ids = mule_features["account_id"].astype(str).tolist()
    for row_idx, acc_id in enumerate(account_ids):
        row_shap = shap_matrix[row_idx]
        top_idx = np.argsort(np.abs(row_shap))[::-1][:top_k]
        reasons: List[Dict[str, Any]] = []
        for f_idx in top_idx:
            feat = MULE_FEATURE_COLUMNS[int(f_idx)]
            val = float(X_all_np[row_idx, int(f_idx)])
            sv = float(row_shap[int(f_idx)])
            reasons.append(
                {
                    "feature": feat,
                    "label": MULE_FEATURE_LABELS.get(feat, feat),
                    "value": round(val, 4),
                    "shap_value": round(sv, 5),
                    "impact": "INCREASES_RISK" if sv >= 0 else "DECREASES_RISK",
                    "explanation": _build_reason_sentence(feat, val, sv),
                }
            )
        per_account[acc_id] = reasons

    payload: Dict[str, Any] = {
        "model_name": model_name,
        "explainer_type": explainer_type,
        "base_value": round(base_value, 5),
        "global_importance": global_importance,
        "per_account": per_account,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    return payload


def load_account_shap_reasons(account_id: str, shap_path: Path) -> List[Dict[str, Any]]:
    """Load persisted SHAP reasons for a specific account ID."""
    if not shap_path.exists():
        raise FileNotFoundError(
            f"SHAP artifact not found at {shap_path}. Run ML pipeline first: python -m app.ml.train"
        )
    data = json.loads(shap_path.read_text(encoding="utf-8"))
    per_account = data.get("per_account", {})
    if account_id not in per_account:
        return []
    return list(per_account[account_id])
