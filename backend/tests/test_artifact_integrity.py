"""ML artifact integrity: manifest verification, statuses, unsafe paths, model files never unpickled, and the
Model Intelligence API under deployment conditions. Synthetic data only; degraded cases use temporary copies."""
from __future__ import annotations

import json
import pickle
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import artifact_integrity as ai
from app import model_intelligence as mi
from app.config import ARTIFACTS_DIR, BACKEND_DIR
from app.database import SessionLocal
from app.main import app
from app.models import AuthUser
from app.security import create_access_token
from scripts import build_artifact_manifest as builder

pytestmark = pytest.mark.usefixtures("test_lead_account")
PINS = ai.training_pins(BACKEND_DIR / "requirements.txt")


# ------------------------------------------------------------------ a small synthetic artifact tree
@pytest.fixture
def tree(tmp_path) -> Path:
    root = tmp_path / "artifacts"
    (root / "models").mkdir(parents=True)
    (root / "models_v2").mkdir()
    for rel in ai.REQUIRED_ARTIFACTS:
        (root / rel).write_text(json.dumps({"synthetic": rel}), encoding="utf-8")
    (root / "models" / "isolation_forest.joblib").write_bytes(b"synthetic model bytes")
    builder.write(builder.build(root), root)
    return root


def status(root: Path, rel: str) -> dict:
    return ai.artifact_status(root, rel, ai.load_manifest(root), PINS)


def edit_manifest(root: Path, change) -> None:
    path = root / ai.MANIFEST_NAME
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


# ------------------------------------------------------------------ statuses
def test_untouched_artifacts_verify(tree):
    for rel in [*ai.REQUIRED_ARTIFACTS, "models/isolation_forest.joblib"]:
        assert status(tree, rel)["status"] == ai.VERIFIED, rel
    assert builder.check(tree) == 0


def test_required_absent_is_missing_but_optional_absent_is_not_deployed(tree):
    (tree / "models" / "anomaly_scores.json").unlink()
    (tree / "models" / "isolation_forest.joblib").unlink()
    req, opt = status(tree, "models/anomaly_scores.json"), status(tree, "models/isolation_forest.joblib")
    assert (req["status"], req["required"]) == (ai.MISSING, True)
    assert (opt["status"], opt["required"], opt["kind"]) == (ai.NOT_DEPLOYED, False, "model_file")
    assert builder.check(tree) == 1  # a required artifact is missing


@pytest.mark.parametrize("tamper", ["same_size", "longer", "empty"])
def test_checksum_or_size_mismatch_fails_integrity(tree, tamper):
    path = tree / "models" / "metrics.json"
    original = path.read_bytes()
    path.write_bytes({"same_size": original[:-1] + b"X", "longer": original + b" ", "empty": b""}[tamper])
    assert status(tree, "models/metrics.json")["status"] == ai.INTEGRITY_FAILED
    assert builder.check(tree) == 1


def test_tampered_model_file_fails_integrity_even_though_it_is_optional(tree):
    (tree / "models" / "isolation_forest.joblib").write_bytes(b"different bytes!!!!!!")
    assert status(tree, "models/isolation_forest.joblib")["status"] == ai.INTEGRITY_FAILED
    assert builder.check(tree) == 1


def test_unlisted_artifact_is_not_configured(tree):
    (tree / "models" / "xgboost_shap.json").write_text("{}")
    assert status(tree, "models/xgboost_shap.json")["status"] == ai.NOT_CONFIGURED


def test_unsupported_format_is_incompatible(tree):
    edit_manifest(tree, lambda m: m["artifacts"]["models/metrics.json"].update(format="cybermulex.metrics.v99"))
    assert status(tree, "models/metrics.json")["status"] == ai.INCOMPATIBLE
    assert builder.check(tree) == 1


def test_model_file_from_other_training_library_versions_is_incompatible(tree):
    edit_manifest(tree, lambda m: m["training_requirements"].update({"scikit-learn": "0.0.1"}))
    result = status(tree, "models/isolation_forest.joblib")
    assert result["status"] == ai.INCOMPATIBLE and "scikit-learn" in result["detail"]
    assert status(tree, "models/metrics.json")["status"] == ai.VERIFIED  # pins only matter for model files


