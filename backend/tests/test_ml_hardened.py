from __future__ import annotations

import json
from pathlib import Path

from app.config import ARTIFACTS_DIR
from app.database import SessionLocal
from app.ml.features import (
    ANOMALY_FEATURE_COLUMNS,
    MULE_FEATURE_COLUMNS,
    build_login_anomaly_features,
    build_mule_features,
    load_tables_as_dataframes,
)
from app.ml.hardened_pipeline import (
    BEHAVIOUR_ONLY_MULE_FEATURES,
    EXCLUDED_ABLATION_FEATURES,
    LOGIN_ONLY_ANOMALY_FEATURES,
    build_mule_groups,
    evaluate_isolation_forest_oos,
    evaluate_mule_feature_set_grouped,
)

MODELS_V2_DIR = ARTIFACTS_DIR / "models_v2"


def test_feature_lists_have_no_direct_target_leakage():
    forbidden = {
        "is_mule_label",
        "is_attack_label",
        "is_mule_hop",
        "is_circular",
        "is_unauthorized",
        "is_victim_label",
        "is_attacker_device",
        "is_mule_linked",
        "mule_network_id",
        "case_id",
    }
    assert forbidden.isdisjoint(ANOMALY_FEATURE_COLUMNS)
    assert forbidden.isdisjoint(LOGIN_ONLY_ANOMALY_FEATURES)
    assert forbidden.isdisjoint(MULE_FEATURE_COLUMNS)
    assert forbidden.isdisjoint(BEHAVIOUR_ONLY_MULE_FEATURES)


def test_login_only_features_exclude_future_lookahead():
    assert "tx_amount_after_2h" not in LOGIN_ONLY_ANOMALY_FEATURES
    assert "amount_to_avg_ratio" not in LOGIN_ONLY_ANOMALY_FEATURES


def test_behaviour_only_ablation_excludes_proxy_columns():
    for col in EXCLUDED_ABLATION_FEATURES:
        assert col not in BEHAVIOUR_ONLY_MULE_FEATURES
    assert len(BEHAVIOUR_ONLY_MULE_FEATURES) == len(MULE_FEATURE_COLUMNS) - 2


def test_v2_artifacts_reproduce_metrics_and_zero_overlap():
    metrics_path = MODELS_V2_DIR / "metrics_v2.json"
    assert metrics_path.exists(), "Run python -m app.ml.train_v2 first."
    saved = json.loads(metrics_path.read_text(encoding="utf-8"))

    with SessionLocal() as db:
        tables = load_tables_as_dataframes(db)

    login_df = build_login_anomaly_features(tables)
    mule_df = build_mule_features(tables)

    # Recompute login-only OOS IF and verify exact reproducibility
    if_lo = evaluate_isolation_forest_oos(
        login_features=login_df,
        feature_cols=LOGIN_ONLY_ANOMALY_FEATURES,
        mode_name="login_only",
        seed=42,
        contamination=0.04,
        n_splits=5,
        model_path=None,
    )
    assert if_lo["account_overlap_max"] == 0
    assert if_lo["oof_pooled"] == saved["anomaly_detection_oos"]["login_only"]["oof_pooled"]

    # Recompute behaviour-only grouped mule evaluation and verify zero network overlap & exact match
    behav = evaluate_mule_feature_set_grouped(
        tables=tables,
        mule_df=mule_df,
        feature_cols=BEHAVIOUR_ONLY_MULE_FEATURES,
        feature_set_name="behaviour_only",
        seed=42,
        n_splits=5,
        inductive_subgraph=False,
        output_dir=None,
    )
    assert behav["mule_network_overlap_max"] == 0
    assert behav["user_overlap_max"] == 0
    assert behav["models"] == saved["mule_detection_grouped"]["behaviour_only"]["models"]
    assert behav["shap_test_only_summary"]["computed_on"] == "held_out_test_only"
    assert behav["shap_test_only_summary"]["additivity_max_error"] < 1e-4

    # Ensure held-out SHAP test sample count matches Fold 1 size (not full 222 rows)
    fold1_n = behav["folds_meta"][0]["val_n"]
    assert behav["shap_test_only_summary"]["test_sample_count"] == fold1_n
    assert fold1_n < len(mule_df)

    # Sanity check mule grouping count (9 mule networks + 165 normal singletons)
    groups = build_mule_groups(mule_df)
    assert len(set(groups)) == 174
