from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from app.config import ARTIFACTS_DIR, settings
from app.database import SessionLocal
from app.ml.features import (
    MULE_FEATURE_COLUMNS,
    build_login_anomaly_features,
    build_mule_features,
    load_tables_as_dataframes,
)
from app.ml.hardened_pipeline import (
    BEHAVIOUR_ONLY_MULE_FEATURES,
    EXCLUDED_ABLATION_FEATURES,
    LOGIN_ONLY_ANOMALY_FEATURES,
    SESSION_ANOMALY_FEATURES,
    evaluate_isolation_forest_oos,
    evaluate_mule_feature_set_grouped,
)

logger = logging.getLogger("cybermulex.ml.v2")
MODELS_V2_DIR = ARTIFACTS_DIR / "models_v2"


def run_hardened_v2_pipeline(seed: int = settings.random_seed) -> Dict[str, Any]:
    """Run hardened Phase 2 v2 validation pipeline strictly READ-ONLY against SQLite DB.

    Saves all revised artifacts solely under backend/app/artifacts/models_v2/.
    Does NOT touch Phase 1 data, cybermulex.db rows, or v1 artifacts/models/.
    """
    MODELS_V2_DIR.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        tables = load_tables_as_dataframes(db)

    login_df = build_login_anomaly_features(tables)
    mule_df = build_mule_features(tables)

    # 1. Out-of-sample Isolation Forest: Login-only (NO look-ahead) vs Post-login/Session-level
    if_login_only = evaluate_isolation_forest_oos(
        login_features=login_df,
        feature_cols=LOGIN_ONLY_ANOMALY_FEATURES,
        mode_name="login_only",
        seed=seed,
        contamination=0.04,
        n_splits=5,
        model_path=MODELS_V2_DIR / "isolation_forest_login_only.joblib",
    )
    if_session = evaluate_isolation_forest_oos(
        login_features=login_df,
        feature_cols=SESSION_ANOMALY_FEATURES,
        mode_name="session_post_transfer",
        seed=seed,
        contamination=0.04,
        n_splits=5,
        model_path=MODELS_V2_DIR / "isolation_forest_session.joblib",
    )

    # 2. Group-aware Mule Detection (StratifiedGroupKFold by mule_network_id)
    #    (a) Full observable features (23) — grouped full graph
    mule_full_grouped = evaluate_mule_feature_set_grouped(
        tables=tables,
        mule_df=mule_df,
        feature_cols=MULE_FEATURE_COLUMNS,
        feature_set_name="full",
        seed=seed,
        n_splits=5,
        inductive_subgraph=False,
        output_dir=MODELS_V2_DIR,
    )
    #    (b) Behaviour-only ablation (21: excludes account_age_days, new_beneficiary_in_count) — grouped full graph
    mule_behav_grouped = evaluate_mule_feature_set_grouped(
        tables=tables,
        mule_df=mule_df,
        feature_cols=BEHAVIOUR_ONLY_MULE_FEATURES,
        feature_set_name="behaviour_only",
        seed=seed,
        n_splits=5,
        inductive_subgraph=False,
        output_dir=MODELS_V2_DIR,
    )
    #    (c) Strict inductive subgraph check (zero cross-split edges) — behaviour-only
    mule_behav_inductive = evaluate_mule_feature_set_grouped(
        tables=tables,
        mule_df=mule_df,
        feature_cols=BEHAVIOUR_ONLY_MULE_FEATURES,
        feature_set_name="behaviour_only",
        seed=seed,
        n_splits=5,
        inductive_subgraph=True,
        output_dir=MODELS_V2_DIR,
    )

    report: Dict[str, Any] = {
        "pipeline_version": "phase2_hardened_v2",
        "seed": seed,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "excluded_ablation_features": list(EXCLUDED_ABLATION_FEATURES),
        "db_mutated": False,
        "v1_artifacts_mutated": False,
        "anomaly_detection_oos": {
            "login_only": if_login_only,
            "session_post_transfer": if_session,
        },
        "mule_detection_grouped": {
            "full_features": mule_full_grouped,
            "behaviour_only": mule_behav_grouped,
            "behaviour_only_inductive_subgraph": mule_behav_inductive,
        },
    }

    (MODELS_V2_DIR / "metrics_v2.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report


def _print_mule_table(title: str, block: Dict[str, Any]) -> None:
    print(f"\n{title}")
    print(
        f"  Features: {block['feature_count']} | Groups: {block['unique_groups']} "
        f"| Max mule_network overlap: {block['mule_network_overlap_max']} "
        f"| Max user overlap: {block['user_overlap_max']}"
    )
    header = (
        f"  {'Model':<22} {'OOF-P':>6} {'OOF-R':>6} {'OOF-F1':>7} {'OOF-AUC':>8} "
        f"{'CV-F1 (std)':>14} {'CV-AUC (std)':>14} {'Sel':>4}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    for m in block["models"]:
        oof = m["oof_pooled"]
        mark = "*" if m["is_selected"] else ""
        print(
            f"  {m['model_name']:<22} {oof['precision']:>6.4f} {oof['recall']:>6.4f} "
            f"{oof['f1']:>7.4f} {oof['roc_auc']:>8.4f} "
            f"{m['cv_f1_mean']:>6.4f}±{m['cv_f1_std']:<6.4f} "
            f"{m['cv_roc_auc_mean']:>6.4f}±{m['cv_roc_auc_std']:<6.4f} {mark:>4}"
        )
    s = block["shap_test_only_summary"]
    print(
        f"  SHAP (held-out X_test ONLY, n={s['test_sample_count']}, "
        f"model={s['model_name']}, max_additivity_err={s['additivity_max_error']:.2e}):"
    )
    for item in s["top_global_features"][:5]:
        print(f"    - {item['feature']:<28} mean|SHAP|={item['mean_abs_shap']:.5f}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    report = run_hardened_v2_pipeline(seed=settings.random_seed)

    print("=== CyberMule X — Phase 2 Hardened v2 Validation Results ===")
    print(f"Seed: {report['seed']} | DB mutated: {report['db_mutated']} | v1 mutated: {report['v1_artifacts_mutated']}")

    print("\n[1] Out-of-Sample Isolation Forest (5-fold account-grouped StratifiedGroupKFold)")
    for key in ("login_only", "session_post_transfer"):
        blk = report["anomaly_detection_oos"][key]
        oof = blk["oof_pooled"]
        h1 = blk["holdout_fold1"]
        hp = blk["holdout_fold1_prevalence_aligned"]
        sep = blk["oof_score_separation"]
        print(f"  Mode: {key} ({blk['feature_count']} features, future_window={blk['uses_future_window']}, account_overlap={blk['account_overlap_max']})")
        print(
            f"    OOF pooled (cont=0.04): Prec={oof['precision']:.4f} Rec={oof['recall']:.4f} "
            f"F1={oof['f1']:.4f} ROC-AUC={oof['roc_auc']:.4f} PR-AUC={oof['pr_auc']:.4f} CM={oof['confusion_matrix']}"
        )
        print(
            f"    CV mean±std: F1={blk['cv_mean_std']['f1_mean']:.4f}±{blk['cv_mean_std']['f1_std']:.4f} | "
            f"AUC={blk['cv_mean_std']['roc_auc_mean']:.4f}±{blk['cv_mean_std']['roc_auc_std']:.4f}"
        )
        print(
            f"    Holdout F1 (cont=0.04): Prec={h1['precision']:.4f} Rec={h1['recall']:.4f} F1={h1['f1']:.4f} AUC={h1['roc_auc']:.4f}"
        )
        print(
            f"    Holdout F1 (cont={hp['contamination']}): Prec={hp['precision']:.4f} Rec={hp['recall']:.4f} F1={hp['f1']:.4f} AUC={hp['roc_auc']:.4f}"
        )
        print(
            f"    Score gap (min_atk - max_norm)={sep['gap_min_atk_minus_max_norm']:+.5f} "
            f"| normal >= min_atk: {sep['normal_scored_ge_min_attack']}"
        )

    _print_mule_table(
        "[2A] Mule Detection — FULL Features (23) | StratifiedGroupKFold (by mule_network_id)",
        report["mule_detection_grouped"]["full_features"],
    )
    _print_mule_table(
        "[2B] Mule Detection — BEHAVIOUR-ONLY Ablation (21, excl. account_age_days & new_beneficiary_in_count)",
        report["mule_detection_grouped"]["behaviour_only"],
    )
    _print_mule_table(
        "[2C] Mule Detection — BEHAVIOUR-ONLY + STRICT INDUCTIVE SUBGRAPH (zero cross-split edges)",
        report["mule_detection_grouped"]["behaviour_only_inductive_subgraph"],
    )

    print(f"\nAll v2 artifacts saved to: {MODELS_V2_DIR}")


if __name__ == "__main__":
    main()
