from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import joblib
import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from app.ml.explain import _build_reason_sentence, _extract_positive_class_shap
from app.ml.features import (
    ANOMALY_FEATURE_COLUMNS,
    MULE_FEATURE_COLUMNS,
    MULE_FEATURE_LABELS,
    build_mule_features,
)

# Login-time features ONLY — strictly NO future look-ahead (excludes tx_amount_after_2h & amount_to_avg_ratio)
LOGIN_ONLY_ANOMALY_FEATURES: List[str] = [
    c
    for c in ANOMALY_FEATURE_COLUMNS
    if c not in ("tx_amount_after_2h", "amount_to_avg_ratio")
]

# Post-login / session-level features (includes 2h post-login transfer amount; valid only after transfer occurs)
SESSION_ANOMALY_FEATURES: List[str] = list(ANOMALY_FEATURE_COLUMNS)

# Behaviour-only mule features (ablation excluding account_age_days and new_beneficiary_in_count)
EXCLUDED_ABLATION_FEATURES: Tuple[str, ...] = (
    "account_age_days",
    "new_beneficiary_in_count",
)
BEHAVIOUR_ONLY_MULE_FEATURES: List[str] = [
    c for c in MULE_FEATURE_COLUMNS if c not in EXCLUDED_ABLATION_FEATURES
]


def _safe_binary_metrics(
    y_true: np.ndarray,
    scores: np.ndarray,
    y_pred: np.ndarray,
) -> Dict[str, Any]:
    has_both = len(np.unique(y_true)) > 1
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, scores)), 4) if has_both else 0.0,
        "pr_auc": (
            round(float(average_precision_score(y_true, scores)), 4) if has_both else 0.0
        ),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
    }


def build_mule_groups(mule_df: pd.DataFrame) -> np.ndarray:
    """Group mule accounts by mule_network_id; each non-mule account is a singleton group."""
    groups = [
        str(net) if pd.notna(net) and str(net).strip() != "" else f"NORMAL_{acc}"
        for net, acc in zip(mule_df["mule_network_id"], mule_df["account_id"])
    ]
    return np.asarray(groups, dtype=object)