def test_manifest_cannot_make_a_required_artifact_optional(tree):
    edit_manifest(tree, lambda m: m["artifacts"]["models/metrics.json"].update(required=False))
    (tree / "models" / "metrics.json").unlink()
    assert status(tree, "models/metrics.json")["status"] == ai.MISSING  # policy comes from code


# ------------------------------------------------------------------ manifest states
def test_no_manifest_means_nothing_is_verified(tree):
    (tree / ai.MANIFEST_NAME).unlink()
    assert ai.load_manifest(tree).status == "MISSING"
    assert {status(tree, rel)["status"] for rel in ai.REQUIRED_ARTIFACTS} == {ai.NOT_CONFIGURED}


@pytest.mark.parametrize(
    "content,expected",
    [
        ("{not json", "INVALID"),
        ("[]", "INVALID"),
        (json.dumps({"manifest_version": 2, "artifacts": {}}), "UNSUPPORTED"),
        (json.dumps({"manifest_version": 1}), "INVALID"),
        (json.dumps({"manifest_version": 1, "artifacts": {"models/metrics.json": {"sha256": "abc", "size_bytes": 1, "format": "x"}}}), "INVALID"),
        (json.dumps({"manifest_version": 1, "artifacts": {"models/metrics.json": {"sha256": "a" * 64, "size_bytes": -1, "format": "x"}}}), "INVALID"),
    ],
)
def test_malformed_or_unsupported_manifests_are_rejected(tree, content, expected):
    (tree / ai.MANIFEST_NAME).write_text(content)
    manifest = ai.load_manifest(tree)
    assert manifest.status == expected and manifest.entries == {}
    want = ai.INCOMPATIBLE if expected == "UNSUPPORTED" else ai.NOT_CONFIGURED
    assert status(tree, "models/metrics.json")["status"] == want


@pytest.mark.parametrize(
    "bad_path",
    ["../outside.json", "/etc/passwd", "models/../../x.json", "models\\metrics.json", "models/sub/x.json",
     "engine/x.json", "models/.hidden.json", "models/metrics.py", "models/x\x00.json", "models//metrics.json"],
)
def test_manifest_with_an_unsafe_path_is_rejected_as_a_whole(tree, bad_path):
    edit_manifest(tree, lambda m: m["artifacts"].update({bad_path: {"sha256": "a" * 64, "size_bytes": 1, "format": "x"}}))
    manifest = ai.load_manifest(tree)
    assert manifest.status == "INVALID" and "unsafe path" in manifest.detail


@pytest.mark.parametrize("bad_path", ["../x.json", "/abs.json", "models/../models/metrics.json", "models", "", None, 5])
def test_unsafe_relative_paths_are_refused(bad_path):
    assert ai.safe_relative_path(bad_path) is None


def test_symlinked_artifact_or_manifest_is_never_trusted(tree, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"synthetic": "models/metrics.json"}))
    (tree / "models" / "metrics.json").unlink()
    (tree / "models" / "metrics.json").symlink_to(outside)
    result = status(tree, "models/metrics.json")
    assert result["status"] == ai.INTEGRITY_FAILED and "Unsafe" in result["detail"] and result["sha256"] is None
    real = tmp_path / "manifest-copy.json"
    shutil.move(tree / ai.MANIFEST_NAME, real)
    (tree / ai.MANIFEST_NAME).symlink_to(real)
    assert ai.load_manifest(tree).status == "INVALID"


def test_symlink_inside_the_artifacts_directory_is_not_trusted_either(tree):
    # Even with identical contents (so the hash would match), an artifact must be a regular file.
    path = tree / "models" / "metrics.json"
    twin = tree / "models_v2" / "twin-of-metrics.json"
    shutil.copy2(path, twin)
    path.unlink()
    path.symlink_to(twin)
    result = status(tree, "models/metrics.json")
    assert result["status"] == ai.INTEGRITY_FAILED and "Unsafe" in result["detail"]


# ------------------------------------------------------------------ model files are never unpickled
class _Trap:
    """Unpickling this object creates a marker file: proof that something loaded the pickle."""

    def __init__(self, marker: Path):
        self.marker = marker

    def __reduce__(self):
        return (open, (str(self.marker), "w"))


def test_model_files_are_hashed_but_never_unpickled(tree, tmp_path):
    marker = tmp_path / "unpickled-marker"
    (tree / "models" / "isolation_forest.joblib").write_bytes(pickle.dumps(_Trap(marker)))
    builder.write(builder.build(tree), tree)  # builder hashes it
    assert builder.check(tree) == 0
    assert status(tree, "models/isolation_forest.joblib")["status"] == ai.VERIFIED
    assert not marker.exists()


