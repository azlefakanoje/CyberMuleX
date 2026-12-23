/**
 * Test-only /api/models/* payloads following backend/app/schemas.py (Phase 7). Values mirror the
 * shape of the stored artifacts; used only by the test suite.
 */
import type {
  AccountExplanation,
  ArtifactStatus,
  LoginExplanation,
  ModelArtifact,
  ModelOverviewResponse,
  ScoredAccountList,
  ScoredLoginList,
} from "../api/types";

/** Model files (*.joblib) are optional and training-only; other artifacts here are read by the API. */
export const artifact = (name: string, status: ArtifactStatus = "VERIFIED", extra: Partial<ModelArtifact> = {}): ModelArtifact => {
  const modelFile = name.endsWith(".joblib");
  const present = status !== "MISSING" && status !== "NOT_DEPLOYED";
  return {
    name,
    status,
    required: !modelFile,
    kind: modelFile ? "model_file" : "serving_output",
    detail: status === "VERIFIED" ? "SHA-256 and size match the manifest." : "",
    size_bytes: present ? 3471 : null,
    modified_at: present ? "2026-12-21T12:21:55Z" : null,
    sha256: present ? "a1b2c3d4e5f6" : null,
    ...extra,
  };
};

export function overviewFixture(overrides: Partial<ModelOverviewResponse> = {}): ModelOverviewResponse {
  return {
    generated_at: "2026-12-23T04:00:00Z",
    data_notice: "All models were trained and evaluated on synthetic data. Metrics are not real-world performance.",
    selected_mule_model: "Logistic Regression",
    artifact_manifest: {
      status: "LOADED", detail: "", manifest_version: 1, generated_at: "2026-12-23T00:00:00+00:00", artifact_count: 25,
      training_requirements: { "scikit-learn": "1.6.1", xgboost: "2.1.4", joblib: "1.4.2", numpy: "2.1.3", shap: "0.47.2" },
    },
    models: [
      {
        key: "isolation_forest", name: "Isolation Forest", task: "anomaly_detection", role: "IN_USE", version: "Phase 2 v1",
        trained_at: "2026-12-21T12:21:55Z", learning: "Unsupervised: trained without labels.",
        purpose: "Flags logins that look unlike the customer population.", output: "logins.anomaly_score (0–100).",
        feature_count: 12, features: [], status: "AVAILABLE",
        artifacts: [artifact("models/isolation_forest.joblib"), artifact("models/anomaly_scores.json")], details: {},
      },
      {
        key: "mule_logistic_regression", name: "Logistic Regression", task: "mule_detection", role: "IN_USE", version: "Phase 2 v1",
        trained_at: "2026-12-21T12:21:55Z", learning: "Supervised on synthetic generator labels.",
        purpose: "Estimates how likely an account is a money mule.", output: "accounts.mule_probability (0–1).",
        feature_count: 23, features: [], status: "AVAILABLE", artifacts: [artifact("models/logistic_regression_mule.joblib")], details: {},
      },
      {
        key: "mule_xgboost", name: "XGBoost", task: "mule_detection", role: "CANDIDATE", version: "Phase 2 v1",
        trained_at: "2026-12-21T12:21:55Z", learning: "Supervised on synthetic generator labels.",
        purpose: "Compared against the selected model; not used for scoring.", output: "Comparison only.",
        feature_count: 23, features: [], status: "ARTIFACT_MISSING",
        artifacts: [
          artifact("models/xgboost_mule.joblib", "NOT_DEPLOYED", { detail: "Training-only model file, not part of this deployment." }),
          artifact("models/metrics.json", "MISSING", { detail: "Required by the API but not present in this deployment." }),
        ],
        details: {},
      },
    ],
    evaluations: [
      {
        key: "mule_v2_grouped_full", task: "mule_detection", title: "Group-disjoint CV, all features (v2)",
        method: "Grouped folds.", rigor: "moderate", recommended: false,
        caveat: "Graph features see test accounts' connections.", source_artifact: "models_v2/metrics_v2.json",
        generated_at: "2026-12-21T13:05:49Z", sample_count: 222, positive_count: 57, data: "synthetic",
        label_source: "Synthetic generator labels (not real investigation outcomes)",
        models: [{ model_name: "Logistic Regression", is_selected: true, precision: 1, recall: 1, f1: 1, roc_auc: 1, pr_auc: 1, confusion_matrix: [[165, 0], [0, 57]], cv_f1_mean: 1, cv_roc_auc_mean: 1 }],
      },
      {
        key: "mule_v2_inductive", task: "mule_detection", title: "Group-disjoint CV, inductive graph (v2)",
        method: "Behaviour features recomputed per fold.", rigor: "conservative", recommended: true,
        caveat: "Closest to scoring genuinely new accounts.", source_artifact: "models_v2/metrics_v2.json",
        generated_at: "2026-12-21T13:05:49Z", sample_count: 222, positive_count: 57, data: "synthetic",
        label_source: "Synthetic generator labels (not real investigation outcomes)",
        models: [
          { model_name: "Logistic Regression", is_selected: true, precision: 0.4775, recall: 0.9298, f1: 0.631, roc_auc: 0.9093, pr_auc: 0.8335, confusion_matrix: [[107, 58], [4, 53]], cv_f1_mean: 0.6262, cv_roc_auc_mean: null },
        ],
      },
      {
        key: "mule_v1_stratified_holdout", task: "mule_detection", title: "Random stratified hold-out (v1, in use)",
        method: "70/30 stratified split.", rigor: "optimistic", recommended: false,
        caveat: "These scores overstate real-world performance.", source_artifact: "models/metrics.json",
        generated_at: "2026-12-21T12:21:55Z", sample_count: 67, positive_count: 17, data: "synthetic",
        label_source: "Synthetic generator labels (not real investigation outcomes)",
        models: [
          { model_name: "Logistic Regression", is_selected: true, precision: 1, recall: 1, f1: 1, roc_auc: 1, pr_auc: 1, confusion_matrix: [[50, 0], [0, 17]], cv_f1_mean: 0.9913, cv_roc_auc_mean: 0.9995 },
          { model_name: "XGBoost", is_selected: false, precision: 0.8947, recall: 1, f1: 0.9444, roc_auc: 1, pr_auc: null, confusion_matrix: [[48, 2], [0, 17]], cv_f1_mean: 0.947, cv_roc_auc_mean: 0.9963 },
        ],
      },
      {
        key: "anomaly_v2_login_only", task: "anomaly_detection", title: "Out-of-fold, login-time features only (v2)",
        method: "Account-disjoint folds.", rigor: "conservative", recommended: true,
        caveat: "Closest to scoring a login as it happens.", source_artifact: "models_v2/metrics_v2.json",
        generated_at: "2026-12-21T13:05:49Z", sample_count: 1493, positive_count: 25, data: "synthetic",
        label_source: "Synthetic generator labels (not real investigation outcomes)",
        models: [{ model_name: "Isolation Forest", is_selected: true, precision: 0.4032, recall: 1, f1: 0.5747, roc_auc: 0.9989, pr_auc: 0.941, confusion_matrix: [[1431, 37], [0, 25]], cv_f1_mean: 0.5986, cv_roc_auc_mean: 0.9989 }],
      },
    ],
    sync_checks: [
      { key: "anomaly_scores", label: "Login anomaly scores match the artifact", status: "IN_SYNC", checked: 1493, mismatched: 0, artifact_rows: 1493 },
      { key: "mule_probabilities", label: "Mule probabilities match the artifact", status: "OUT_OF_SYNC", checked: 222, mismatched: 3, artifact_rows: 222 },
      { key: "shap_coverage", label: "Every account has stored SHAP reasons", status: "UNAVAILABLE", checked: 0, mismatched: 0, artifact_rows: 0 },
    ],
    global_importance: [
      { key: "in_use_all_accounts", title: "Logistic Regression (in use) — all 222 accounts", note: "Mean |SHAP| over every scored account.", features: [
        { feature: "rapid_pass_through_ratio", label: "Rapid pass-through ratio", mean_abs_shap: 0.80731 },
        { feature: "account_age_days", label: "Account age (days)", mean_abs_shap: 0.5826 },
      ] },
      { key: "v2_held_out", title: "Logistic Regression (v2) — 45 held-out accounts only", note: "Held-out only.", features: [
        { feature: "rapid_pass_through_ratio", label: "Rapid pass-through ratio", mean_abs_shap: 0.82164 },
      ] },
    ],
    features: {
      mule: [{ feature: "rapid_pass_through_ratio", label: "Rapid pass-through ratio", description: "Share of inbound transfers forwarded within 60 minutes." }],
      anomaly: [
        { feature: "is_new_device", label: "New device", description: "Login from a device not seen before for this customer.", post_login: false },
        { feature: "tx_amount_after_2h", label: "Amount sent within 2 h", description: "Total sent in the 2 hours after the login.", post_login: true },
      ],
    },
    limitations: [
      { key: "synthetic", title: "Synthetic data only", detail: "Every metric is measured against generator labels." },
      { key: "false_positives", title: "Expected false positives", detail: "60% of flagged logins were normal." },
    ],
    ...overrides,
  };
}