def _make_mule_candidates(seed: int, scale_pos_weight: float) -> Dict[str, Any]:
    return {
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


def evaluate_isolation_forest_oos(
    login_features: pd.DataFrame,
    feature_cols: List[str],
    mode_name: str,
    seed: int = 42,
    contamination: float = 0.04,
    n_splits: int = 5,
    model_path: Path | None = None,
) -> Dict[str, Any]:
    """Out-of-sample Isolation Forest evaluation using account-grouped StratifiedGroupKFold.

    Each account's logins stay strictly in either train or validation in every fold.
    StandardScaler and IsolationForest are fitted strictly on training logins only.
    """
    if login_features.empty:
        raise ValueError("login_features is empty.")

    X = login_features[feature_cols].to_numpy(dtype=float)
    y = login_features["is_attack_label"].to_numpy(dtype=int)
    groups = login_features["account_id"].astype(str).to_numpy()

    sgkf = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    oof_raw = np.zeros(len(login_features), dtype=float)
    oof_pred = np.zeros(len(login_features), dtype=int)
    fold_metrics: List[Dict[str, Any]] = []
    account_overlap_max = 0

    for fold_idx, (tr_idx, va_idx) in enumerate(sgkf.split(X, y, groups)):
        tr_accs = set(groups[tr_idx])
        va_accs = set(groups[va_idx])
        account_overlap_max = max(account_overlap_max, len(tr_accs & va_accs))

        scaler = StandardScaler()
        X_tr_sc = scaler.fit_transform(X[tr_idx])
        X_va_sc = scaler.transform(X[va_idx])

        model = IsolationForest(
            n_estimators=200,
            contamination=contamination,
            max_samples="auto",
            random_state=seed + fold_idx,
        )
        model.fit(X_tr_sc)

        va_raw = -model.decision_function(X_va_sc)
        va_pred = (model.predict(X_va_sc) == -1).astype(int)
        oof_raw[va_idx] = va_raw
        oof_pred[va_idx] = va_pred

        fm = _safe_binary_metrics(y[va_idx], va_raw, va_pred)
        fm["fold"] = fold_idx + 1
        fm["val_samples"] = int(len(va_idx))
        fm["val_attacks"] = int(y[va_idx].sum())
        fm["val_flagged"] = int(va_pred.sum())
        fold_metrics.append(fm)

    pooled = _safe_binary_metrics(y, oof_raw, oof_pred)

    # Also evaluate fold 1 held-out split artifact & save train-only fitted model
    tr0, va0 = next(sgkf.split(X, y, groups))
    scaler0 = StandardScaler()
    X_tr0_sc = scaler0.fit_transform(X[tr0])
    X_va0_sc = scaler0.transform(X[va0])
    model0 = IsolationForest(
        n_estimators=200,
        contamination=contamination,
        max_samples="auto",
        random_state=seed,
    )
    model0.fit(X_tr0_sc)
    va0_raw = -model0.decision_function(X_va0_sc)
    va0_pred = (model0.predict(X_va0_sc) == -1).astype(int)
    holdout_metrics = _safe_binary_metrics(y[va0], va0_raw, va0_pred)

    # Sensitivity check with prevalence-aligned contamination (~0.017 matches 25/1493 attacks)
    prevalence = float(np.clip(y.mean(), 0.005, 0.25))
    tr_prev_sc = StandardScaler().fit(X[tr0])
    m_prev = IsolationForest(
        n_estimators=200,
        contamination=prevalence,
        max_samples="auto",
        random_state=seed,
    ).fit(tr_prev_sc.transform(X[tr0]))
    va0_prev_raw = -m_prev.decision_function(tr_prev_sc.transform(X[va0]))
    va0_prev_pred = (m_prev.predict(tr_prev_sc.transform(X[va0])) == -1).astype(int)
    holdout_prevalence_aligned = _safe_binary_metrics(y[va0], va0_prev_raw, va0_prev_pred)
    holdout_prevalence_aligned["contamination"] = round(prevalence, 4)

    min_atk = float(oof_raw[y == 1].min())
    max_norm = float(oof_raw[y == 0].max())

    if model_path is not None:
        model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "mode": mode_name,
                "model": model0,
                "scaler": scaler0,
                "feature_columns": list(feature_cols),
                "contamination": contamination,
            },
            model_path,
        )

    return {
        "mode": mode_name,
        "uses_future_window": mode_name != "login_only",
        "feature_count": len(feature_cols),
        "feature_columns": list(feature_cols),
        "contamination": contamination,
        "total_logins": int(len(login_features)),
        "true_attack_logins": int(y.sum()),
        "oof_flagged": int(oof_pred.sum()),
        "account_overlap_max": int(account_overlap_max),
        "oof_pooled": pooled,
        "cv_mean_std": {
            "precision_mean": round(float(np.mean([f["precision"] for f in fold_metrics])), 4),
            "precision_std": round(float(np.std([f["precision"] for f in fold_metrics])), 4),
            "recall_mean": round(float(np.mean([f["recall"] for f in fold_metrics])), 4),
            "recall_std": round(float(np.std([f["recall"] for f in fold_metrics])), 4),
            "f1_mean": round(float(np.mean([f["f1"] for f in fold_metrics])), 4),
            "f1_std": round(float(np.std([f["f1"] for f in fold_metrics])), 4),
            "roc_auc_mean": round(float(np.mean([f["roc_auc"] for f in fold_metrics])), 4),
            "roc_auc_std": round(float(np.std([f["roc_auc"] for f in fold_metrics])), 4),
        },
        "oof_score_separation": {
            "min_attack_raw": round(min_atk, 5),
            "max_normal_raw": round(max_norm, 5),
            "gap_min_atk_minus_max_norm": round(min_atk - max_norm, 5),
            "normal_scored_ge_min_attack": int((oof_raw[y == 0] >= min_atk).sum()),
        },
        "holdout_fold1": holdout_metrics,
        "holdout_fold1_prevalence_aligned": holdout_prevalence_aligned,
        "folds": fold_metrics,
    }


