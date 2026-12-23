"""Phase 7 model intelligence: values match the stored artifacts, explanations match stored outputs,
nothing is fabricated or leaked, missing/outdated artifacts are reported, and everything is read-only.
"""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path
from typing import Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app import model_intelligence as mi
from app.config import ARTIFACTS_DIR
from app.database import Base, SessionLocal, engine
from app.main import app
from app.ml.features import ANOMALY_FEATURE_COLUMNS, MULE_FEATURE_COLUMNS, build_login_anomaly_features, load_tables_as_dataframes
from app.models import Account, AuthUser, LoginEvent
from app.security import create_access_token

# Sign in with a test-owned account created for this run (tests/accounts.py), never a local account or the
# demo password from .env.
pytestmark = pytest.mark.usefixtures("test_lead_account")

V1 = json.loads((ARTIFACTS_DIR / "models" / "metrics.json").read_text())
V2 = json.loads((ARTIFACTS_DIR / "models_v2" / "metrics_v2.json").read_text())
MANIFEST = json.loads((ARTIFACTS_DIR / "manifest.json").read_text())
SHAP = json.loads((ARTIFACTS_DIR / "models" / "account_shap.json").read_text())
with (ARTIFACTS_DIR / "models" / "mule_predictions.csv").open() as _fh:
    PRED = {r["account_id"]: r for r in csv.DictReader(_fh)}

ROUTES = [
    "/api/models/overview",
    "/api/models/accounts",
    "/api/models/accounts/ACC-M904/explanation",
    "/api/models/logins",
    "/api/models/logins/LGN-1024/explanation",
]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(test_lead_account) -> Dict[str, str]:
    with SessionLocal() as db:
        u = db.scalars(select(AuthUser).where(AuthUser.username == test_lead_account.username)).one()
    return {"Authorization": f"Bearer {create_access_token(u.username, u.id, u.role)[0]}"}