export function accountListFixture(): ScoredAccountList {
  return {
    total: 222,
    threshold: 0.5,
    items: [
      { account_id: "ACC-M904", mule_probability: 0.9998, flagged: true, mule_network_id: "MNET-1024", split: "test", case_count: 1 },
      { account_id: "ACC-M022", mule_probability: 0.9991, flagged: true, mule_network_id: "MNET-04", split: "train", case_count: 3 },
      { account_id: "ACC-001", mule_probability: 0.004, flagged: false, mule_network_id: null, split: "train", case_count: 0 },
    ],
  };
}

export function accountExplanationFixture(overrides: Partial<AccountExplanation> = {}): AccountExplanation {
  return {
    account_id: "ACC-M904", account_type: "SAVINGS", mule_network_id: "MNET-1024", model_name: "Logistic Regression",
    explainer_type: "LinearExplainer", mule_probability: 0.9998, threshold: 0.5, prediction: "FLAGGED", split: "test", base_value: -2.01701,
    reasons: [
      { feature: "rapid_pass_through_ratio", label: "Rapid pass-through ratio", description: "Share of inbound transfers forwarded within 60 minutes.", value: 1, shap_value: 2.40158, direction: "INCREASES_RISK" },
      { feature: "account_age_days", label: "Account age (days)", description: "Age of the owning customer's relationship, in days.", value: 812, shap_value: -0.51234, direction: "DECREASES_RISK" },
    ],
    reasons_are_partial: true, feature_count: 23,
    candidate_probabilities: [
      { model_name: "Logistic Regression", probability: 0.9998 },
      { model_name: "Random Forest", probability: 1 },
      { model_name: "XGBoost", probability: 0.9974 },
    ],
    linked_cases: [{ case_id: "CMX-1024", status: "OPEN" }],
    explanation_available: true,
    ...overrides,
  };
}