# ------------------------------------------------------------------ builder safety
def test_builder_refuses_symlinks_and_missing_required_artifacts(tree, tmp_path):
    (tmp_path / "elsewhere.json").write_text("{}")
    (tree / "models" / "linked.json").symlink_to(tmp_path / "elsewhere.json")
    with pytest.raises(SystemExit, match="symbolic link"):
        builder.build(tree)
    (tree / "models" / "linked.json").unlink()
    (tree / "models" / "metrics.json").unlink()
    with pytest.raises(SystemExit, match="Required artifacts are missing"):
        builder.build(tree)


@pytest.mark.parametrize(
    "args,cwd",
    [
        (["-m", "scripts.build_artifact_manifest", "--check"], BACKEND_DIR),  # documented module form
        (["scripts/build_artifact_manifest.py", "--check"], BACKEND_DIR),  # by path, from backend/
        (["backend/scripts/build_artifact_manifest.py", "--check"], BACKEND_DIR.parent),  # by path, from the repo root
    ],
    ids=["module", "path-from-backend", "path-from-repo-root"],
)
def test_manifest_check_runs_in_every_documented_invocation_style(args, cwd):
    manifest = ARTIFACTS_DIR / ai.MANIFEST_NAME
    before = manifest.read_bytes()
    run = subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-500:]
    assert "0 problem(s)" in run.stdout and "ModuleNotFoundError" not in run.stderr
    assert manifest.read_bytes() == before  # --check never rewrites the manifest


def test_committed_manifest_verifies_the_committed_artifacts():
    """CI guard: every artifact the API reads is verified; nothing present is tampered or incompatible."""
    manifest = ai.load_manifest(ARTIFACTS_DIR)
    assert manifest.status == "LOADED" and manifest.training_requirements == PINS
    for rel in sorted(set(manifest.entries) | set(ai.REQUIRED_ARTIFACTS)):
        result = ai.artifact_status(ARTIFACTS_DIR, rel, manifest, PINS)
        allowed = {ai.VERIFIED} if result["required"] else {ai.VERIFIED, ai.NOT_DEPLOYED}
        assert result["status"] in allowed, (rel, result["status"])


# ------------------------------------------------------------------ card status
def _a(status: str, required: bool) -> dict:
    return {"status": status, "required": required}


@pytest.mark.parametrize(
    "infos,out_of_sync,expected",
    [
        ([_a("VERIFIED", True), _a("NOT_DEPLOYED", False)], False, "AVAILABLE"),
        ([_a("VERIFIED", True)], True, "OUT_OF_SYNC"),
        ([_a("VERIFIED", True), _a("INTEGRITY_FAILED", False)], False, "INTEGRITY_FAILED"),
        ([_a("INCOMPATIBLE", True), _a("MISSING", True)], False, "INCOMPATIBLE"),
        ([_a("MISSING", True), _a("NOT_CONFIGURED", True)], False, "ARTIFACT_MISSING"),
        ([_a("NOT_CONFIGURED", True)], False, "NOT_CONFIGURED"),
        ([_a("NOT_DEPLOYED", False)], False, "NOT_CONFIGURED"),  # no evidence at all: never "available"
        ([_a("VERIFIED", True), _a("INCOMPATIBLE", False)], False, "AVAILABLE"),  # optional file only; shown per artifact
    ],
)
def test_card_status_requires_evidence(infos, out_of_sync, expected):
    assert mi.card_status(infos, out_of_sync) == expected


# ------------------------------------------------------------------ API under deployment conditions
@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(test_lead_account) -> Dict[str, str]:
    with SessionLocal() as db:
        u = db.scalars(select(AuthUser).where(AuthUser.username == test_lead_account.username)).one()
    return {"Authorization": f"Bearer {create_access_token(u.username, u.id, u.role)[0]}"}