def _get(client, auth, path, **params):
    r = client.get(path, params=params, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ overview
def test_models_reflect_the_stored_pipeline(client, auth):
    body = _get(client, auth, "/api/models/overview")
    assert body["selected_mule_model"] == V1["best_mule_model"]
    by_key = {m["key"]: m for m in body["models"]}
    assert by_key["isolation_forest"]["role"] == "IN_USE"
    assert by_key["isolation_forest"]["task"] == "anomaly_detection"
    assert by_key["isolation_forest"]["features"] == ANOMALY_FEATURE_COLUMNS
    for m in V1["mule_models"]:
        card = by_key[f"mule_{m['model_name'].lower().replace(' ', '_')}"]
        assert card["role"] == ("IN_USE" if m["model_name"] == V1["best_mule_model"] else "CANDIDATE")
        assert card["features"] == MULE_FEATURE_COLUMNS
    assert by_key["v2_validation"]["role"] == "VALIDATION"
    assert by_key["v2_validation"]["version"] == V2["pipeline_version"]
    manifest_v2_models = {rel for rel in MANIFEST["artifacts"] if rel.startswith("models_v2/") and rel.endswith(".joblib")}
    assert {a["name"] for a in by_key["v2_validation"]["artifacts"]} == {"models_v2/metrics_v2.json"} | manifest_v2_models | {
        f"models_v2/{p.name}" for p in (ARTIFACTS_DIR / "models_v2").glob("*.joblib")
    }
    for card in body["models"]:
        assert card["status"] == "AVAILABLE", card["key"]
        for a in card["artifacts"]:
            path = ARTIFACTS_DIR / a["name"]
            if path.is_file():  # present (always, for every artifact the API reads): verified byte for byte
                assert a["status"] == "VERIFIED" and a["size_bytes"] == path.stat().st_size
                assert a["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            else:  # a git-ignored, training-only model file absent from this checkout (e.g. a fresh clone)
                assert a["status"] == "NOT_DEPLOYED" and a["required"] is False and a["kind"] == "model_file"
    assert all(c["status"] == "IN_SYNC" and c["mismatched"] == 0 for c in body["sync_checks"])
    assert "synthetic" in body["data_notice"].lower()


def test_evaluations_are_exactly_the_stored_metrics_and_marked_synthetic(client, auth):
    evals = {e["key"]: e for e in _get(client, auth, "/api/models/overview")["evaluations"]}
    for e in evals.values():
        assert e["data"] == "synthetic" and "synthetic" in e["label_source"].lower()
        assert e["caveat"]

    v1 = evals["mule_v1_stratified_holdout"]
    assert v1["rigor"] == "optimistic" and v1["recommended"] is False
    assert v1["sample_count"] == V1["mule_models"][0]["test_samples"]
    for m in V1["mule_models"]:
        got = next(x for x in v1["models"] if x["model_name"] == m["model_name"])
        for k in ("precision", "recall", "f1", "roc_auc", "pr_auc"):
            assert got[k] == m[k]
        assert got["confusion_matrix"] == m["confusion_matrix"] and got["is_selected"] == m["is_selected"]

    inductive = evals["mule_v2_inductive"]
    src = V2["mule_detection_grouped"]["behaviour_only_inductive_subgraph"]
    assert inductive["rigor"] == "conservative" and inductive["recommended"] is True
    for m in src["models"]:
        got = next(x for x in inductive["models"] if x["model_name"] == m["model_name"])
        for k in ("precision", "recall", "f1", "roc_auc", "pr_auc"):
            assert got[k] == m["oof_pooled"][k]
        assert got["is_selected"] == (m["model_name"] == src["best_model_name"])
    cm = src["models"][0]["oof_pooled"]["confusion_matrix"]
    assert inductive["sample_count"] == sum(map(sum, cm)) and inductive["positive_count"] == sum(cm[1])

    login_only = evals["anomaly_v2_login_only"]
    assert login_only["recommended"] is True
    assert login_only["models"][0]["f1"] == V2["anomaly_detection_oos"]["login_only"]["oof_pooled"]["f1"]
    assert evals["anomaly_v1_in_sample"]["models"][0]["precision"] == V1["anomaly_detection"]["precision"]
    # Exactly one recommended regime per task.
    assert sorted(e["task"] for e in evals.values() if e["recommended"]) == ["anomaly_detection", "mule_detection"]


def test_limitations_quote_numbers_from_the_artifacts(client, auth):
    lim = {l["key"]: l["detail"] for l in _get(client, auth, "/api/models/overview")["limitations"]}
    train = sum(1 for r in PRED.values() if r["split"] == "train")
    assert f"{train} of {len(PRED)} accounts" in lim["in_sample_scores"]
    strict = next(m for m in V2["mule_detection_grouped"]["behaviour_only_inductive_subgraph"]["models"] if m["is_selected"] or m["model_name"] == "Logistic Regression")
    assert f"F1 {strict['oof_pooled']['f1']}" in lim["optimistic_v1"]
    fp = round(100 * (1 - V2["anomaly_detection_oos"]["login_only"]["oof_pooled"]["precision"]))
    assert f"{fp}% of flagged logins were normal" in lim["false_positives"]
    assert {"synthetic", "not_confirmation", "post_login_features", "relative_scores", "partial_shap"} <= set(lim)


def test_feature_documentation_covers_every_model_input(client, auth):
    feats = _get(client, auth, "/api/models/overview")["features"]
    assert [f["feature"] for f in feats["mule"]] == MULE_FEATURE_COLUMNS
    assert [f["feature"] for f in feats["anomaly"]] == ANOMALY_FEATURE_COLUMNS
    assert all(f["label"] and len(f["description"]) > 15 for f in feats["mule"] + feats["anomaly"])
    assert {f["feature"] for f in feats["anomaly"] if f["post_login"]} == {"tx_amount_after_2h", "amount_to_avg_ratio"}


def test_global_importance_comes_from_stored_shap(client, auth):
    gi = {g["key"]: g for g in _get(client, auth, "/api/models/overview")["global_importance"]}
    assert [f["feature"] for f in gi["in_use_all_accounts"]["features"]] == [f["feature"] for f in SHAP["global_importance"]]
    held = V2["mule_detection_grouped"]["full_features"]["shap_test_only_summary"]
    assert [f["mean_abs_shap"] for f in gi["v2_held_out"]["features"]] == [f["mean_abs_shap"] for f in held["top_global_features"]]


# ------------------------------------------------------------------ mule explanations
def test_account_explanation_is_the_stored_shap_output(client, auth):
    body = _get(client, auth, "/api/models/accounts/ACC-M904/explanation")
    with SessionLocal() as db:
        prob = db.scalar(select(Account.mule_probability).where(Account.account_id == "ACC-M904"))
    assert body["mule_probability"] == round(prob, 4)
    assert body["prediction"] == ("FLAGGED" if prob >= 0.5 else "NOT_FLAGGED")
    assert body["split"] == PRED["ACC-M904"]["split"]
    stored = SHAP["per_account"]["ACC-M904"]
    assert [(r["feature"], r["shap_value"], r["value"]) for r in body["reasons"]] == [(r["feature"], r["shap_value"], r["value"]) for r in stored]
    assert all(r["direction"] == ("INCREASES_RISK" if r["shap_value"] >= 0 else "DECREASES_RISK") for r in body["reasons"])
    assert body["reasons_are_partial"] is True and body["feature_count"] == len(MULE_FEATURE_COLUMNS)
    assert body["base_value"] == SHAP["base_value"]
    assert {c["model_name"]: c["probability"] for c in body["candidate_probabilities"]} == {
        "Logistic Regression": float(PRED["ACC-M904"]["logistic_regression_prob"]),
        "Random Forest": float(PRED["ACC-M904"]["random_forest_prob"]),
        "XGBoost": float(PRED["ACC-M904"]["xgboost_prob"]),
    }
    assert body["linked_cases"] == [{"case_id": "CMX-1024", "status": "OPEN"}]


def test_low_risk_account_shows_risk_reducing_factors(client, auth):
    body = _get(client, auth, "/api/models/accounts/ACC-001/explanation")
    assert body["prediction"] == "NOT_FLAGGED"
    assert any(r["direction"] == "DECREASES_RISK" for r in body["reasons"])


def test_scored_accounts_are_ranked_filterable_and_label_free(client, auth):
    body = _get(client, auth, "/api/models/accounts", limit=10)
    probs = [i["mule_probability"] for i in body["items"]]
    assert probs == sorted(probs, reverse=True) and len(probs) == 10
    with SessionLocal() as db:
        assert body["total"] == len(db.scalars(select(Account.account_id)).all())
    assert all(i["flagged"] == (i["mule_probability"] >= 0.5) for i in body["items"])
    assert all(i["split"] == PRED[i["account_id"]]["split"] for i in body["items"])
    filtered = _get(client, auth, "/api/models/accounts", q="M90", limit=100)
    assert filtered["total"] == 5 and all("M90" in i["account_id"] for i in filtered["items"])


# ------------------------------------------------------------------ anomaly explanations
def test_login_explanation_uses_the_exact_model_inputs_and_population(client, auth):
    body = _get(client, auth, "/api/models/logins/LGN-1024/explanation")
    with SessionLocal() as db:
        frame = build_login_anomaly_features(load_tables_as_dataframes(db)).set_index("login_id")
        score = db.scalar(select(LoginEvent.anomaly_score).where(LoginEvent.login_id == "LGN-1024"))
        higher = db.scalars(select(LoginEvent.login_id).where(LoginEvent.anomaly_score > score)).all()
        threshold = min(s for (s,) in db.execute(select(LoginEvent.anomaly_score).where(LoginEvent.is_anomaly_flag.is_(True))).all())
    assert body["anomaly_score"] == round(score, 2) and body["rank"] == len(higher) + 1
    assert body["flag_threshold"] == round(threshold, 2) and body["population"] == len(frame)
    row = frame.loc["LGN-1024"]
    factors = {f["feature"]: f for f in body["factors"]}
    assert set(factors) == set(ANOMALY_FEATURE_COLUMNS) - {"hour_sin", "hour_cos"}
    for name, f in factors.items():
        assert f["value"] == pytest.approx(float(row[name]))
        col = frame[name].astype(float)
        if f["kind"] == "flag":
            assert f["population_share"] == pytest.approx(float((col == 1).mean()))
            assert f["unusual"] == (f["value"] == 1 and f["population_share"] < 0.2)
        else:
            assert f["percentile"] == pytest.approx(float((col < f["value"]).mean() * 100))
            assert f["unusual"] == (f["percentile"] >= 95)
    assert factors["tx_amount_after_2h"]["post_login"] is True and factors["is_new_device"]["post_login"] is False
    # Unusual factors are listed first.
    flags = [f["unusual"] for f in body["factors"]]
    assert flags == sorted(flags, reverse=True)
    assert "no per-feature attribution" in body["method"]


def test_unusual_rule_holds_across_many_logins(client, auth):
    """The stated rule (rare flags < 20%, numbers at or above the 95th percentile) applies to every factor."""
    with SessionLocal() as db:
        flagged = db.scalars(select(LoginEvent.login_id).where(LoginEvent.is_anomaly_flag.is_(True))).all()
        others = db.scalars(select(LoginEvent.login_id).where(LoginEvent.is_anomaly_flag.is_(False)).order_by(LoginEvent.login_id)).all()[::40]
    mid_band = 0
    for lid in [*flagged, *others]:
        body = _get(client, auth, f"/api/models/logins/{lid}/explanation")
        assert "95th percentile" in body["unusual_rule"] and "20%" in body["unusual_rule"]
        for f in body["factors"]:
            if f["kind"] == "number":
                assert f["unusual"] == (f["percentile"] >= 95.0), (lid, f)
                mid_band += 50 <= f["percentile"] < 95
            else:
                assert f["unusual"] == (f["value"] == 1 and f["population_share"] < 0.20), (lid, f)
    assert mid_band > 0  # the sample really exercises values between the median and the threshold


def test_prediction_rows_never_carry_generator_labels():
    rows = mi.read_predictions()
    assert rows and all("is_mule_label" not in r for r in rows.values())
    assert all(set(r) >= {"account_id", "split", "mule_probability"} for r in rows.values())


def test_typical_login_has_few_or_no_unusual_factors(client, auth):
    with SessionLocal() as db:
        lowest = db.scalar(select(LoginEvent.login_id).order_by(LoginEvent.anomaly_score.asc()).limit(1))
    body = _get(client, auth, f"/api/models/logins/{lowest}/explanation")
    assert body["flagged"] is False
    assert sum(f["unusual"] for f in body["factors"]) <= 1


def test_scored_logins_list(client, auth):
    flagged = _get(client, auth, "/api/models/logins", limit=100)
    assert all(i["flagged"] for i in flagged["items"])
    with SessionLocal() as db:
        n_flagged = len(db.scalars(select(LoginEvent.login_id).where(LoginEvent.is_anomaly_flag.is_(True))).all())
    assert flagged["total"] == n_flagged
    scores = [i["anomaly_score"] for i in flagged["items"]]
    assert scores == sorted(scores, reverse=True)
    everything = _get(client, auth, "/api/models/logins", limit=5, flagged_only="false")
    assert everything["total"] > n_flagged


# ------------------------------------------------------------------ safety
@pytest.mark.parametrize("path", ROUTES)
def test_routes_require_authentication(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer nope"}).status_code == 401


@pytest.mark.parametrize(
    "path,code",
    [
        ("/api/models/accounts/ACC-NOPE/explanation", 404),
        ("/api/models/logins/LGN-NOPE/explanation", 404),
        ("/api/models/accounts/bad!id/explanation", 422),
        ("/api/models/accounts?limit=0", 422),
        ("/api/models/accounts?limit=101", 422),
        ("/api/models/accounts?q=a b", 422),
        ("/api/models/logins?limit=500", 422),
    ],
)
def test_invalid_requests(client, auth, path, code):
    assert client.get(path, headers=auth).status_code == code


def test_no_labels_paths_or_secrets_are_exposed(client, auth):
    texts = [client.get(p, headers=auth).text for p in ROUTES + ["/api/models/accounts?limit=100", "/api/models/logins?limit=100&flagged_only=false"]]
    for t in texts:
        assert "is_mule_label" not in t and "is_attack_label" not in t
        assert str(ARTIFACTS_DIR) not in t and "/Users/" not in t and "joblib.load" not in t


def _fingerprint() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[table.name] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


def _artifacts() -> Dict[str, tuple]:
    return {str(p): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted((ARTIFACTS_DIR / "models").glob("*")) + sorted((ARTIFACTS_DIR / "models_v2").glob("*"))}


def test_model_intelligence_is_read_only(client, auth):
    db_before, art_before = _fingerprint(), _artifacts()
    writes: List[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"}:
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", _capture)
    try:
        for p in ROUTES:
            _get(client, auth, p)
    finally:
        event.remove(engine, "before_cursor_execute", _capture)
    assert writes == []
    assert _fingerprint() == db_before and _artifacts() == art_before


# ------------------------------------------------------------------ degraded artifacts (temporary copy)
@pytest.fixture
def artifact_copy(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    shutil.copytree(ARTIFACTS_DIR / "models", root / "models")
    shutil.copytree(ARTIFACTS_DIR / "models_v2", root / "models_v2")
    shutil.copy2(ARTIFACTS_DIR / "manifest.json", root / "manifest.json")
    monkeypatch.setattr(mi, "ARTIFACTS_DIR", root)
    monkeypatch.setattr(mi, "MODELS_DIR", root / "models")
    monkeypatch.setattr(mi, "MODELS_V2_DIR", root / "models_v2")
    return root


def record_retrain(root):
    """What a legitimate retrain does: record the new artifact hashes in the (copied) manifest."""
    from scripts.build_artifact_manifest import build, write

    write(build(root), root)


def test_missing_required_artifact_is_reported(client, auth, artifact_copy):
    (artifact_copy / "models" / "anomaly_scores.json").unlink()
    body = _get(client, auth, "/api/models/overview")
    card = next(m for m in body["models"] if m["key"] == "isolation_forest")
    assert card["status"] == "ARTIFACT_MISSING"
    missing = next(a for a in card["artifacts"] if a["name"] == "models/anomaly_scores.json")
    assert missing["status"] == "MISSING" and missing["required"] is True
    # Other models are unaffected.
    assert next(m for m in body["models"] if m["key"] == "mule_logistic_regression")["status"] == "AVAILABLE"


def test_absent_model_file_is_not_deployed_rather_than_missing(client, auth, artifact_copy):
    # Model files are training-only (never loaded by the API); a deployment without them is expected.
    (artifact_copy / "models" / "isolation_forest.joblib").unlink(missing_ok=True)  # absent already in a fresh clone
    body = _get(client, auth, "/api/models/overview")
    card = next(m for m in body["models"] if m["key"] == "isolation_forest")
    pickle = next(a for a in card["artifacts"] if a["name"] == "models/isolation_forest.joblib")
    assert pickle["status"] == "NOT_DEPLOYED" and pickle["required"] is False and pickle["kind"] == "model_file"
    assert card["status"] == "AVAILABLE"  # every artifact the API reads for it is still verified
    assert all(a["status"] == "VERIFIED" for a in card["artifacts"] if a["required"])


def test_edited_artifact_without_a_recorded_retrain_fails_integrity(client, auth, artifact_copy):
    path = artifact_copy / "models" / "anomaly_scores.json"
    data = json.loads(path.read_text())
    first = next(iter(data))
    data[first]["anomaly_score"] = data[first]["anomaly_score"] + 5
    path.write_text(json.dumps(data))
    body = _get(client, auth, "/api/models/overview")
    card = next(m for m in body["models"] if m["key"] == "isolation_forest")
    assert card["status"] == "INTEGRITY_FAILED"
    assert next(a for a in card["artifacts"] if a["name"] == "models/anomaly_scores.json")["status"] == "INTEGRITY_FAILED"
    assert next(c for c in body["sync_checks"] if c["key"] == "anomaly_scores")["status"] == "OUT_OF_SYNC"


def test_scores_that_no_longer_match_the_artifact_are_out_of_sync(client, auth, artifact_copy):
    path = artifact_copy / "models" / "anomaly_scores.json"
    data = json.loads(path.read_text())
    first = next(iter(data))
    data[first]["anomaly_score"] = data[first]["anomaly_score"] + 5
    path.write_text(json.dumps(data))
    record_retrain(artifact_copy)  # artifacts retrained and recorded, but the database was not reloaded
    body = _get(client, auth, "/api/models/overview")
    check = next(c for c in body["sync_checks"] if c["key"] == "anomaly_scores")
    assert check["status"] == "OUT_OF_SYNC" and check["mismatched"] == 1
    assert next(m for m in body["models"] if m["key"] == "isolation_forest")["status"] == "OUT_OF_SYNC"


def test_edited_predictions_file_marks_probabilities_out_of_sync(client, auth, artifact_copy):
    path = artifact_copy / "models" / "mule_predictions.csv"
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n")  # drop one account
    check = next(c for c in _get(client, auth, "/api/models/overview")["sync_checks"] if c["key"] == "mule_probabilities")
    assert check["status"] == "OUT_OF_SYNC" and check["mismatched"] == 1 and check["artifact_rows"] == len(lines) - 2


def test_corrupt_or_missing_evaluation_artifacts_are_omitted_not_invented(client, auth, artifact_copy):
    (artifact_copy / "models_v2" / "metrics_v2.json").write_text("{not json")
    body = _get(client, auth, "/api/models/overview")
    keys = {e["key"] for e in body["evaluations"]}
    assert keys == {"mule_v1_stratified_holdout", "anomaly_v1_in_sample"}
    assert not any(m["key"] == "v2_validation" for m in body["models"])
    assert [g["key"] for g in body["global_importance"]] == ["in_use_all_accounts"]
    (artifact_copy / "models" / "account_shap.json").unlink()
    body = _get(client, auth, "/api/models/overview")
    assert next(c for c in body["sync_checks"] if c["key"] == "shap_coverage")["status"] == "UNAVAILABLE"
    expl = _get(client, auth, "/api/models/accounts/ACC-M904/explanation")
    assert expl["explanation_available"] is False and expl["reasons"] == []
    assert expl["mule_probability"] > 0.5  # the stored prediction is still shown, without invented reasons


def test_missing_training_metadata_keeps_the_in_use_model_visible(client, auth, artifact_copy):
    (artifact_copy / "models" / "metrics.json").unlink()
    body = _get(client, auth, "/api/models/overview")
    cards = {m["key"]: m for m in body["models"]}
    # The model that still produces every mule probability is shown, and flagged as incomplete.
    assert body["selected_mule_model"] == SHAP["model_name"]
    lr = cards["mule_logistic_regression"]
    assert lr["role"] == "IN_USE" and lr["status"] == "ARTIFACT_MISSING" and lr["trained_at"] is None
    assert next(a for a in lr["artifacts"] if a["name"] == "models/metrics.json")["status"] == "MISSING"
    assert cards["isolation_forest"]["status"] == "ARTIFACT_MISSING"
    # Candidates are not invented when their metadata is gone.
    assert "mule_random_forest" not in cards and "mule_xgboost" not in cards
    assert {e["key"] for e in body["evaluations"]} == {
        "mule_v2_grouped_full", "mule_v2_grouped_behaviour", "mule_v2_inductive", "anomaly_v2_login_only", "anomaly_v2_session",
    }
    assert next(c for c in body["sync_checks"] if c["key"] == "model_runs")["status"] == "UNAVAILABLE"
    lim = {l["key"]: l["detail"] for l in body["limitations"]}
    assert "models/metrics.json) is missing" in lim["optimistic_v1"]
