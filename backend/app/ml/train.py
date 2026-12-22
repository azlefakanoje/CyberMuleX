from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.config import MODELS_DIR, settings
from app.database import SessionLocal, create_tables
from app.ml.anomaly import train_isolation_forest
from app.ml.explain import compute_shap_explanations
from app.ml.features import (
    build_login_anomaly_features,
    build_mule_features,
    load_tables_as_dataframes,
)
from app.ml.mule_models import train_and_compare_mule_models
from app.models import Account, LoginEvent, ModelRun

logger = logging.getLogger("cybermulex.ml")


def run_ml_pipeline(db: Session, seed: int = settings.random_seed) -> Dict[str, Any]:
    """Execute complete Phase 2 ML pipeline on existing SQLite/PostgreSQL data.

    Does NOT regenerate or overwrite any Phase 1 base records.
    Updates only ML score columns (`logins.anomaly_score`, `logins.is_anomaly_flag`,
    `accounts.mule_probability`) and replaces `model_runs` with fresh real metrics.
    """
    tables = load_tables_as_dataframes(db)

    # 1. Login behaviour anomaly detection (Isolation Forest)
    login_features = build_login_anomaly_features(tables)
    anomaly_result = train_isolation_forest(
        login_features=login_features,
        seed=seed,
        contamination=0.04,
        model_path=MODELS_DIR / "isolation_forest.joblib",
    )

    # 2. Observable account-level features for mule detection
    mule_features = build_mule_features(tables)
    mule_features.to_csv(MODELS_DIR / "mule_features_snapshot.csv", index=False)

    # 3. Train & compare Logistic Regression, Random Forest, XGBoost
    mule_output = train_and_compare_mule_models(
        mule_features=mule_features,
        seed=seed,
        test_size=0.30,
        models_dir=MODELS_DIR,
    )

    # 4. SHAP explainability on the dynamically selected best model
    #    (plus also compute XGBoost SHAP summary if XGBoost isn't the winner, for completeness)
    shap_payload = compute_shap_explanations(
        model_name=mule_output.best_model_name,
        model=mule_output.models[mule_output.best_model_name],
        mule_features=mule_features,
        X_background=mule_output.X_train,
        top_k=5,
        output_path=MODELS_DIR / "account_shap.json",
    )

    xgb_shap_path = MODELS_DIR / "xgboost_shap.json"
    if mule_output.best_model_name != "XGBoost":
        compute_shap_explanations(
            model_name="XGBoost",
            model=mule_output.models["XGBoost"],
            mule_features=mule_features,
            X_background=mule_output.X_train,
            top_k=5,
            output_path=xgb_shap_path,
        )
    else:
        xgb_shap_path.write_text(json.dumps(shap_payload, indent=2), encoding="utf-8")

    # 5. Save anomaly scores & mule predictions snapshots
    anomaly_scores_map = {
        str(row.login_id): {
            "account_id": str(row.account_id),
            "case_id": None if str(row.case_id) == "None" else str(row.case_id),
            "anomaly_score": float(row.anomaly_score),
            "raw_anomaly_score": float(row.raw_anomaly_score),
            "is_anomaly_flag": bool(row.is_anomaly_flag),
        }
        for row in anomaly_result.scored_logins.itertuples(index=False)
    }
    (MODELS_DIR / "anomaly_scores.json").write_text(
        json.dumps(anomaly_scores_map, indent=2), encoding="utf-8"
    )
    mule_output.account_predictions.to_csv(
        MODELS_DIR / "mule_predictions.csv", index=False
    )

    # 6. Persist ML outputs back to DB (score columns + model_runs only)
    for row in anomaly_result.scored_logins.itertuples(index=False):
        db.query(LoginEvent).filter(LoginEvent.login_id == str(row.login_id)).update(
            {
                LoginEvent.anomaly_score: float(row.anomaly_score),
                LoginEvent.is_anomaly_flag: bool(row.is_anomaly_flag),
            }
        )

    for row in mule_output.account_predictions.itertuples(index=False):
        db.query(Account).filter(Account.account_id == str(row.account_id)).update(
            {Account.mule_probability: float(row.mule_probability)}
        )

    trained_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.query(ModelRun).delete()

    # Record Isolation Forest run
    am = anomaly_result.metrics
    db.add(
        ModelRun(
            model_name=str(am["model_name"]),
            run_type=str(am["run_type"]),
            precision=float(am["precision"]),
            recall=float(am["recall"]),
            f1=float(am["f1"]),
            roc_auc=float(am["roc_auc"]),
            pr_auc=float(am["pr_auc"]),
            confusion_matrix_json=json.dumps(am["confusion_matrix"]),
            feature_importances_json=json.dumps([]),
            metrics_extra_json=json.dumps(
                {
                    "contamination": am["contamination"],
                    "total_logins": am["total_logins"],
                    "flagged_anomalies": am["flagged_anomalies"],
                    "true_attack_logins": am["true_attack_logins"],
                }
            ),
            trained_at=trained_at,
            is_selected=True,
            notes="Unsupervised login behaviour anomaly detector (no labels used during fitting).",
        )
    )

    # Record Logistic Regression, Random Forest, XGBoost runs
    global_shap_json = json.dumps(shap_payload["global_importance"])
    for m in mule_output.metrics_by_model:
        db.add(
            ModelRun(
                model_name=str(m["model_name"]),
                run_type=str(m["run_type"]),
                precision=float(m["precision"]),
                recall=float(m["recall"]),
                f1=float(m["f1"]),
                roc_auc=float(m["roc_auc"]),
                pr_auc=float(m["pr_auc"]),
                confusion_matrix_json=json.dumps(m["confusion_matrix"]),
                feature_importances_json=(
                    global_shap_json if m["is_selected"] else json.dumps([])
                ),
                metrics_extra_json=json.dumps(
                    {
                        "train_samples": m["train_samples"],
                        "test_samples": m["test_samples"],
                        "test_positive_count": m["test_positive_count"],
                        "cv_precision_mean": m["cv_precision_mean"],
                        "cv_recall_mean": m["cv_recall_mean"],
                        "cv_f1_mean": m["cv_f1_mean"],
                        "cv_roc_auc_mean": m["cv_roc_auc_mean"],
                        "threshold": m["threshold"],
                    }
                ),
                trained_at=trained_at,
                is_selected=bool(m["is_selected"]),
                notes=(
                    f"Selected best model (F1={m['f1']}, ROC-AUC={m['roc_auc']}). "
                    if m["is_selected"]
                    else "Candidate mule classifier evaluated on identical stratified split."
                ),
            )
        )

    db.commit()

    summary: Dict[str, Any] = {
        "seed": seed,
        "trained_at": trained_at.isoformat(),
        "best_mule_model": mule_output.best_model_name,
        "shap_explainer": shap_payload["explainer_type"],
        "anomaly_detection": anomaly_result.metrics,
        "mule_models": mule_output.metrics_by_model,
        "top_global_shap_features": shap_payload["global_importance"][:10],
    }
    (MODELS_DIR / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    create_tables()
    with SessionLocal() as db:
        summary = run_ml_pipeline(db, seed=settings.random_seed)

    print("=== CyberMule X — Phase 2 ML Pipeline Results ===")
    print(f"Seed: {summary['seed']}")
    am = summary["anomaly_detection"]
    print("\n[1] Behaviour Anomaly Detection — Isolation Forest (unsupervised)")
    print(
        f"  Total logins: {am['total_logins']} | Flagged: {am['flagged_anomalies']} "
        f"| True attacks: {am['true_attack_logins']}"
    )
    print(
        f"  Precision={am['precision']:.4f} | Recall={am['recall']:.4f} "
        f"| F1={am['f1']:.4f} | ROC-AUC={am['roc_auc']:.4f} | PR-AUC={am['pr_auc']:.4f}"
    )
    print(f"  Confusion Matrix [[TN, FP], [FN, TP]]: {am['confusion_matrix']}")

    print("\n[2] Mule Detection — Model Comparison (30% held-out stratified test + 5-fold CV)")
    header = (
        f"  {'Model':<22} {'Prec':>7} {'Rec':>7} {'F1':>7} {'ROC-AUC':>8} "
        f"{'CV-F1':>7} {'CV-AUC':>7} {'Sel':>5}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    for m in summary["mule_models"]:
        mark = "*" if m["is_selected"] else ""
        print(
            f"  {m['model_name']:<22} {m['precision']:>7.4f} {m['recall']:>7.4f} "
            f"{m['f1']:>7.4f} {m['roc_auc']:>8.4f} {m['cv_f1_mean']:>7.4f} "
            f"{m['cv_roc_auc_mean']:>7.4f} {mark:>5}"
        )

    print(
        f"\n[3] SHAP Global Importance ({summary['best_mule_model']} / {summary['shap_explainer']})"
    )
    for item in summary["top_global_shap_features"][:8]:
        print(f"  - {item['feature']:<28} mean|SHAP|={item['mean_abs_shap']:.5f} ({item['label']})")

    # Inspect CMX-1024 demo login & mule account SHAP reasons
    anomaly_map = json.loads((MODELS_DIR / "anomaly_scores.json").read_text(encoding="utf-8"))
    shap_data = json.loads((MODELS_DIR / "account_shap.json").read_text(encoding="utf-8"))
    lgn_1024 = anomaly_map.get("LGN-1024")
    print("\n[4] Demo Case CMX-1024 ML Spot Check")
    if lgn_1024:
        print(
            f"  - Login LGN-1024 anomaly_score={lgn_1024['anomaly_score']:.2f}/100 "
            f"(flagged={lgn_1024['is_anomaly_flag']})"
        )
    print("  - Mule Account ACC-M901 Top SHAP Reasons:")
    for r in shap_data["per_account"].get("ACC-M901", []):
        print(f"      * {r['explanation']} [shap={r['shap_value']:+.4f}]")

    print(f"\nArtifacts saved to: {MODELS_DIR}")


if __name__ == "__main__":
    main()