@pytest.fixture
def deployed_copy(tmp_path, monkeypatch) -> Path:
    """The artifacts as a deployment from the Git repository sees them: no git-ignored model files."""
    root = tmp_path / "artifacts"
    shutil.copytree(ARTIFACTS_DIR / "models", root / "models")
    shutil.copytree(ARTIFACTS_DIR / "models_v2", root / "models_v2")
    shutil.copy2(ARTIFACTS_DIR / ai.MANIFEST_NAME, root / ai.MANIFEST_NAME)
    for p in (root / "models").glob("*.joblib"):
        p.unlink()
    monkeypatch.setattr(mi, "ARTIFACTS_DIR", root)
    monkeypatch.setattr(mi, "MODELS_DIR", root / "models")
    monkeypatch.setattr(mi, "MODELS_V2_DIR", root / "models_v2")
    return root


def test_overview_reports_the_manifest(client, auth):
    body = client.get("/api/models/overview", headers=auth).json()
    m = body["artifact_manifest"]
    assert m["status"] == "LOADED" and m["manifest_version"] == ai.MANIFEST_VERSION and m["training_requirements"] == PINS
    assert all(card["status"] == "AVAILABLE" for card in body["models"])


def test_deployment_without_model_files_still_serves_verified_models(client, auth, deployed_copy):
    body = client.get("/api/models/overview", headers=auth).json()
    for card in body["models"]:
        assert card["status"] == "AVAILABLE", card["key"]  # not "Artifact missing" any more
        for a in card["artifacts"]:
            if a["name"].startswith("models/") and a["name"].endswith(".joblib"):
                assert a["status"] == "NOT_DEPLOYED" and a["required"] is False
            elif a["required"]:
                assert a["status"] == "VERIFIED"


def test_inference_results_are_identical_with_or_without_model_files(client, auth, tmp_path, monkeypatch):
    before = (client.get("/api/models/accounts?limit=10", headers=auth).json(),
              client.get("/api/models/accounts/ACC-M904/explanation", headers=auth).json())
    root = tmp_path / "artifacts"
    shutil.copytree(ARTIFACTS_DIR / "models", root / "models")
    shutil.copytree(ARTIFACTS_DIR / "models_v2", root / "models_v2")
    for p in (root / "models").glob("*.joblib"):
        p.unlink()
    monkeypatch.setattr(mi, "ARTIFACTS_DIR", root)
    monkeypatch.setattr(mi, "MODELS_DIR", root / "models")
    monkeypatch.setattr(mi, "MODELS_V2_DIR", root / "models_v2")
    after = (client.get("/api/models/accounts?limit=10", headers=auth).json(),
             client.get("/api/models/accounts/ACC-M904/explanation", headers=auth).json())
    assert after == before and before[1]["explanation_available"] is True  # stored scores, no model execution


def test_deployment_without_any_model_files_lists_the_full_inventory(client, auth, deployed_copy):
    # As a clone where both models/ and models_v2/ model files are untracked: nothing is invented or dropped.
    for p in (deployed_copy / "models_v2").glob("*.joblib"):
        p.unlink()
    body = client.get("/api/models/overview", headers=auth).json()
    assert {card["status"] for card in body["models"]} == {"AVAILABLE"}
    v2 = next(m for m in body["models"] if m["key"] == "v2_validation")
    expected = {rel for rel in ai.load_manifest(ARTIFACTS_DIR).entries if rel.startswith("models_v2/") and rel.endswith(".joblib")}
    listed = {a["name"]: a for a in v2["artifacts"]}
    assert set(listed) == {"models_v2/metrics_v2.json"} | expected and len(expected) == 8
    assert listed["models_v2/metrics_v2.json"]["status"] == "VERIFIED"
    assert all(listed[rel]["status"] == "NOT_DEPLOYED" and listed[rel]["required"] is False for rel in expected)


def test_without_a_manifest_no_model_is_reported_available(client, auth, deployed_copy):
    (deployed_copy / ai.MANIFEST_NAME).unlink()
    body = client.get("/api/models/overview", headers=auth).json()
    assert body["artifact_manifest"]["status"] == "MISSING"
    assert {card["status"] for card in body["models"]} == {"NOT_CONFIGURED"}


def test_corrupted_served_artifact_is_flagged_not_hidden(client, auth, deployed_copy):
    path = deployed_copy / "models" / "account_shap.json"
    path.write_bytes(path.read_bytes().replace(b"0", b"1", 1))
    body = client.get("/api/models/overview", headers=auth).json()
    lr = next(m for m in body["models"] if m["key"] == "mule_logistic_regression")
    assert lr["status"] == "INTEGRITY_FAILED"
    assert next(a for a in lr["artifacts"] if a["name"] == "models/account_shap.json")["status"] == "INTEGRITY_FAILED"