def _compute_heldout_shap(
    model_name: str,
    model: Any,
    X_train: pd.DataFrame,
    X_test: pd.DataFrame,
    test_account_ids: List[str],
    feature_cols: List[str],
    top_k: int = 5,
) -> Dict[str, Any]:
    """Compute global SHAP importance strictly on held-out X_test only, verifying additivity."""
    X_tr = X_train[feature_cols].copy()
    X_te = X_test[feature_cols].copy()
    X_te_np = X_te.to_numpy(dtype=float)

    if isinstance(model, Pipeline):
        scaler = model.named_steps["scaler"]
        clf = model.named_steps["clf"]
        X_bg_proc = scaler.transform(X_tr)
        X_te_proc = scaler.transform(X_te)
        explainer = shap.LinearExplainer(clf, X_bg_proc)
        raw_shap = explainer.shap_values(X_te_proc)
        explainer_type = "LinearExplainer"
        base_value = float(np.asarray(explainer.expected_value).reshape(-1)[-1])
        margins = clf.decision_function(X_te_proc)
    else:
        explainer = shap.TreeExplainer(model)
        raw_shap = explainer.shap_values(X_te)
        explainer_type = "TreeExplainer"
        ev = np.asarray(explainer.expected_value).reshape(-1)
        base_value = float(ev[-1])
        if hasattr(model, "get_booster"):
            margins = model.predict(X_te, output_margin=True)
        else:
            margins = model.predict_proba(X_te)[:, 1]

    shap_matrix = _extract_positive_class_shap(raw_shap)
    additivity_max_error = float(
        np.max(np.abs((base_value + shap_matrix.sum(axis=1)) - margins))
    )

    mean_abs = np.mean(np.abs(shap_matrix), axis=0)
    order = np.argsort(mean_abs)[::-1]
    global_importance: List[Dict[str, Any]] = [
        {
            "feature": feature_cols[int(i)],
            "label": MULE_FEATURE_LABELS.get(feature_cols[int(i)], feature_cols[int(i)]),
            "mean_abs_shap": round(float(mean_abs[int(i)]), 5),
        }
        for i in order
    ]

    per_account: Dict[str, List[Dict[str, Any]]] = {}
    for row_idx, acc_id in enumerate(test_account_ids):
        row_shap = shap_matrix[row_idx]
        top_idx = np.argsort(np.abs(row_shap))[::-1][:top_k]
        reasons: List[Dict[str, Any]] = []
        for f_idx in top_idx:
            feat = feature_cols[int(f_idx)]
            val = float(X_te_np[row_idx, int(f_idx)])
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

    return {
        "model_name": model_name,
        "explainer_type": explainer_type,
        "computed_on": "held_out_test_only",
        "test_sample_count": int(len(X_te)),
        "feature_count": int(len(feature_cols)),
        "base_value": round(base_value, 5),
        "additivity_max_error": float(f"{additivity_max_error:.3e}"),
        "global_importance": global_importance,
        "per_test_account": per_account,
    }


def _build_split_subgraph_features(
    tables: dict[str, pd.DataFrame],
    allowed_accounts: set[str],
) -> pd.DataFrame:
    """Build mule features strictly from transactions where BOTH endpoints are inside allowed_accounts."""
    sub_tables = dict(tables)
    txs = tables["transactions"]
    mask = txs["sender_account_id"].astype(str).isin(allowed_accounts) & txs[
        "receiver_account_id"
    ].astype(str).isin(allowed_accounts)
    sub_tables["transactions"] = txs[mask].copy()
    sub_tables["accounts"] = tables["accounts"][
        tables["accounts"]["account_id"].astype(str).isin(allowed_accounts)
    ].copy()
    # Keep beneficiaries only if owner & target are both in split to avoid cross-split info
    bens = tables["beneficiaries"]
    if not bens.empty:
        b_mask = bens["owner_account_id"].astype(str).isin(allowed_accounts) & bens[
            "target_account_id"
        ].astype(str).isin(allowed_accounts)
        sub_tables["beneficiaries"] = bens[b_mask].copy()
    return build_mule_features(sub_tables)