export function loginListFixture(): ScoredLoginList {
  return {
    total: 60,
    flag_threshold: 68.53,
    items: [
      { login_id: "LGN-01464", account_id: "ACC-074", timestamp: "2026-12-01T03:11:00", anomaly_score: 100, flagged: true, case_id: "CMX-1004" },
      { login_id: "LGN-1024", account_id: "ACC-091", timestamp: "2026-12-18T03:17:00", anomaly_score: 99.98, flagged: true, case_id: "CMX-1024" },
    ],
  };
}

export function loginExplanationFixture(overrides: Partial<LoginExplanation> = {}): LoginExplanation {
  return {
    login_id: "LGN-1024", account_id: "ACC-091", timestamp: "2026-12-18T03:17:00", login_hour: 3, location: "Frankfurt, DE",
    anomaly_score: 99.98, flagged: true, flag_threshold: 68.53, rank: 4, population: 1493, case_id: "CMX-1024",
    model_name: "Isolation Forest",
    method: "Isolation Forest has no per-feature attribution. Each factor compares this login's model input with all scored logins.",
    unusual_rule: "Yes/no factors are unusual when fewer than 20% of logins share them; numbers at or above the 95th percentile.",
    factors: [
      { feature: "tx_amount_after_2h", label: "Amount sent within 2 h", description: "Total sent in 2 h.", kind: "number", value: 185000, population_share: null, percentile: 99.4, unusual: true, comparison: "Higher than 99.4% of logins (median 0.00)", post_login: true },
      { feature: "is_new_device", label: "New device", description: "New device.", kind: "flag", value: 1, population_share: 0.038, percentile: null, unusual: true, comparison: "3.8% of logins have this", post_login: false },
      { feature: "failed_attempts_before", label: "Failed attempts before", description: "Failed attempts.", kind: "number", value: 0, population_share: null, percentile: 0, unusual: false, comparison: "Higher than 0.0% of logins (median 0.00)", post_login: false },
    ],
    explanation_available: true,
    ...overrides,
  };
}