def evaluate_mule_feature_set_grouped(
    tables: dict[str, pd.DataFrame],
    mule_df: pd.DataFrame,
    feature_cols: List[str],
    feature_set_name: str,
    seed: int = 42,
    n_splits: int = 5,
    inductive_subgraph: bool = False,
    output_dir: Path | None = None,
) -> Dict[str, Any]:
    """Evaluate LR, RF, XGBoost strictly with StratifiedGroupKFold grouped by mule_network_id.

    If inductive_subgraph=True, recomputes graph/transaction features inside each train/val
    split independently (zero cross-split edges).
    Global SHAP is computed strictly on the held-out Fold-1 test set (unseen mule networks).
    """
    y_all = mule_df["is_mule_label"].astype(int).to_numpy()
    groups = build_mule_groups(mule_df)
    sgkf = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    splits = list(sgkf.split(mule_df, y_all, groups))

    # Verify zero mule-network overlap in every fold
    network_overlap_max = 0
    user_overlap_max = 0
    fold_summary: List[Dict[str, Any]] = []
    for f_i, (tr_idx, va_idx) in enumerate(splits):
        tr_nets = set(mule_df.iloc[tr_idx]["mule_network_id"].dropna().astype(str))
        va_nets = set(mule_df.iloc[va_idx]["mule_network_id"].dropna().astype(str))
        tr_users = set(mule_df.iloc[tr_idx]["user_id"].astype(str))
        va_users = set(mule_df.iloc[va_idx]["user_id"].astype(str))
        network_overlap_max = max(network_overlap_max, len(tr_nets & va_nets))
        user_overlap_max = max(user_overlap_max, len(tr_users & va_users))
        fold_summary.append(
            {
                "fold": f_i + 1,
                "train_n": int(len(tr_idx)),
                "val_n": int(len(va_idx)),
                "val_mules": int(y_all[va_idx].sum()),
                "val_networks": sorted(va_nets),
            }
        )

    model_names = ["Logistic Regression", "Random Forest", "XGBoost"]
    oof_probs: Dict[str, np.ndarray] = {m: np.zeros(len(mule_df), dtype=float) for m in model_names}
    per_model_folds: Dict[str, List[Dict[str, Any]]] = {m: [] for m in model_names}
    holdout_fold1_models: Dict[str, Any] = {}
    holdout_X_train: pd.DataFrame | None = None
    holdout_X_test: pd.DataFrame | None = None
    holdout_y_test: np.ndarray | None = None
    holdout_test_accs: List[str] = []

    for f_i, (tr_idx, va_idx) in enumerate(splits):
        if inductive_subgraph:
            tr_acc_set = set(mule_df.iloc[tr_idx]["account_id"].astype(str))
            va_acc_set = set(mule_df.iloc[va_idx]["account_id"].astype(str))
            tr_df = _build_split_subgraph_features(tables, tr_acc_set)
            va_df = _build_split_subgraph_features(tables, va_acc_set)
        else:
            tr_df = mule_df.iloc[tr_idx].reset_index(drop=True)
            va_df = mule_df.iloc[va_idx].reset_index(drop=True)

        X_tr = tr_df[feature_cols].copy()
        y_tr = tr_df["is_mule_label"].astype(int).to_numpy()
        X_va = va_df[feature_cols].copy()
        y_va = va_df["is_mule_label"].astype(int).to_numpy()

        # Map validation account_id back to master index for OOF pooling
        acc_to_idx = {str(a): idx for idx, a in enumerate(mule_df["account_id"].astype(str))}
        va_global_indices = [acc_to_idx[str(a)] for a in va_df["account_id"].astype(str)]

        spw = float((y_tr == 0).sum() / max((y_tr == 1).sum(), 1))
        candidates = _make_mule_candidates(seed=seed, scale_pos_weight=spw)

        for name, model in candidates.items():
            model.fit(X_tr, y_tr)
            va_prob = model.predict_proba(X_va)[:, 1]
            va_pred = (va_prob >= 0.5).astype(int)
            for g_idx, p_val in zip(va_global_indices, va_prob):
                oof_probs[name][g_idx] = float(p_val)

            fm = _safe_binary_metrics(y_va, va_prob, va_pred)
            fm["fold"] = f_i + 1
            per_model_folds[name].append(fm)

            if f_i == 0:
                holdout_fold1_models[name] = model

        if f_i == 0:
            holdout_X_train = X_tr
            holdout_X_test = X_va
            holdout_y_test = y_va
            holdout_test_accs = va_df["account_id"].astype(str).tolist()

    assert holdout_X_train is not None and holdout_X_test is not None and holdout_y_test is not None

    results_by_model: List[Dict[str, Any]] = []
    for name in model_names:
        probs = oof_probs[name]
        preds = (probs >= 0.5).astype(int)
        oof_m = _safe_binary_metrics(y_all, probs, preds)
        folds_m = per_model_folds[name]
        results_by_model.append(
            {
                "model_name": name,
                "oof_pooled": oof_m,
                "holdout_fold1": {k: v for k, v in folds_m[0].items() if k != "fold"},
                "cv_precision_mean": round(float(np.mean([f["precision"] for f in folds_m])), 4),
                "cv_precision_std": round(float(np.std([f["precision"] for f in folds_m])), 4),
                "cv_recall_mean": round(float(np.mean([f["recall"] for f in folds_m])), 4),
                "cv_recall_std": round(float(np.std([f["recall"] for f in folds_m])), 4),
                "cv_f1_mean": round(float(np.mean([f["f1"] for f in folds_m])), 4),
                "cv_f1_std": round(float(np.std([f["f1"] for f in folds_m])), 4),
                "cv_roc_auc_mean": round(float(np.mean([f["roc_auc"] for f in folds_m])), 4),
                "cv_roc_auc_std": round(float(np.std([f["roc_auc"] for f in folds_m])), 4),
                "is_selected": False,
            }
        )

    best_entry = max(
        results_by_model,
        key=lambda m: (m["oof_pooled"]["f1"], m["cv_roc_auc_mean"], m["oof_pooled"]["roc_auc"]),
    )
    best_entry["is_selected"] = True
    best_name = str(best_entry["model_name"])

    # Global SHAP strictly on held-out Fold-1 X_test (unseen mule networks)
    shap_best = _compute_heldout_shap(
        model_name=best_name,
        model=holdout_fold1_models[best_name],
        X_train=holdout_X_train,
        X_test=holdout_X_test,
        test_account_ids=holdout_test_accs,
        feature_cols=feature_cols,
        top_k=5,
    )
    shap_xgb = (
        shap_best
        if best_name == "XGBoost"
        else _compute_heldout_shap(
            model_name="XGBoost",
            model=holdout_fold1_models["XGBoost"],
            X_train=holdout_X_train,
            X_test=holdout_X_test,
            test_account_ids=holdout_test_accs,
            feature_cols=feature_cols,
            top_k=5,
        )
    )

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        tag = f"{feature_set_name}_{'inductive' if inductive_subgraph else 'grouped'}"
        (output_dir / f"shap_test_only_{tag}.json").write_text(
            json.dumps(shap_best, indent=2), encoding="utf-8"
        )
        (output_dir / f"shap_test_only_xgb_{tag}.json").write_text(
            json.dumps(shap_xgb, indent=2), encoding="utf-8"
        )
        if not inductive_subgraph:
            for name, mdl in holdout_fold1_models.items():
                fname = f"{tag}_{name.lower().replace(' ', '_')}.joblib"
                joblib.dump(
                    {
                        "model_name": name,
                        "feature_set": feature_set_name,
                        "model": mdl,
                        "feature_columns": list(feature_cols),
                    },
                    output_dir / fname,
                )

    return {
        "feature_set": feature_set_name,
        "inductive_subgraph": inductive_subgraph,
        "feature_count": len(feature_cols),
        "feature_columns": list(feature_cols),
        "n_splits": n_splits,
        "unique_groups": int(len(set(groups))),
        "mule_network_overlap_max": int(network_overlap_max),
        "user_overlap_max": int(user_overlap_max),
        "best_model_name": best_name,
        "folds_meta": fold_summary,
        "models": results_by_model,
        "shap_test_only_summary": {
            "model_name": shap_best["model_name"],
            "explainer_type": shap_best["explainer_type"],
            "computed_on": shap_best["computed_on"],
            "test_sample_count": shap_best["test_sample_count"],
            "additivity_max_error": shap_best["additivity_max_error"],
            "top_global_features": shap_best["global_importance"][:10],
        },
        "shap_test_only_xgb_summary": {
            "model_name": shap_xgb["model_name"],
            "explainer_type": shap_xgb["explainer_type"],
            "computed_on": shap_xgb["computed_on"],
            "test_sample_count": shap_xgb["test_sample_count"],
            "additivity_max_error": shap_xgb["additivity_max_error"],
            "top_global_features": shap_xgb["global_importance"][:10],
        },
    }
